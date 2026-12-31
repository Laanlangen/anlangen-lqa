"""字幕级质检测试：解析、时间轴、文本规范、双语对齐。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lqa import subtitle as S
from lqa.lqa import canon_number


def cue(text, start=0, end=2000, index=1, lines=None):
    return S.Cue(index=index, start_ms=start, end_ms=end,
                 lines=lines if lines is not None else [text])


def rules_of(findings):
    return [f.rule for f in findings]


class TestParseSRT(unittest.TestCase):
    def test_basic(self):
        cues = S.parse_srt("1\n00:00:01,000 --> 00:00:02,500\nHello\n")
        self.assertEqual(len(cues), 1)
        self.assertEqual(cues[0].start_ms, 1000)
        self.assertEqual(cues[0].end_ms, 2500)
        self.assertEqual(cues[0].text, "Hello")

    def test_multiline(self):
        cues = S.parse_srt("1\n00:00:01,000 --> 00:00:02,000\nline one\nline two\n")
        self.assertEqual(cues[0].lines, ["line one", "line two"])

    def test_bom_and_crlf(self):
        cues = S.parse_srt("\ufeff1\r\n00:00:01,000 --> 00:00:02,000\r\nHi\r\n")
        self.assertEqual(len(cues), 1)
        self.assertEqual(cues[0].text, "Hi")

    def test_malformed_timecode_kept(self):
        cues = S.parse_srt("1\n00:00:01,000 -> 00:00:02,000\nHi\n")
        self.assertTrue(cues[0].timecode_error)
        self.assertIsNone(cues[0].start_ms)

    def test_short_form(self):
        cues = S.parse_srt("1\n01:02,500 --> 01:04,000\nHi\n")
        self.assertEqual(cues[0].start_ms, 62500)

    def test_dot_separator(self):
        cues = S.parse_srt("1\n00:00:01.250 --> 00:00:02.000\nHi\n")
        self.assertEqual(cues[0].start_ms, 1250)

    def test_missing_label(self):
        cues = S.parse_srt("00:00:01,000 --> 00:00:02,000\nHi\n")
        self.assertEqual(cues[0].label, "")
        self.assertEqual(cues[0].text, "Hi")

    def test_strips_style_tags(self):
        cues = S.parse_srt("1\n00:00:01,000 --> 00:00:02,000\n<i>Hello</i>\n")
        self.assertEqual(cues[0].text, "Hello")

    def test_strips_ass_override(self):
        cues = S.parse_srt("1\n00:00:01,000 --> 00:00:02,000\n{\\an8}Hello\n")
        self.assertEqual(cues[0].text, "Hello")

    def test_block_without_timecode(self):
        cues = S.parse_srt("just text\n")
        self.assertEqual(len(cues), 1)
        self.assertFalse(cues[0].timed)

    def test_empty(self):
        self.assertEqual(S.parse_srt(""), [])

    def test_fmt_ms(self):
        self.assertEqual(S.fmt_ms(3723004), "01:02:03,004")
        self.assertEqual(S.fmt_ms(None), "-")


class TestParseVTT(unittest.TestCase):
    def test_basic(self):
        cues = S.parse_vtt("WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHello\n")
        self.assertEqual(cues[0].start_ms, 1000)

    def test_note_skipped(self):
        cues = S.parse_vtt("WEBVTT\n\nNOTE hi\n\n00:00:01.000 --> 00:00:02.000\nHi\n")
        self.assertEqual(len(cues), 1)

    def test_identifier(self):
        cues = S.parse_vtt("WEBVTT\n\nintro\n00:00:01.000 --> 00:00:02.000\nHi\n")
        self.assertEqual(cues[0].label, "intro")

    def test_auto_detect_vtt(self):
        cues = S.parse("WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHi\n")
        self.assertTrue(cues[0].timed)


class TestTimeline(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(S.check_timeline([cue("Hello", 0, 2000)]), [])

    def test_reversed(self):
        self.assertIn("time_reversed", rules_of(S.check_timeline([cue("Hi", 2000, 1000)])))

    def test_zero_duration(self):
        self.assertIn("time_reversed", rules_of(S.check_timeline([cue("Hi", 1000, 1000)])))

    def test_too_short(self):
        self.assertIn("time_too_short", rules_of(S.check_timeline([cue("Hi", 0, 300)])))

    def test_too_long(self):
        self.assertIn("time_too_long", rules_of(S.check_timeline([cue("Hi", 0, 9000)])))

    def test_overlap(self):
        a = S.Cue(1, "1", 0, 2000, ["a"])
        b = S.Cue(2, "2", 1500, 3000, ["b"])
        self.assertIn("time_overlap", rules_of(S.check_timeline([a, b])))

    def test_gap_too_small(self):
        a = S.Cue(1, "1", 0, 2000, ["a"])
        b = S.Cue(2, "2", 2010, 3000, ["b"])
        self.assertIn("gap_too_small", rules_of(S.check_timeline([a, b])))

    def test_out_of_order(self):
        a = S.Cue(1, "1", 5000, 6000, ["a"])
        b = S.Cue(2, "2", 1000, 2000, ["b"])
        self.assertIn("time_out_of_order", rules_of(S.check_timeline([a, b])))

    def test_malformed(self):
        c = S.Cue(1, "1", None, None, ["Hi"], timecode_error="bad")
        self.assertIn("time_malformed", rules_of(S.check_timeline([c])))

    def test_off_frame(self):
        fs = S.check_timeline([cue("Hi", 1010, 2010)], {"frame_ms": 40})
        self.assertIn("time_off_frame", rules_of(fs))

    def test_off_frame_disabled_by_default(self):
        fs = S.check_timeline([cue("Hi", 1010, 2010)])
        self.assertNotIn("time_off_frame", rules_of(fs))

    def test_untimed_skipped(self):
        fs = S.check_timeline([S.Cue(1, "", None, None, ["plain"])])
        self.assertEqual(fs, [])


class TestTextRules(unittest.TestCase):
    def test_line_too_long_latin(self):
        self.assertIn("line_too_long", rules_of(S.check_timeline([cue("x" * 50)])))

    def test_cjk_width_two(self):
        self.assertIn("line_too_long", rules_of(S.check_timeline([cue("字" * 25)])))

    def test_cjk_within_limit(self):
        self.assertNotIn("line_too_long", rules_of(S.check_timeline([cue("字" * 20)])))

    def test_too_many_lines(self):
        fs = S.check_timeline([cue("", lines=["a", "b", "c"])])
        self.assertIn("too_many_lines", rules_of(fs))

    def test_empty_cue(self):
        fs = S.check_timeline([S.Cue(1, "1", 0, 1000, [])])
        self.assertIn("cue_empty", rules_of(fs))

    def test_edge_space(self):
        self.assertIn("edge_space", rules_of(S.check_timeline([cue("", lines=[" hi "])])))

    def test_multi_space(self):
        self.assertIn("multi_space", rules_of(S.check_timeline([cue("", lines=["a  b"])])))

    def test_invisible_char(self):
        fs = S.check_timeline([cue("", lines=["a\u200bb"])])
        self.assertIn("invisible_char", rules_of(fs))
        self.assertTrue(any("U+200B" in f.message for f in fs))

    def test_cps_too_high(self):
        self.assertIn("cps_too_high", rules_of(S.check_timeline([cue("a" * 40, 0, 1000)])))

    def test_cps_cjk_limit(self):
        self.assertIn("cps_too_high", rules_of(S.check_timeline([cue("字" * 12, 0, 1000)])))

    def test_cps_ok(self):
        self.assertNotIn("cps_too_high", rules_of(S.check_timeline([cue("a" * 20, 0, 3000)])))

    def test_display_width(self):
        self.assertEqual(S.display_width("ab"), 2)
        self.assertEqual(S.display_width("汉字"), 4)


class TestBilingual(unittest.TestCase):
    def test_number_mismatch(self):
        s = [cue("Wir haben 3 Stück", 0, 2000)]
        t = [cue("我们订购了 5 件", 0, 2000)]
        self.assertIn("number", rules_of(S.check_bilingual(s, t)))

    def test_number_match(self):
        s = [cue("Wir haben 3 Stück", 0, 2000)]
        t = [cue("我们订购了 3 件", 0, 2000)]
        self.assertNotIn("number", rules_of(S.check_bilingual(s, t)))

    def test_german_decimal_comma_not_false_positive(self):
        """德语 2,5 与中文 2.5 是同一个数，不该报数字不一致。"""
        s = [cue("Das wiegt 2,5 kg", 0, 2000)]
        t = [cue("重 2.5 公斤", 0, 2000)]
        self.assertNotIn("number", rules_of(S.check_bilingual(s, t)))

    def test_german_decimal_vs_wrong_integer(self):
        s = [cue("Das wiegt 2,5 kg", 0, 2000)]
        t = [cue("重 25 公斤", 0, 2000)]
        self.assertIn("number", rules_of(S.check_bilingual(s, t)))

    def test_german_thousand_dot(self):
        s = [cue("Wir haben 1.000 Stück", 0, 2000)]
        t = [cue("我们有 1000 件", 0, 2000)]
        self.assertNotIn("number", rules_of(S.check_bilingual(s, t)))

    def test_placeholder_mismatch(self):
        s = [cue("Kontakt {name}", 0, 2000)]
        t = [cue("联系 {user}", 0, 2000)]
        self.assertIn("placeholder", rules_of(S.check_bilingual(s, t)))

    def test_placeholder_kept(self):
        s = [cue("Kontakt {name}", 0, 2000)]
        t = [cue("请联系 {name}", 0, 2000)]
        self.assertNotIn("placeholder", rules_of(S.check_bilingual(s, t)))

    def test_omission(self):
        s = [cue("Das ist wichtig", 0, 2000)]
        t = [S.Cue(1, "1", 0, 2000, [])]
        rules = rules_of(S.check_bilingual(s, t))
        self.assertTrue("empty_translation" in rules or "cue_empty" in rules)

    def test_glossary(self):
        s = [cue("Portaria do INMETRO", 0, 2000)]
        t = [cue("INMETRO 的法规", 0, 2000)]
        fs = S.check_bilingual(s, t, glossary=[("INMETRO", "巴西国家计量质量和技术研究院")])
        self.assertIn("glossary", rules_of(fs))

    def test_forbidden_term(self):
        s = [cue("Use the APP", 0, 2000)]
        t = [cue("使用 app", 0, 2000)]
        fs = S.check_bilingual(s, t, forbidden=[("APP", "app")])
        self.assertIn("term_forbidden", rules_of(fs))

    def test_cue_count_mismatch(self):
        s = [cue("a", 0, 1000)]
        t = [cue("甲", 0, 1000), cue("乙", 1100, 2000, index=2)]
        self.assertIn("cue_count", rules_of(S.check_bilingual(s, t)))

    def test_timecode_drift(self):
        s = [cue("Hallo", 1000, 2000)]
        t = [cue("你好", 1500, 2500)]
        self.assertIn("timecode_drift", rules_of(S.check_bilingual(s, t)))

    def test_timecode_drift_within_limit(self):
        s = [cue("Hallo", 1000, 2000)]
        t = [cue("你好", 1050, 2050)]
        self.assertNotIn("timecode_drift", rules_of(S.check_bilingual(s, t)))

    def test_duration_ratio(self):
        s = [cue("Hallo", 0, 1000)]
        t = [cue("你好", 0, 4000)]
        self.assertIn("duration_ratio", rules_of(S.check_bilingual(s, t)))

    def test_duration_ratio_ok(self):
        s = [cue("Hallo", 0, 2000)]
        t = [cue("你好", 0, 2600)]
        self.assertNotIn("duration_ratio", rules_of(S.check_bilingual(s, t)))


class TestCanonNumber(unittest.TestCase):
    def test_german_decimal(self):
        self.assertEqual(canon_number("2,5"), "2.5")

    def test_english_decimal(self):
        self.assertEqual(canon_number("2.5"), "2.5")

    def test_german_thousand(self):
        self.assertEqual(canon_number("1.000"), "1000")

    def test_english_thousand(self):
        self.assertEqual(canon_number("1,000"), "1000")

    def test_brazilian_format(self):
        self.assertEqual(canon_number("1.250,00"), "1250")

    def test_us_format(self):
        self.assertEqual(canon_number("1,250.00"), "1250")

    def test_percent(self):
        self.assertEqual(canon_number("50%"), "50%")
        self.assertEqual(canon_number("50,5%"), "50.5%")

    def test_integer(self):
        self.assertEqual(canon_number("25"), "25")

    def test_trailing_zeros_normalized(self):
        self.assertEqual(canon_number("1.50"), "1.5")

    def test_zero(self):
        self.assertEqual(canon_number("0.0"), "0")


class TestCheckSubtitles(unittest.TestCase):
    def test_bilingual_result_shape(self):
        r = S.check_subtitles("1\n00:00:01,000 --> 00:00:02,000\nHallo\n",
                              "1\n00:00:01,000 --> 00:00:02,000\n你好\n")
        self.assertEqual(r["src_cues"], 1)
        self.assertEqual(r["tgt_cues"], 1)
        self.assertIn("summary", r)
        self.assertIn("findings", r)
        self.assertIn("cues", r)

    def test_single_file_mode(self):
        r = S.check_subtitles("1\n00:00:02,000 --> 00:00:01,000\nHallo\n")
        self.assertIn("time_reversed", [f["rule"] for f in r["findings"]])

    def test_summary_counts(self):
        r = S.check_subtitles("1\n00:00:02,000 --> 00:00:01,000\nHallo\n")
        s = r["summary"]
        self.assertEqual(s["total"], s["error"] + s["warn"] + s["info"])

    def test_report_text(self):
        r = S.check_subtitles("1\n00:00:02,000 --> 00:00:01,000\nHallo\n")
        txt = S.report_text(r)
        self.assertIn("time_reversed", txt)
        self.assertIn("问题：", txt)

    def test_empty_src(self):
        r = S.check_subtitles("", "1\n00:00:01,000 --> 00:00:02,000\n你好\n")
        self.assertIn("src_empty", [f["rule"] for f in r["findings"]])

    def test_cue_as_dict(self):
        d = cue("Hi", 0, 1000).as_dict()
        self.assertEqual(d["index"], 1)
        self.assertIn("-->", d["timecode"])


if __name__ == "__main__":
    unittest.main()
