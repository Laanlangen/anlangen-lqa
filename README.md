# anlangen-lqa

## English Summary

**anlangen-lqa** is a localization QA and translation-memory engine for cross-border trade documents (PDF / DOCX / PPTX / XLSX / HTML / plain text / scanned images), usable as a CLI, a Python package, or through the merged `/lqa` page in [anlangen](https://github.com/Laanlangen/anlangen).

**Real local run (actual UI, not mockups; all sample data is fictional; UI is Chinese):**

![Localization QA: 3 segments checked, 2 errors and 1 warning](docs/demo_lqa.png)

*3-segment EN→ZH sample → 2 errors + 1 warning (terminology consistency, forbidden term, number mismatch); per-client termbase matched 1 term.*

**What it does**
- **9 QA rule families with segment-level localization:** numbers / units, placeholders, terminology consistency, forbidden renderings, ambiguous terms, omission/copy-paste, length ratio anomaly, half-width punctuation and segment misalignment. Every finding reports the segment, rule, source and target — not a vague "QA failed".
- **Termbases isolated per client / industry:** one term may have different approved and forbidden renderings per client; entries carry group, client, source, note and ambiguity flag.
- **Translation memory (TM):** exact + fuzzy matching (default threshold 0.80), isolated by client + glossary fingerprint; old translations are refused when numbers or placeholders differ. Measured on a 3-segment document with 1 segment edited: only 1 segment was retranslated on the second pass (model calls 3 → 1).
- **Layout reconstruction:** DOCX / HTML tables rendered as GFM Markdown, PDF headers and footers repeated across pages stripped, monospaced tabular blocks converted to Markdown tables.
- **Scanned-document OCR:** images and textless PDFs via RapidOCR or Tesseract CLI (falls back honestly if no backend is installed; never invents text).
- **Subtitle-level QA (`lqa subtitle`):** keeps the time axis instead of flattening cues to text. 15 timeline / text rules (malformed, reversed, out-of-order, overlapping cues, duration and gap bounds, frame alignment, line count, line width with CJK counted as width 2, reading speed CPS, edge / consecutive spaces, invisible characters) plus bilingual cue-by-cue checks (cue-count mismatch, start-time drift, duration ratio) layered on the 9 document QA rule families, so numbers, placeholders, terminology and forbidden renderings are verified per cue.
- **Translation backends:** local Ollama first, or OpenAI-compatible API with BYOK; without a configured backend it does not pretend to translate.

**Quick start**
```bash
git clone https://github.com/Laanlangen/anlangen-lqa.git
cd anlangen-lqa
python -m unittest discover -s tests -v
python -m lqa check 原文.pdf 译文.docx --glossary terms.json --term-group 医疗器械
# end-to-end ingest with translation memory (Ollama example)
python -m lqa ingest ./客户文件 --target-lang zh --translator ollama --tm tm.json --tm-client ACME --glossary terms.json
# subtitle QA: keeps the time axis, checks timeline + bilingual cue alignment
python -m lqa subtitle examples/demo_de.srt examples/demo_zh.srt --src-lang de --tgt-lang zh --text
```

Chinese documentation continues below. License: Apache-2.0 (see `LICENSE`).

---


**面向外贸的本地化文档引擎**：语言识别 → 翻译 → 术语库 → LQA 质检，结果推回 [anlangen](https://github.com/Laanlangen/anlangen) 文档库。

## 两个仓库的分工（这条线要清楚）

```
主仓库 anlangen（通用 · 面向大多数人 · 到「解析」为止）
  抓取信源网站 + 收文档 → 通用解析 → 入库 / 检索 / 责任链 / 追踪 / 备案台账
                                    │
                                    ▼  插件契约 v1（归一化文本 + 元数据）
第二仓库 anlangen-lqa（外贸本地化 · 从解析之后开始）
  语言识别 → 翻译 → 术语库 → LQA → 双语对照 / 质检报告
```

- 主站负责**整体**：通用、覆盖面、企业背责；
- 本项目负责**细节**：外贸外文文档的本地化质量；
- 两者不靠代码耦合，只靠 [插件契约 v1](https://github.com/Laanlangen/anlangen/blob/main/docs/PLUGIN-CONTRACT.md) 联动。

主站把文档解析入库后，本项目通过 `GET /api/library/docs?full=1` **取待本地化文档**；
客户直投的文件（还没进主站的）也可以直接喂给本项目。本项目处理完把译文与质检结果推回主站。

零第三方依赖（Python 3.11+ 标准库）。PDF 需可选装 `pdfplumber` 或 `pypdf`。

## 快速开始

```bash
# 0. 先拿一张企业令牌（主站 /owner 生成，operator 即可）
export ANLANGEN_TOKEN=anl_xxx
export ANLANGEN_ENDPOINT=http://127.0.0.1:8771

# 1. 主站先把文档解析入库（主站自己就能做）
python ../anlangen/tools/import_docs.py ./客户文件 --tags 客户:ACME,巴西

# 2. 本项目从主站文档库拉取待本地化文档 → 翻译 → LQA → 推回（推荐）
python -m lqa ingest --from-library --limit 20 --target-lang zh --translator ollama \
  --glossary terms.json --term-client ACME --report lqa.json

# 3. 客户直投文件（不经过主站解析）
python -m lqa ingest ./客户文件 --tags 客户:ACME,巴西 --target-lang zh

# 3b. 带翻译记忆：相同/相近段落不重译（只重译改动段）
python -m lqa ingest ./客户文件 --target-lang zh --translator ollama \
  --tm tm.json --tm-client ACME --glossary terms.json
python -m lqa tm stats --file tm.json
python -m lqa tm list --file tm.json --client ACME

# 4. 只对一对原/译文做 LQA
python -m lqa check 原文.pdf 译文.docx --glossary terms.json --term-group 医疗器械
```

## 术语库（按客户 / 行业分组）

不是一张 CSV，而是 `terms.json`：每条术语带分组、客户、行业、来源、备注、禁用译法、歧义标记。
同一术语在不同客户 / 产业带可以有不同的译法与禁用写法。

```bash
# 把客户确认的 CSV 并入按客户归档的术语库
python -m lqa terms import examples/glossary.csv --file terms.json \
  --group 医疗器械 --client ACME --source 客户确认

python -m lqa terms list --file terms.json --client ACME
```

CSV 列：`source,target,note,forbidden,ambiguous`（禁用译法用 `|` 分隔）。
LQA 读术语库时：无客户归属的通用条目对所有客户生效；带 `client` 的只对该客户生效。

## 能力边界（说清楚比吹强）

| 能力 | 现状 |
|---|---|
| 拉取 | `--from-library` 从主站文档库取原文（`full=1`），已本地化的自动跳过（`--force` 可覆盖） |
| 直投解析 | txt/md/html/csv/json/srt/vtt/docx/pptx/xlsx 内置零依赖；PDF 走可选包；图片与无文字层 PDF 走可选 OCR（见下） |
| 版式还原 | docx 段落与表格按原顺序输出、表格转 GFM Markdown；HTML `<table>` 转 Markdown；多页 PDF 自动剥离跨页重复的页眉/页脚（公司名、文件号、页码）；纯文本等宽制表符块转 Markdown 表格 |
| 扫描件 OCR | 图片（png/jpg/bmp/tif/webp）与无文字层 PDF：RapidOCR（`pip install rapidocr_onnxruntime`）或 Tesseract CLI（PATH 或 `LQA_TESSERACT`）；PDF 光栅化需 `pypdfium2` + Pillow；**没装后端就如实说，不编正文** |
| 翻译记忆 | `--tm tm.json` 开启：精确命中直接用，相近段落（≥ 阈值默认 0.80）模糊命中；**数字/占位符不一致不复用**；按客户 + 术语表指纹隔离，术语表一改旧译文自动失效；`lqa tm stats/list` 可查 |
| 语言识别 | CJK / 拉丁停用词启发式（zh/ja/ko/en/pt/es/fr/de/it），够用即可 |
| 翻译 | 本地 `ollama` 优先；`openai` 兼容接口 BYOK；不配置就不翻译，**不会拿原文冒充译文** |
| LQA | 占位符、数字/单位、术语一致性、禁用译法、歧义词提醒、漏译/照抄、长度比、半角标点、段落错位 |
| 字幕级质检 | `lqa subtitle`：保留时间轴（不再把字幕压成纯文本）。单文件 15 条时间轴/文本规则——时间码畸形、起止倒挂、乱序、重叠、时长过短过长、间隔过小、帧对齐、行数、行宽（CJK 按宽度 2 计）、阅读速度 CPS、首尾空格、连续空格、不可见字符；给了译文再做逐条对齐——条数不符、起始时间漂移、时长比异常，并叠加上面 9 类文档规则（数字、占位符、术语、禁用译法）逐条核对。SRT / WebVTT 双格式，阈值全部可配 |
| 质检结果去向 | 不塞正文；写进 `tags`（`LQA:n`、`已本地化`）与 `--report` JSON |

## 设计约定

- **已本地化标记**：原文条打 `已本地化`，译文单独成条打 `译文`，标题加 `[译文 zh]`——再次拉取不会重复翻；
- **指纹**：主站按正文 sha256 去重，同一份文件改名/换路径不会重复入库，`id` 不变；
- **幂等重试**：批次 200 条，5xx 指数退避，413 自动拆批，403 立刻停手；
- **LQA 可定位**：每条 finding 带段号、规则、原文、译文，不是一句「质检不通过」；
- **字幕不猜时间**：时间码写错就原样标为非法，不做猜测性自动修复——时间轴是标注员的责任，工具只负责指出来；
- **数字跨语种归一**：德语 `2,5`、英语 `2.5`、千位 `1.000` / `1,000` 归一到同一形式再比对，避免把分隔符差异误报成数字不一致，同时 `2,5` vs `25` 仍然查得出来。

## 测试

```bash
python -m unittest discover -s tests -v      # 132 项，零第三方依赖
```

## 版本记录

- 2026-12-31：字幕级质检（`lqa/subtitle.py`、`lqa subtitle`）——保留时间轴的 15 条时间轴/文本规则 + 逐条双语对齐（条数、时间漂移、时长比），叠加原有 9 类规则；数字归一化修正德语小数逗号与千位点的跨语种误报。测试 61 → 132 项。
- 2026-12-17：扫描件 OCR（RapidOCR / Tesseract，图片 + 无文字层 PDF）、版式还原（docx/HTML 表格转 Markdown、PDF 页眉页脚剥离）、翻译记忆（`lqa/tm.py`，只重译改动段，数字与占位符不一致不复用）。
- 2026-12-16：对齐分工，从主站文档库拉取待本地化文档；术语库按客户 / 行业分组。

## 路线图

- [x] 扫描件 OCR 与版式还原（表格、页眉页脚剥离）
- [x] 翻译缓存与翻译记忆（只重译改动段）
- [x] 字幕级质检（时间轴保留 + 逐条双语对齐）
- [ ] 语种专属排版规则组（德语引号 / 破折号 / 单位空格，已有独立实现可合入）
- [ ] 术语库从客户历史译文自动抽取（可从 `tm.json` 抽取候选）
- [ ] 大湾区产业带词库预制（佛山家具 / 中山灯饰 / 东莞电子 / 广州美妆）
- [ ] LQA Web 面板（与主站 `/owner` 联动）
- [ ] LibreOffice 预处理老格式 Office
