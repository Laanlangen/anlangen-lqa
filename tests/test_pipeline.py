from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lqa.extract import Doc  # noqa: E402
from lqa.pipeline import build_docs  # noqa: E402
from lqa.translate import Translator  # noqa: E402


class EchoZh(Translator):
    """假译文器：让每段看起来像中文，且保留数字与占位符。"""
    name = "echo-zh"

    def translate(self, text, src, tgt, glossary=()):
        return "译文：" + text


class TestPipeline(unittest.TestCase):
    def setUp(self):
        self.docs = [Doc(title="巴西新规", text="Portaria 384 tem prazo de 90 dias.",
                         url="https://x/y", source="inmetro.gov.br", lang="pt",
                         tags=["政策"])]

    def test_no_translator_passthrough(self):
        out, meta = build_docs(self.docs, tags=["巴西"])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["lang"], "pt")
        self.assertIn("巴西", out[0]["tags"])
        self.assertIn("政策", out[0]["tags"])
        self.assertEqual(meta["stats"]["translated"], 0)

    def test_translated_doc_is_second_entry_with_tags(self):
        out, meta = build_docs(self.docs, target_lang="zh", translator=EchoZh(),
                               tags=["巴西"])
        self.assertEqual(len(out), 2)
        orig, tgt = out
        self.assertEqual(orig["lang"], "pt")
        self.assertEqual(tgt["lang"], "zh")
        self.assertIn("译文", tgt["tags"])
        self.assertIn("原语:pt", tgt["tags"])
        self.assertTrue(tgt["title"].startswith("[译文 zh]"))
        self.assertEqual(tgt["url"], "https://x/y")
        self.assertEqual(meta["stats"]["translated"], 1)
        self.assertTrue(any(d["title"] == "巴西新规" for d in meta["detail"]))
        # 质检结果只进 tag，不塞正文
        for d in out:
            self.assertNotIn("findings", d)
            self.assertNotIn("lqa", d["text"].lower())

    def test_glossary_drives_finding_and_tag(self):
        out, meta = build_docs(self.docs, target_lang="zh", translator=EchoZh(),
                               glossary=[("Portaria", "法令")])
        self.assertTrue(meta["stats"]["lqa_warn"] >= 1)
        self.assertTrue(any(t.startswith("LQA:") for t in out[0].get("tags", [])))

    def test_level_defaults_private_and_respects_param(self):
        out, _ = build_docs(self.docs, level="shared")
        self.assertEqual(out[0]["level"], "shared")
        out2, _ = build_docs(self.docs, level="bogus")
        self.assertEqual(out2[0]["level"], "private")

    def test_translate_failure_keeps_original(self):
        class Boom(Translator):
            name = "boom"

            def translate(self, *a, **k):
                raise RuntimeError("model down")

        out, meta = build_docs(self.docs, target_lang="zh", translator=Boom())
        self.assertEqual(len(out), 1)
        self.assertEqual(meta["stats"]["skipped"], 1)
        self.assertIn("翻译失败", meta["detail"][0]["error"])


if __name__ == "__main__":
    unittest.main()
