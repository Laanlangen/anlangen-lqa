"""字幕级质检：把 SRT / WebVTT 解析成带时间轴的 cue，再跑双语对齐检查。

与 lqa.extract 里 `_subtitle_text` 的区别：那个函数只抽纯文本（给翻译用），
这里保留时间码，因为字幕精标要查的恰恰是时间轴——两条重叠、停留过短、
译文比原文晚出半秒，都是评分表上的扣分项。

设计取向和 lqa.lqa 一致：每条 finding 都能指到「第几条、哪个时间码、
哪条规则、原文/译文是什么、怎么改」。解析阶段不做猜测性修复——
时间码写错就原样标为非法，交回人工判断。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .lqa import Finding, check_pair

# --------------------------------------------------------------------------- #
# 解析
# --------------------------------------------------------------------------- #
_TS_FULL = re.compile(
    r"^\s*(\d{1,3}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,3}):(\d{2}):(\d{2})[,.](\d{1,3})"
)
_TS_SHORT = re.compile(
    r"^\s*(\d{1,3}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,3}):(\d{2})[,.](\d{1,3})"
)
_TAG = re.compile(r"<[^>]+>|\{\\[^}]*\}")


def _ms(h: str, m: str, s: str, frac: str) -> int:
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(frac.ljust(3, "0")[:3])


def fmt_ms(ms: Optional[int]) -> str:
    if ms is None:
        return "-"
    ms = max(0, int(ms))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, milli = divmod(rem, 1000)
    return "%02d:%02d:%02d,%03d" % (h, m, s, milli)


@dataclass
class Cue:
    index: int                      # 出现顺序（1 起）
    label: str = ""                 # 文件里写的序号，可能为空或不连续
    start_ms: Optional[int] = None
    end_ms: Optional[int] = None
    lines: List[str] = field(default_factory=list)
    lineno: int = 0
    timecode_error: str = ""        # 非空表示时间码行无法解析

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def timed(self) -> bool:
        return self.start_ms is not None and self.end_ms is not None

    @property
    def duration_ms(self) -> int:
        if not self.timed:
            return 0
        return self.end_ms - self.start_ms

    def timecode(self) -> str:
        if self.timecode_error:
            return self.timecode_error
        if not self.timed:
            return "-"
        return "%s --> %s" % (fmt_ms(self.start_ms), fmt_ms(self.end_ms))

    def as_dict(self) -> dict:
        return {"index": self.index, "label": self.label,
                "timecode": self.timecode(), "text": self.text,
                "lineno": self.lineno}


def _parse_timecode(line: str) -> Optional[Tuple[int, int]]:
    m = _TS_FULL.match(line)
    if m:
        g = m.groups()
        return _ms(g[0], g[1], g[2], g[3]), _ms(g[4], g[5], g[6], g[7])
    m = _TS_SHORT.match(line)
    if m:
        g = m.groups()
        return _ms("0", g[0], g[1], g[2]), _ms("0", g[3], g[4], g[5])
    return None


def _clean(line: str) -> str:
    return _TAG.sub("", line).strip()


def parse_srt(raw: str) -> List[Cue]:
    text = (raw or "").replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    lines = text.split("\n")
    cues: List[Cue] = []
    i, n = 0, len(lines)
    while i < n:
        if not lines[i].strip():
            i += 1
            continue
        block_start = i + 1
        block: List[str] = []
        while i < n and lines[i].strip():
            block.append(lines[i])
            i += 1
        cue = Cue(index=len(cues) + 1, lineno=block_start)
        # 认 --> 也认 -> 这类手误，否则会被当成正文放过去
        tc_pos = -1
        for k, ln in enumerate(block):
            if "-->" in ln or "->" in ln:
                tc_pos = k
                break
        if tc_pos < 0:
            body = [_clean(ln) for ln in block if _clean(ln)]
            if body:
                cue.lines = body
                cues.append(cue)
            continue
        if tc_pos > 0:
            cue.label = block[0].strip()
        parsed = _parse_timecode(block[tc_pos])
        if parsed is None:
            cue.timecode_error = block[tc_pos].strip()
        else:
            cue.start_ms, cue.end_ms = parsed
        cue.lines = [_clean(ln) for ln in block[tc_pos + 1:]]
        cue.lines = [ln for ln in cue.lines if ln]
        cues.append(cue)
    return cues


def parse_vtt(raw: str) -> List[Cue]:
    text = (raw or "").replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    lines = text.split("\n")
    cues: List[Cue] = []
    i, n = 0, len(lines)
    while i < n:
        s = lines[i].strip()
        if not s or s.upper().startswith("WEBVTT") or s.startswith("NOTE") or s.startswith("STYLE"):
            i += 1
            continue
        label = ""
        if "-->" not in s and "->" not in s:
            nxt = lines[i + 1] if i + 1 < n else ""
            if "-->" in nxt or "->" in nxt:
                label = s
                i += 1
                s = lines[i].strip()
            else:
                i += 1
                continue
        cue = Cue(index=len(cues) + 1, label=label, lineno=i + 1)
        parsed = _parse_timecode(s)
        if parsed is None:
            cue.timecode_error = s
        else:
            cue.start_ms, cue.end_ms = parsed
        i += 1
        body: List[str] = []
        while i < n and lines[i].strip():
            cleaned = _clean(lines[i])
            if cleaned:
                body.append(cleaned)
            i += 1
        cue.lines = body
        cues.append(cue)
    return cues


def parse(raw: str, fmt: str = "auto") -> List[Cue]:
    fmt = (fmt or "auto").lower()
    if fmt == "srt":
        return parse_srt(raw)
    if fmt in ("vtt", "webvtt"):
        return parse_vtt(raw)
    head = (raw or "")[:400].lstrip("\ufeff")
    if head.lstrip().upper().startswith("WEBVTT"):
        return parse_vtt(raw)
    return parse_srt(raw)


# --------------------------------------------------------------------------- #
# 阈值
# --------------------------------------------------------------------------- #
DEFAULT_LIMITS = {
    "max_lines": 2,              # 每条最多几行
    "max_width": 42,             # 每行显示宽度上限（CJK 按 2 计）
    "min_duration_ms": 700,      # 最短停留
    "max_duration_ms": 7000,     # 最长停留
    "min_gap_ms": 40,            # 相邻最小间隔
    "max_cps_latin": 17.0,       # 拉丁语种每秒字符数
    "max_cps_cjk": 9.0,          # CJK 每秒字符数
    "max_timecode_drift_ms": 200,  # 译文与原文时间码允许的最大偏差
    "frame_ms": 0,               # 帧对齐检查，0 为关闭
}

_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\u0e00-\u0e7f]")
_INVISIBLE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff\u00a0\u3000\u00ad]")
_NUM = re.compile(r"\d+(?:[.,]\d+)*%?")
_PLACEHOLDER = re.compile(
    r"\{\{\s*\w+\s*\}\}|\{[A-Za-z_]\w*\}|%[sdif]|\$\{[^}]+\}|\[\[[A-Za-z_]+\]\]"
)


def display_width(s: str) -> int:
    """粗略显示宽度：CJK / 全角按 2，其余按 1。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in s or "")


def _is_cjk_heavy(s: str) -> bool:
    cjk = len(_CJK_RE.findall(s or ""))
    return cjk * 2 >= max(1, len((s or "").replace(" ", "")))


def char_count(s: str) -> int:
    return len(re.sub(r"\s+", "", s or ""))


# --------------------------------------------------------------------------- #
# 规则：单文件时间轴与文本规范
# --------------------------------------------------------------------------- #
def check_timeline(cues: Sequence[Cue], limits: Optional[Dict] = None,
                   side: str = "tgt") -> List[Finding]:
    """时间轴与文本规范检查。side 只影响提示措辞（src / tgt）。"""
    lim = dict(DEFAULT_LIMITS)
    if limits:
        lim.update(limits)
    out: List[Finding] = []
    frame = int(lim.get("frame_ms") or 0)

    for c in cues:
        if c.timecode_error:
            out.append(Finding(c.index, "time_malformed", "error",
                               "时间码无法解析，应为 HH:MM:SS,mmm --> HH:MM:SS,mmm",
                               "", c.timecode_error))
            continue
        if not c.timed:
            continue
        if c.end_ms <= c.start_ms:
            out.append(Finding(c.index, "time_reversed", "error",
                               "结束时间不晚于开始时间（时长 %d ms）" % c.duration_ms,
                               "", c.text))
            continue
        d = c.duration_ms
        if d < lim["min_duration_ms"]:
            out.append(Finding(c.index, "time_too_short", "warn",
                               "停留过短：%d ms < %d ms" % (d, lim["min_duration_ms"]),
                               "", c.text))
        if d > lim["max_duration_ms"]:
            out.append(Finding(c.index, "time_too_long", "warn",
                               "停留过长：%d ms > %d ms" % (d, lim["max_duration_ms"]),
                               "", c.text))
        if frame:
            for label, v in (("开始", c.start_ms), ("结束", c.end_ms)):
                if v % frame:
                    out.append(Finding(c.index, "time_off_frame", "warn",
                                       "%s时间 %s 未对齐 %d ms 帧" % (label, fmt_ms(v), frame),
                                       "", c.text))

        if not c.lines:
            out.append(Finding(c.index, "cue_empty", "error",
                               "该条只有时间码没有文本", "", ""))
            continue
        if len(c.lines) > lim["max_lines"]:
            out.append(Finding(c.index, "too_many_lines", "error",
                               "%d 行 > 上限 %d 行" % (len(c.lines), lim["max_lines"]),
                               "", c.text))
        for ln in c.lines:
            w = display_width(ln)
            if w > lim["max_width"]:
                out.append(Finding(c.index, "line_too_long", "error",
                                   "行长 %d > 上限 %d（该行：%s）" % (w, lim["max_width"], ln),
                                   "", c.text))
            if ln != ln.strip():
                out.append(Finding(c.index, "edge_space", "warn",
                                   "行首或行尾有多余空格", "", repr(ln)))
            if re.search(r"[ \t]{2,}", ln):
                out.append(Finding(c.index, "multi_space", "warn",
                                   "行内出现连续空格", "", repr(ln)))
            inv = _INVISIBLE.findall(ln)
            if inv:
                out.append(Finding(c.index, "invisible_char", "error",
                                   "含不可见/不换行空格字符：%s"
                                   % " ".join("U+%04X" % ord(x) for x in sorted(set(inv))),
                                   "", repr(ln)))
        if d > 0:
            cps = char_count(c.text) / (d / 1000.0)
            limit = lim["max_cps_cjk"] if _is_cjk_heavy(c.text) else lim["max_cps_latin"]
            if cps > limit:
                out.append(Finding(c.index, "cps_too_high", "warn",
                                   "阅读速度 %.1f 字/秒 > 上限 %.1f" % (cps, limit),
                                   "", c.text))

    timed = [c for c in cues if c.timed and not c.timecode_error]
    for a, b in zip(timed, timed[1:]):
        if b.start_ms < a.end_ms:
            out.append(Finding(b.index, "time_overlap", "error",
                               "与上一条重叠 %d ms（上一条结束 %s）"
                               % (a.end_ms - b.start_ms, fmt_ms(a.end_ms)),
                               "", b.text))
        elif b.start_ms - a.end_ms < lim["min_gap_ms"]:
            out.append(Finding(b.index, "gap_too_small", "warn",
                               "与上一条间隔仅 %d ms < %d ms"
                               % (b.start_ms - a.end_ms, lim["min_gap_ms"]),
                               "", b.text))
    for i in range(1, len(timed)):
        if timed[i].start_ms < timed[i - 1].start_ms:
            out.append(Finding(timed[i].index, "time_out_of_order", "error",
                               "开始时间早于上一条（上一条开始 %s）"
                               % fmt_ms(timed[i - 1].start_ms),
                               "", timed[i].text))
    return out


# --------------------------------------------------------------------------- #
# 规则：双语字幕对齐
# --------------------------------------------------------------------------- #
def check_bilingual(src: Sequence[Cue], tgt: Sequence[Cue],
                    limits: Optional[Dict] = None,
                    src_lang: str = "", tgt_lang: str = "",
                    glossary: Sequence[Tuple[str, str]] = (),
                    forbidden: Sequence[Tuple[str, str]] = (),
                    ambiguous: Sequence[Tuple[str, str]] = ()) -> List[Finding]:
    """原文字幕 vs 译文字幕：逐条复用 lqa.check_pair 的 9 类规则，再加时间码一致性。

    字幕场景特有的三条：
      - timecode_drift   译文时间码与原文偏差过大（译文晚出/早出观众会看到错位）
      - cue_count        条数不一致
      - duration_ratio   译文停留时间与原文差距过大（语速不同是正常的，但差太多通常有问题）
    """
    lim = dict(DEFAULT_LIMITS)
    if limits:
        lim.update(limits)
    out: List[Finding] = []

    if len(src) != len(tgt):
        out.append(Finding(-1, "cue_count", "error",
                           "字幕条数不一致：原文 %d 条，译文 %d 条" % (len(src), len(tgt))))

    for i in range(min(len(src), len(tgt))):
        s, t = src[i], tgt[i]
        # 复用文档质检的 9 类规则：数字、占位符、术语、禁用译法、漏译、长度比等
        out.extend(check_pair(s.text, t.text, seg=t.index,
                              src_lang=src_lang, tgt_lang=tgt_lang,
                              glossary=glossary, forbidden=forbidden,
                              ambiguous=ambiguous))
        if s.timed and t.timed:
            drift = abs(t.start_ms - s.start_ms)
            if drift > lim["max_timecode_drift_ms"]:
                out.append(Finding(t.index, "timecode_drift", "warn",
                                   "译文开始时间与原文差 %d ms > %d ms（原文 %s / 译文 %s）"
                                   % (drift, lim["max_timecode_drift_ms"],
                                      fmt_ms(s.start_ms), fmt_ms(t.start_ms)),
                                   s.text, t.text))
            if s.duration_ms > 0:
                ratio = t.duration_ms / s.duration_ms
                if ratio < 0.5 or ratio > 2.0:
                    out.append(Finding(t.index, "duration_ratio", "warn",
                                       "译文停留时长是原文的 %.2f 倍（原文 %d ms / 译文 %d ms）"
                                       % (ratio, s.duration_ms, t.duration_ms),
                                       s.text, t.text))
    return out


# --------------------------------------------------------------------------- #
# 汇总
# --------------------------------------------------------------------------- #
def check_subtitles(src_raw: str, tgt_raw: str = "", *,
                    src_fmt: str = "auto", tgt_fmt: str = "auto",
                    limits: Optional[Dict] = None,
                    src_lang: str = "", tgt_lang: str = "",
                    glossary: Sequence[Tuple[str, str]] = (),
                    forbidden: Sequence[Tuple[str, str]] = (),
                    ambiguous: Sequence[Tuple[str, str]] = ()) -> Dict:
    """一站式入口。tgt_raw 为空时只做单文件时间轴与文本规范检查。"""
    src = parse(src_raw, src_fmt)
    out: List[Finding] = []
    if tgt_raw:
        tgt = parse(tgt_raw, tgt_fmt)
        out += check_timeline(tgt, limits)
        out += check_bilingual(src, tgt, limits, src_lang, tgt_lang,
                               glossary, forbidden, ambiguous)
        if not src:
            out.append(Finding(-1, "src_empty", "error", "原文字幕解析结果为空", "", ""))
    else:
        # 单文件模式：只查时间轴与文本规范，措辞上不假装有译文
        tgt = src
        out += check_timeline(src, limits)
        for f in out:
            f.src, f.tgt = f.tgt, ""

    sev = {"error": 0, "warn": 0, "info": 0}
    by_rule: Dict[str, int] = {}
    for f in out:
        sev[f.severity] = sev.get(f.severity, 0) + 1
        by_rule[f.rule] = by_rule.get(f.rule, 0) + 1

    return {
        "mode": "bilingual" if tgt_raw else "single",
        "src_cues": len(src),
        "tgt_cues": len(tgt) if tgt_raw else 0,
        "summary": {"total": len(out), **sev,
                    "by_rule": dict(sorted(by_rule.items(), key=lambda kv: -kv[1]))},
        "findings": [f.as_dict() for f in out],
        "cues": {"src": [c.as_dict() for c in src], "tgt": [c.as_dict() for c in tgt]},
    }


def report_text(result: Dict) -> str:
    s = result["summary"]
    if result.get("mode") == "single":
        head = "共 %d 条字幕，发现 %d 个问题（错误 %d / 警告 %d / 提示 %d）" % (
            result["src_cues"], s["total"], s.get("error", 0), s.get("warn", 0), s.get("info", 0))
    else:
        head = "原文 %d 条 / 译文 %d 条，发现 %d 个问题（错误 %d / 警告 %d / 提示 %d）" % (
            result["src_cues"], result["tgt_cues"], s["total"],
            s.get("error", 0), s.get("warn", 0), s.get("info", 0))
    lines = [head]
    if s.get("by_rule"):
        lines.append("按规则：" + "，".join("%s×%d" % (k, v) for k, v in s["by_rule"].items()))
    lines.append("")
    for f in result["findings"]:
        head = "[%s] #%d %s" % (f["severity"].upper(), f["seg"], f["rule"])
        lines.append(head)
        lines.append("    问题：" + f["message"])
        if f.get("src"):
            lines.append("    原文：" + f["src"].replace("\n", " ⏎ "))
        if f.get("tgt"):
            lines.append("    译文：" + f["tgt"].replace("\n", " ⏎ "))
    return "\n".join(lines)
