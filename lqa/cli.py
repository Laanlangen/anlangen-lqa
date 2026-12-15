"""命令行入口。

  python -m lqa ingest ./客户文件 --token anl_xxx --tags 客户:ACME
  python -m lqa ingest https://www.gov.br/.../portaria.pdf --level private
  python -m lqa ingest ./文件 --target-lang zh --translator ollama
  python -m lqa check 原文.pdf 译文.docx --glossary examples/glossary.csv
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__, config
from . import extract as ex
from . import translate as tr
from .lqa import check_doc, load_glossary, summarize
from .pipeline import build_docs
from .push import PushError, push


def _csv(s: str) -> list:
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def _print(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def cmd_ingest(args) -> int:
    docs, skipped = ex.collect(args.paths)
    glossary = load_glossary(args.glossary)
    translator = tr.build(args.translator, model=args.model)
    if args.stats or args.report:
        pass
    out, meta = build_docs(docs, target_lang=args.target_lang, translator=translator,
                           glossary=glossary, level=args.level, tags=_csv(args.tags))
    for d in out:
        if args.source and not d.get("source"):
            d["source"] = args.source
    result = {
        "plugin": {"name": args.plugin_name, "version": __version__},
        "files": len(args.paths), "parsed": len(docs), "skipped_files": skipped,
        "cache": meta["stats"], "docs": len(out),
    }
    if args.dry_run:
        result["dry_run"] = True
        result["preview"] = [{"title": d.get("title"), "lang": d.get("lang"),
                              "level": d.get("level"), "tags": d.get("tags", []),
                              "chars": len(d.get("text", ""))} for d in out[:20]]
    else:
        if not out:
            print("没有可推送的文档（全部解析失败或被跳过）", file=sys.stderr)
            return 2
        try:
            got = push(out, endpoint=args.endpoint, token=args.token,
                       plugin_name=args.plugin_name, batch=args.batch,
                       log=lambda s: print("· " + s, file=sys.stderr))
        except PushError as e:
            print("推送失败：%s" % e, file=sys.stderr)
            return 3
        result["ingest"] = got
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            json.dump({"summary": result, "detail": meta["detail"]}, f,
                      ensure_ascii=False, indent=2)
        result["report"] = os.path.abspath(args.report)
    _print(result)
    return 0


def cmd_check(args) -> int:
    src_doc, why = ex.extract_file(args.src)
    if not src_doc:
        print("原文解析失败：%s" % why, file=sys.stderr)
        return 2
    tgt_doc, why = ex.extract_file(args.tgt)
    if not tgt_doc:
        print("译文解析失败：%s" % why, file=sys.stderr)
        return 2
    glossary = load_glossary(args.glossary)
    fs = check_doc(src_doc.text, tgt_doc.text,
                   src_lang=args.src_lang or src_doc.lang,
                   tgt_lang=args.tgt_lang or tgt_doc.lang, glossary=glossary)
    out = {"src": args.src, "tgt": args.tgt, "summary": summarize(fs),
           "findings": [f.as_dict() for f in fs]}
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        out["report"] = os.path.abspath(args.report)
    _print(out)
    return 0 if not out["summary"].get("error") else 1


def cmd_extract(args) -> int:
    docs, skipped = ex.collect(args.paths)
    _print({"docs": [{"title": d.title, "path": d.path, "chars": len(d.text),
                      "lang": d.lang, "ext": d.ext} for d in docs],
            "skipped": skipped})
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="lqa", description="anlangen-lqa：外贸本地化文档引擎")
    p.add_argument("--version", action="version", version="anlangen-lqa " + __version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("ingest", help="解析文件/文件夹/网址并推送到主站文档库")
    a.add_argument("paths", nargs="+")
    a.add_argument("--endpoint", default=config.ENDPOINT)
    a.add_argument("--token", default=config.TOKEN)
    a.add_argument("--plugin-name", default="anlangen-lqa")
    a.add_argument("--level", default="", choices=["", "private", "shared"])
    a.add_argument("--tags", default="", help="逗号分隔，如 政策,巴西")
    a.add_argument("--source", default="", help="发布方/客户名，文档没带时补上")
    a.add_argument("--target-lang", default="", help="要翻译成的语言，如 zh")
    a.add_argument("--translator", default="none", choices=["none", "ollama", "openai"])
    a.add_argument("--model", default="")
    a.add_argument("--glossary", default="", help="术语表 CSV（source,target）")
    a.add_argument("--batch", type=int, default=config.BATCH)
    a.add_argument("--dry-run", action="store_true")
    a.add_argument("--stats", action="store_true", help="保留参数，输出里始终含统计")
    a.add_argument("--report", default="", help="把质检明细写成 JSON")
    a.set_defaults(fn=cmd_ingest)

    c = sub.add_parser("check", help="对一份原文和一份译文做 LQA")
    c.add_argument("src")
    c.add_argument("tgt")
    c.add_argument("--src-lang", default="")
    c.add_argument("--tgt-lang", default="")
    c.add_argument("--glossary", default="")
    c.add_argument("--report", default="")
    c.set_defaults(fn=cmd_check)

    e = sub.add_parser("extract", help="只看解析结果，不推送")
    e.add_argument("paths", nargs="+")
    e.set_defaults(fn=cmd_extract)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
