from __future__ import annotations

import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lqa.push import PushError, push  # noqa: E402


class _Srv(BaseHTTPRequestHandler):
    calls = []
    mode = {"status": 200, "fail_once": False}

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n).decode("utf-8"))
        _Srv.calls.append({"path": self.path, "token": self.headers.get("X-Anlangen-Admin"),
                           "body": body})
        if _Srv.mode["fail_once"]:
            _Srv.mode["fail_once"] = False
            self.send_response(503)
            self.end_headers()
            return
        st = _Srv.mode["status"]
        if st == 403:
            self.send_response(403)
            self.end_headers()
            self.wfile.write(b'{"ok":false,"error":"bad token"}')
            return
        if st == 413:
            if len(body["docs"]) > 2:
                self.send_response(413)
                self.end_headers()
                self.wfile.write(b'{"ok":false,"error":"too many"}')
                return
        out = {"ok": True, "added": len(body["docs"]), "updated": 0, "skipped": 0}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class TestPush(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), _Srv)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.ep = "http://127.0.0.1:%d" % cls.port

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        _Srv.calls = []
        _Srv.mode = {"status": 200, "fail_once": False}

    def _docs(self, n):
        return [{"title": "t%d" % i, "text": "x" * 5} for i in range(n)]

    def test_batches_and_headers(self):
        got = push(self._docs(5), endpoint=self.ep, token="anl_test", batch=2,
                   plugin_name="anlangen-lqa", version="0.1.0", sleep=lambda s: None)
        self.assertEqual(got["added"], 5)
        self.assertEqual(got["batches"], 3)
        self.assertTrue(all(c["path"] == "/api/library/ingest" for c in _Srv.calls))
        self.assertTrue(all(c["token"] == "anl_test" for c in _Srv.calls))
        b0 = _Srv.calls[0]["body"]
        self.assertEqual(b0["contract"], 1)
        self.assertEqual(b0["plugin"], {"name": "anlangen-lqa", "version": "0.1.0"})
        self.assertEqual([len(c["body"]["docs"]) for c in _Srv.calls], [2, 2, 1])

    def test_403_stops_immediately(self):
        _Srv.mode["status"] = 403
        with self.assertRaises(PushError) as ctx:
            push(self._docs(3), endpoint=self.ep, token="bad", sleep=lambda s: None)
        self.assertIn("403", str(ctx.exception))
        self.assertEqual(len(_Srv.calls), 1)

    def test_413_splits_batch(self):
        _Srv.mode["status"] = 413
        got = push(self._docs(4), endpoint=self.ep, token="t", batch=4,
                   sleep=lambda s: None)
        self.assertEqual(got["added"], 4)
        # 4 → 2+2 两个成功批次
        sizes = [len(c["body"]["docs"]) for c in _Srv.calls]
        self.assertEqual(sizes, [4, 2, 2])

    def test_5xx_retries_then_succeeds(self):
        _Srv.mode["fail_once"] = True
        got = push(self._docs(2), endpoint=self.ep, token="t", batch=10,
                   sleep=lambda s: None)
        self.assertEqual(got["added"], 2)
        self.assertEqual(len(_Srv.calls), 2)

    def test_missing_token_raises(self):
        with self.assertRaises(PushError):
            push(self._docs(1), endpoint=self.ep, token="")


if __name__ == "__main__":
    unittest.main()
