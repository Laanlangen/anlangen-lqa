"""版式还原 / 翻译记忆 / 扫描件 OCR 的单元测试（不联网、不依赖本机 OCR 程序）。"""

from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lqa import extract, layout, ocr, translate  # noqa: E402
from lqa.tm import TranslationMemory, glossary_fingerprint  # noqa: E402


class TestStripHeadersFooters(unittest.TestCase):
    def test_repeated_header_footer_removed(self):
        pages = [
            "ACME 集团 报价单 文件号 2026-001\n第 1 页 共 3 页\n第一页正文：型号 A 数量 10",
            "ACME 集团 报价单 文件号 2026-001\n第二页正文：型号 B 数量 20\n第 2 页 共 3 页",
            "ACME 集团 报价单 文件号 2026-001\n第三页正文：型号 C 数量 30\n第 3 页 共 3 页",
        ]
        clean, removed = layout.strip_headers_footers(pages)
        joined = "\n".join(clean)
        self.assertNotIn("ACME 集团 报价单", joined)
        self.assertNotIn("共 3 页", joined)
        self.assertIn("第一页正文", joined)
        self.assertIn("第三页正文", joined)
        self.assertTrue(any("ACME 集团" in r for r in removed))
        self.assertTrue(any("共 3 页" in r for r in removed))

    def test_single_page_untouched(self):
        p = ["页眉行\n正文"]
        clean, removed = layout.strip_headers_footers(p)
        self.assertEqual(clean, p)
        self.assertEqual(removed, [])

    def test_unique_lines_not_removed(self):
        pages = ["正文第一页\n唯一 A", "正文第二页\n唯一 B", "正文第三页\n唯一 C"]
        clean, removed = layout.strip_headers_footers(pages)
        self.assertEqual(clean, pages)
        self.assertEqual(removed, [])


class TestTables(unittest.TestCase):
    def test_grid_to_markdown(self):
        md = layout.grid_to_markdown([["型号", "数量"], ["A|1", "10"], ["B", "20"]])
        self.assertIn("| 型号 | 数量 |", md)
        self.assertIn("| --- | --- |", md)
        self.assertIn("A\\|1", md)

    def test_tables_to_markdown_tab_block(self):
        raw = "说明：\n型号\t数量\t单价\nA-1\t10\t2.5\nB-2\t20\t3.0\n结尾"
        md = layout.tables_to_markdown(raw)
        self.assertIn("| 型号 | 数量 | 单价 |", md)
        self.assertIn("| A-1 | 10 | 2.5 |", md)
        self.assertIn("说明：", md)
        self.assertIn("结尾", md)

    def test_tables_to_markdown_single_line_kept(self):
        raw = "a\tb"
        self.assertEqual(layout.tables_to_markdown(raw), "a\tb")


def _docx_with_table(path: str) -> None:
    xml = (
        '<?xml version="1.0"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:body>'
        '<w:p><w:r><w:t>报价单</w:t></w:r></w:p>'
        '<w:tbl>'
        '<w:tr><w:tc><w:p><w:r><w:t>型号</w:t></w:r></w:p></w:tc>'
        '<w:tc><w:p><w:r><w:t>数量</w:t></w:r></w:p></w:tc></w:tr>'
        '<w:tr><w:tc><w:p><w:r><w:t>A-1</w:t></w:r></w:p></w:tc>'
        '<w:tc><w:p><w:r><w:t>10</w:t></w:r></w:p></w:tc></w:tr>'
        '</w:tbl>'
        '<w:p><w:r><w:t>合计 10 件</w:t></w:r></w:p>'
        '</w:body></w:document>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)


class TestDocxAndHtmlLayout(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def test_docx_table_to_markdown_in_order(self):
        p = os.path.join(self.dir, "quote.docx")
        _docx_with_table(p)
        d, why = extract.extract_file(p)
        self.assertIsNotNone(d, why)
        self.assertIn("| 型号 | 数量 |", d.text)
        self.assertIn("| A-1 | 10 |", d.text)
        self.assertLess(d.text.index("报价单"), d.text.index("| 型号 |"))
        self.assertLess(d.text.index("| A-1 | 10 |"), d.text.index("合计"))
        self.assertIn("---", d.text)

    def test_html_table_to_markdown(self):
        html = ('<html><body><h1>报价</h1><table>'
                '<tr><th>型号</th><th>数量</th></tr>'
                '<tr><td>A-1</td><td>10</td></tr>'
                '</table><p>备注：不含税</p></body></html>').encode("utf-8")
        d, why = extract.extract_bytes("q.html", html)
        self.assertIsNotNone(d, why)
        self.assertIn("| 型号 | 数量 |", d.text)
        self.assertIn("| A-1 | 10 |", d.text)
        self.assertIn("备注：不含税", d.text)


class CountingTranslator:
    name = "count"

    def __init__(self):
        self.calls = 0

    def translate(self, text, src, tgt, glossary=()):
        self.calls += 1
        return "译:" + text


class TestTranslationMemory(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "tm.json")

    def test_store_exact_and_persist(self):
        tm = TranslationMemory(self.path)
        tm.store("Portaria 384/2020 do INMETRO", "INMETRO 第 384/2020 号法令", "pt", "zh")
        tm.save()
        tm2 = TranslationMemory(self.path)
        got = tm2.lookup("Portaria 384/2020 do INMETRO", "pt", "zh")
        self.assertEqual(got["kind"], "exact")
        self.assertEqual(got["target"], "INMETRO 第 384/2020 号法令")
        self.assertEqual(tm2.stats()["entries"], 1)

    def test_fuzzy_match_and_threshold(self):
        tm = TranslationMemory(self.path, fuzzy=True, threshold=0.80)
        tm.store("O registro na ANVISA tem prazo de 90 dias e exige documento em anexo.",
                 "ANVISA 注册期限为 90 天，需附文件。", "pt", "zh")
        got = tm.lookup("O registro na ANVISA tem prazo de 90 dias e exige documento anexo.",
                        "pt", "zh")
        self.assertIsNotNone(got)
        self.assertEqual(got["kind"], "fuzzy")
        self.assertLess(got["score"], 1.0)
        self.assertGreaterEqual(got["score"], 0.80)
        self.assertIsNone(tm.lookup("Texto completamente diferente sobre outro assunto.",
                                    "pt", "zh"))

    def test_fuzzy_disabled(self):
        tm = TranslationMemory(self.path, fuzzy=False)
        tm.store("abc def ghi", "译文", "pt", "zh")
        self.assertIsNone(tm.lookup("abc def gh", "pt", "zh"))
        self.assertIsNotNone(tm.lookup("abc def ghi", "pt", "zh"))

    def test_client_isolation_and_glossary_change(self):
        g1 = glossary_fingerprint([("ANVISA", "巴西国家卫生监督局")])
        g2 = glossary_fingerprint([("ANVISA", "巴西卫健委")])
        tm = TranslationMemory(self.path)
        tm.store("A ANVISA regula", "ANVISA 监管", "pt", "zh", client="ACME", gfp=g1)
        self.assertIsNotNone(tm.lookup("A ANVISA regula", "pt", "zh", "ACME", g1))
        self.assertIsNone(tm.lookup("A ANVISA regula", "pt", "zh", "BETA", g1))
        self.assertIsNone(tm.lookup("A ANVISA regula", "pt", "zh", "ACME", g2))

    def test_translate_text_uses_tm(self):
        tm = TranslationMemory(self.path)
        tr = CountingTranslator()
        text = "第一段术语说明。\n\n第二段数字 90 天。"
        stats = {}
        out1 = translate.translate_text(tr, text, "zh", "en", tm=tm, client="ACME", stats=stats)
        self.assertEqual(tr.calls, 2)
        self.assertEqual(stats.get("tm_miss"), 2)
        self.assertIn("译:第一段术语说明。", out1)
        stats2 = {}
        out2 = translate.translate_text(tr, text, "zh", "en", tm=tm, client="ACME", stats=stats2)
        self.assertEqual(tr.calls, 2)          # 没改动的段落不再调模型
        self.assertEqual(stats2.get("tm_exact"), 2)
        self.assertEqual(out1, out2)
        # 只改第二段：第一段精确命中，第二段重新翻译
        text3 = "第一段术语说明。\n\n第二段数字 120 天。"
        stats3 = {}
        out3 = translate.translate_text(tr, text3, "zh", "en", tm=tm, client="ACME", stats=stats3)
        self.assertEqual(tr.calls, 3)
        self.assertEqual(stats3.get("tm_exact"), 1)
        self.assertIn("120", out3)
        tm.save()
        self.assertEqual(TranslationMemory(self.path).stats()["entries"], 3)

    def test_glossary_change_forces_retranslate(self):
        tm = TranslationMemory(self.path)
        tr = CountingTranslator()
        g1 = [("INMETRO", "巴西国家计量质量和技术研究院")]
        g2 = [("INMETRO", "巴西国家计量院")]
        translate.translate_text(tr, "INMETRO 新规", "zh", "en", glossary=g1, tm=tm)
        self.assertEqual(tr.calls, 1)
        translate.translate_text(tr, "INMETRO 新规", "zh", "en", glossary=g1, tm=tm)
        self.assertEqual(tr.calls, 1)
        translate.translate_text(tr, "INMETRO 新规", "zh", "en", glossary=g2, tm=tm)
        self.assertEqual(tr.calls, 2)

    def test_corrupt_tm_file_tolerated(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        tm = TranslationMemory(self.path)
        self.assertEqual(tm.stats()["entries"], 0)


class TestOcrAndExtract(unittest.TestCase):
    def test_available_empty(self):
        with mock.patch.dict(sys.modules, {"rapidocr_onnxruntime": None}), \
             mock.patch("lqa.ocr.shutil.which", return_value=None):
            a = ocr.available()
        self.assertFalse(a["ok"])
        self.assertIn("OCR 后端", a["reason"])

    def test_tesseract_ocr(self):
        fake = mock.Mock(stdout="Portaria 384/2020\nANVISA 注册周期 90 天\n".encode("utf-8"),
                         stderr=b"", returncode=0)
        with mock.patch.dict(sys.modules, {"rapidocr_onnxruntime": None}), \
             mock.patch("lqa.ocr._find_tesseract", return_value="/usr/bin/tesseract"), \
             mock.patch("lqa.ocr.subprocess.run", return_value=fake):
            r = ocr.ocr_image(b"\x89PNG\r\n\x1a\n" + b"0" * 20)
        self.assertTrue(r["ok"])
        self.assertEqual(r["backend"], "tesseract")
        self.assertIn("Portaria 384/2020", r["text"])

    def test_pdf_without_pdfium(self):
        with mock.patch("lqa.ocr.available",
                        return_value={"ok": True, "backends": ["tesseract"], "pdf": False}), \
             mock.patch("lqa.ocr._has_pdfium", return_value=False):
            r = ocr.ocr_pdf(b"%PDF-1.4")
        self.assertFalse(r["ok"])
        self.assertIn("pypdfium2", r["reason"])

    def test_image_extract_uses_ocr(self):
        with mock.patch("lqa.ocr.ocr_image",
                        return_value={"ok": True, "text": "INMETRO 新规\n注册周期 90 天",
                                      "backend": "tesseract", "chars": 18, "reason": ""}):
            d, why = extract.extract_bytes("scan.png", b"\x89PNG\r\n\x1a\n" + b"0" * 16)
        self.assertIsNotNone(d, why)
        self.assertIn("注册周期 90 天", d.text)

    def test_image_extract_ocr_missing(self):
        with mock.patch("lqa.ocr.ocr_image",
                        return_value={"ok": False, "text": "", "backend": "", "chars": 0,
                                      "reason": "没有 OCR 后端"}):
            d, why = extract.extract_bytes("scan.jpg", b"\xff\xd8\xff" + b"0" * 16)
        self.assertIsNone(d)
        self.assertIn("OCR", why)

    def test_scanned_pdf_uses_ocr(self):
        with mock.patch("lqa.extract._pdf_text", return_value=""), \
             mock.patch("lqa.ocr.ocr_pdf",
                        return_value={"ok": True, "text": "58303.000493/2020-11",
                                      "backend": "tesseract", "pages": 2, "chars": 18}):
            d, why = extract.extract_bytes("scan.pdf", b"%PDF-1.4 fake")
        self.assertIsNotNone(d, why)
        self.assertIn("58303.000493/2020-11", d.text)

    def test_normal_pdf_not_ocr(self):
        with mock.patch("lqa.extract._pdf_text", return_value="已经是可提取的文字层正文内容，长度足够。"), \
             mock.patch("lqa.ocr.ocr_pdf") as m:
            d, why = extract.extract_bytes("normal.pdf", b"%PDF-1.4 fake")
        self.assertIsNotNone(d)
        m.assert_not_called()


if __name__ == "__main__":
    unittest.main()
