from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lqa import extract  # noqa: E402
from lqa.langdetect import detect  # noqa: E402


def _docx(path: str, paras) -> None:
    body = "".join(
        '<w:p><w:r><w:t>%s</w:t></w:r></w:p>' % p for p in paras)
    xml = ('<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
           'wordprocessingml/2006/main"><w:body>%s</w:body></w:document>' % body)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)


def _xlsx(path: str) -> None:
    shared = ('<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/'
              'spreadsheetml/2006/main"><si><t>巴西 INMETRO 新规</t></si>'
              '<si><t>注册周期 90 天</t></si></sst>')
    sheet = ('<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/'
             'spreadsheetml/2006/main"><sheetData>'
             '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
             '<row r="2"><c r="A2"><v>384</v></c><c r="B2"><v>2020</v></c></row>'
             '</sheetData></worksheet>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/sharedStrings.xml", shared)
        z.writestr("xl/worksheets/sheet1.xml", sheet)


class TestExtract(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def _w(self, name, data):
        p = os.path.join(self.dir, name)
        mode = "wb" if isinstance(data, bytes) else "w"
        kw = {} if isinstance(data, bytes) else {"encoding": "utf-8"}
        with open(p, mode, **kw) as f:
            f.write(data)
        return p

    def test_txt_and_md(self):
        p = self._w("巴西新规.txt", "Portaria 384/2020\n\n注册周期 90 天")
        d, why = extract.extract_file(p)
        self.assertTrue(d, why)
        self.assertIn("384/2020", d.text)
        self.assertEqual(d.title, "巴西新规")
        self.assertTrue(d.url.startswith("file://"))

    def test_html_title_and_body(self):
        p = self._w("page.html", "<html><head><title>INMETRO 公告</title>"
                    "<style>.x{color:red}</style></head><body><h1>Portaria</h1>"
                    "<p>正文&nbsp;内容</p><script>var a=1;</script></body></html>")
        d, _ = extract.extract_file(p)
        self.assertEqual(d.title, "INMETRO 公告")
        self.assertIn("正文 内容", d.text)
        self.assertNotIn("color:red", d.text)
        self.assertNotIn("var a", d.text)

    def test_srt_strips_timestamps(self):
        p = self._w("a.srt", "1\n00:00:01,000 --> 00:00:03,000\nHello <i>world</i>\n\n"
                              "2\n00:00:04,000 --> 00:00:06,000\nSecond line\n")
        d, _ = extract.extract_file(p)
        self.assertEqual(d.text, "Hello world\nSecond line")

    def test_docx(self):
        p = os.path.join(self.dir, "巴西.docx")
        _docx(p, ["第一段：商标注册", "第二段 384/2020"])
        d, why = extract.extract_file(p)
        self.assertTrue(d, why)
        self.assertIn("第一段", d.text)
        self.assertIn("384/2020", d.text)

    def test_xlsx(self):
        p = os.path.join(self.dir, "表格.xlsx")
        _xlsx(p)
        d, why = extract.extract_file(p)
        self.assertTrue(d, why)
        self.assertIn("巴西 INMETRO 新规\t注册周期 90 天", d.text)
        self.assertIn("384\t2020", d.text)

    def test_unsupported_and_empty(self):
        p = self._w("x.bin", b"\x00\x01\x02")
        d, why = extract.extract_file(p)
        self.assertIsNone(d)
        self.assertIn("不支持", why)
        p2 = self._w("empty.txt", "   \n  ")
        d2, why2 = extract.extract_file(p2)
        self.assertIsNone(d2)
        self.assertIn("正文为空", why2)

    def test_collect_directory_counts_skips(self):
        self._w("a.txt", "内容 A")
        self._w("b.bin", b"\x00")
        docs, skipped = extract.collect([self.dir])
        self.assertEqual(len(docs), 1)
        self.assertEqual(len(skipped), 1)

    def test_langdetect(self):
        self.assertEqual(detect("Portaria 384/2020 do INMETRO para os produtos"), "pt")
        self.assertEqual(detect("The rule applies to medical devices in the United States"), "en")
        self.assertEqual(detect("根据规定，注册周期为九十天。"), "zh")
        self.assertEqual(detect(""), "")


if __name__ == "__main__":
    unittest.main()
