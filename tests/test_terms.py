from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lqa.lqa import check_pair  # noqa: E402
from lqa.pipeline import build_docs  # noqa: E402
from lqa.extract import Doc  # noqa: E402
from lqa.terms import Termbase  # noqa: E402
from lqa.translate import Translator  # noqa: E402


class EchoZh(Translator):
    name = "echo-zh"

    def translate(self, text, src, tgt, glossary=()):
        return "译文：" + text


class TestTermbase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.json = os.path.join(self.dir, "terms.json")

    def test_import_csv_to_json_and_filter(self):
        csv = os.path.join(self.dir, "g.csv")
        with open(csv, "w", encoding="utf-8") as f:
            f.write("source,target,note,forbidden,ambiguous\n"
                    "ANVISA,巴西国家卫生监督局,监管机构,安维萨,0\n"
                    "clearance,许可,,,1\n")
        tb = Termbase.load(self.json)
        n = tb.merge(Termbase.from_csv(csv, group="医疗器械", client="ACME",
                                       industry="医疗器械", source="客户确认"))
        self.assertEqual(n, 2)
        tb.save(self.json)

        loaded = Termbase.load(self.json)
        self.assertEqual(len(loaded), 2)
        self.assertEqual(loaded.groups(), ["医疗器械"])
        self.assertEqual(loaded.clients(), ["ACME"])
        pairs = loaded.pairs(group="医疗器械", client="ACME")
        self.assertIn(("ANVISA", "巴西国家卫生监督局"), pairs)
        self.assertEqual(loaded.forbidden(client="ACME"), [("ANVISA", "安维萨")])
        self.assertEqual(loaded.ambiguous(client="ACME")[0][0], "clearance")
        # 别的客户只吃通用条目（无 client），不吃 ACME 专属
        self.assertEqual(loaded.pairs(client="OTHER"), [])

    def test_client_filter_keeps_generic(self):
        tb = Termbase()
        tb.add("INMETRO", "巴西国家计量质量和技术研究院", group="通用", source="官方")
        tb.add("ANVISA", "巴西国家卫生监督局", group="通用", client="ACME")
        self.assertEqual(len(tb.pairs(client="OTHER")), 1)
        self.assertEqual(len(tb.pairs(client="ACME")), 2)

    def test_forbidden_and_ambiguous_in_lqa(self):
        tb = Termbase()
        tb.add("ANVISA", "巴西国家卫生监督局", forbidden="安维萨|Anvisa",
               source="客户确认", note="旧译法")
        tb.add("clearance", "许可", ambiguous=True, note="有时保留 clearance")
        pairs, forbidden, ambiguous = tb.pairs(), tb.forbidden(), tb.ambiguous()

        fs = check_pair("A ANVISA exige clearance.", "安维萨要求许可。",
                        glossary=pairs, forbidden=forbidden, ambiguous=ambiguous)
        rules = {f.rule for f in fs}
        self.assertIn("term_forbidden", rules)
        self.assertIn("term_ambiguous", rules)
        self.assertEqual([f for f in fs if f.rule == "term_forbidden"][0].severity, "error")

    def test_pipeline_uses_terms(self):
        tb = Termbase()
        tb.add("Portaria", "法令", forbidden="波特利亚", ambiguous=False)
        docs = [Doc(title="x", text="Portaria 384/2020.", lang="pt")]
        out, meta = build_docs(docs, target_lang="zh", translator=EchoZh(),
                               glossary=tb.pairs(), forbidden=tb.forbidden(),
                               ambiguous=tb.ambiguous())
        self.assertTrue(any(f["rule"] == "glossary" for f in meta["detail"][0]["findings"]))

    def test_save_creates_dir(self):
        p = os.path.join(self.dir, "sub", "t.json")
        Termbase().save(p)
        self.assertTrue(os.path.exists(p))


if __name__ == "__main__":
    unittest.main()
