from __future__ import annotations

import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lqa import pull  # noqa: E402


class _Srv(BaseHTTPRequestHandler):
    docs = []
    status = 200
    seen = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        _Srv.seen.append({"path": self.path,
                          "token": self.headers.get("X-Anlangen-Admin")})
        if _Srv.status == 403:
            self.send_response(403)
            self.end_headers()
            self.wfile.write(b'{"error":"bad token"}')
            return
        body = json.dumps({"ok": True, "total": len(_Srv.docs), "docs": _Srv.docs},
                          ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class TestPull(unittest.TestCase):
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
        _Srv.status = 200
        _Srv.seen = []
        _Srv.docs = [
            {"id": 1, "title": "巴西新规", "text": "Portaria 384", "lang": "pt",
             "level": "private", "tags": "政策,巴西", "source": "inmetro.gov.br"},
            {"id": 2, "title": "[译文 zh] 巴西新规", "text": "译文", "lang": "zh",
             "level": "private", "tags": "政策,译文"},
            {"id": 3, "title": "已翻过的原文", "text": "x", "lang": "en",
             "level": "private", "tags": "已本地化"},
        ]

    def test_fetch_sends_full_and_token(self):
        rows = pull.fetch(self.ep, "anl_test", limit=10, q="巴西", level="private")
        self.assertEqual(len(rows), 3)
        seen = _Srv.seen[0]
        self.assertIn("full=1", seen["path"])
        self.assertIn("limit=10", seen["path"])
        self.assertIn("q=", seen["path"])
        self.assertEqual(seen["token"], "anl_test")

    def test_to_docs_skips_done(self):
        rows = pull.fetch(self.ep, "t", limit=10)
        docs = pull.to_docs(rows)
        self.assertEqual([d.title for d in docs], ["巴西新规"])
        self.assertEqual(docs[0].lang, "pt")
        self.assertEqual(docs[0].tags, ["政策", "巴西"])
        self.assertEqual(docs[0].path, "library:1")

    def test_force_includes_done(self):
        docs = pull.to_docs(pull.fetch(self.ep, "t", limit=10), force=True)
        self.assertEqual(len(docs), 3)

    def test_403_raises_pull_error(self):
        _Srv.status = 403
        with self.assertRaises(pull.PullError):
            pull.fetch(self.ep, "bad")

    def test_missing_token(self):
        with self.assertRaises(pull.PullError):
            pull.fetch(self.ep, "")


if __name__ == "__main__":
    unittest.main()
