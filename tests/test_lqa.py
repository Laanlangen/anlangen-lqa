from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lqa.lqa import (Finding, check_doc, check_pair, load_glossary,  # noqa: E402
                     split_segments, summarize)


class TestLQA(unittest.TestCase):
    def test_placeholder_missing(self):
        fs = check_pair("Send {documento} and %s", "请发送文件")
        rules = {f.rule for f in fs}
        self.assertIn("placeholder", rules)
        f = [x for x in fs if x.rule == "placeholder"][0]
        self.assertIn("{documento}", f.message)

    def test_number_mismatch(self):
        fs = check_pair("Prazo de 90 dias, taxa R$ 1.250,00", "期限为 60 天，费用 1.250,00")
        nums = [f for f in fs if f.rule == "number"]
        self.assertTrue(nums)
        self.assertIn("90", nums[0].message)

    def test_glossary_term(self):
        g = [("INMETRO", "巴西国家计量质量和技术研究院")]
        fs = check_pair("Portaria do INMETRO", "INMETRO 的法规", glossary=g)
        terms = [f for f in fs if f.rule == "glossary"]
        self.assertEqual(len(terms), 1)
        self.assertIn("INMETRO", terms[0].message)

    def test_untranslated_english_to_chinese(self):
        fs = check_pair("The registration process takes about ninety days for all models",
                        "The registration process takes about ninety days for all models")
        self.assertTrue(any(f.rule == "untranslated" for f in fs))

    def test_empty_translation_is_error(self):
        fs = check_pair("Portaria 384", "  ")
        self.assertEqual(fs[0].rule, "empty_translation")
        self.assertEqual(fs[0].severity, "error")

    def test_clean_pair_no_findings(self):
        fs = check_pair("O registro tem prazo de 90 dias.",
                        "注册期限为 90 天。")
        self.assertEqual([f for f in fs if f.severity in ("error", "warn")], [])

    def test_punctuation_halfwidth_info(self):
        fs = check_pair("Registro em 90 dias", "注册期为90天,需提交材料")
        self.assertTrue(any(f.rule == "punctuation" for f in fs))

    def test_length_ratio_flags_short(self):
        fs = check_pair("Este documento descreve todos os requisitos obrigatorios "
                        "para o registro de produtos medicinais no Brasil.",
                        "要求。")
        self.assertTrue(any(f.rule == "length" for f in fs))

    def test_doc_misalign(self):
        fs = check_doc("A\n\nB", "甲")
        self.assertTrue(any(f.rule == "misalign" for f in fs))

    def test_split_segments_and_summary(self):
        self.assertEqual(split_segments("a\n\nb\nc"), ["a", "b", "c"])
        s = summarize([Finding(0, "x", "error", "m"), Finding(1, "y", "warn", "m")])
        self.assertEqual(s, {"error": 1, "warn": 1, "info": 0})

    def test_load_glossary_skips_header(self):
        p = os.path.join(os.path.dirname(__file__), "..", "examples", "glossary.csv")
        g = load_glossary(os.path.normpath(p))
        self.assertTrue(g)
        self.assertNotIn("source", [a for a, _ in g])
        self.assertIn(("INMETRO", "巴西国家计量质量和技术研究院"), g)


if __name__ == "__main__":
    unittest.main()
