# anlangen-lqa

**面向外贸的本地化外文文档引擎**：抓取客户文档与信源网站 → 解析 → 语言识别 → 翻译 → LQA 质检 → 推送到 [anlangen](https://github.com/Laanlangen/anlangen) 文档库。

它是 anlangen 体系里的**第二个项目**，负责「细节」：anlangen 管企业责任链、追踪、备案台账与通用情报；本项目管文档的本地化质量。两者不靠代码耦合，只靠 [插件契约 v1](https://github.com/Laanlangen/anlangen/blob/main/docs/PLUGIN-CONTRACT.md) 联动——本项目升级解析器、换翻译模型，都不动主站。

零第三方依赖（Python 3.11+ 标准库）。PDF 需可选装 `pdfplumber` 或 `pypdf`。

## 为什么是「一个引擎两路入口」

外贸客户的信息有两类，过去是分开的：

1. **公开信源**：巴西 INMETRO、美国 FDA、海关公告——网站抓取；
2. **客户文档**：对方发来的 PDF/Word/Excel/PPT/字幕——散在文件夹里，没人翻译、没人校对。

本项目的抓取引擎把两路都收进来，走同一条流水线，最后汇到主站的同一个文档库：

```
  信源网址 ─┐
             ├─► 解析(extract) ─► 语言识别 ─► 翻译(可选) ─► LQA ─► ingest
  客户文件 ─┘                                                    │
                                                                 ▼
                                          POST /api/library/ingest（契约 v1）
```

## 快速开始

```bash
# 1. 先拿一张企业令牌（主站 /owner 生成，operator 即可）
export ANLANGEN_TOKEN=anl_xxx
export ANLANGEN_ENDPOINT=http://127.0.0.1:8771

# 2. 只看解析结果（不联网，不推送）
python -m lqa extract ./客户文件 examples/sample_pt.txt

# 3. 推送到文档库（默认 private，不进共享池）
python -m lqa ingest ./客户文件 --tags 客户:ACME,巴西

# 4. 抓一个官网 URL 并推送
python -m lqa ingest https://www.gov.br/inmetro/... --level private

# 5. 翻译成中文 + 术语表 + 质检报告
python -m lqa ingest ./客户文件 --target-lang zh --translator ollama \
  --model qwen2.5:7b --glossary examples/glossary.csv --report lqa.json

# 6. 只对一对原/译文做 LQA
python -m lqa check 原文.pdf 译文.docx --glossary examples/glossary.csv
```

## 能力边界（说清楚比吹强）

| 能力 | 现状 |
|---|---|
| 解析 | txt/md/html/csv/json/srt/vtt/docx/pptx/xlsx **内置零依赖**；pdf 走可选包；扫描件需 OCR（未做） |
| 翻译 | 本地 `ollama` 优先；`openai` 兼容接口 BYOK；不配置就只入库不翻译，**不会拿原文冒充译文** |
| LQA | 占位符、数字/单位、术语表、漏译/照抄、长度比、中文半角标点、段落错位 |
| 质检结果去向 | 不塞正文；写进 `tags`（`LQA:n`）与 `--report` JSON |
| 密级 | 默认 `private`；要进共享池必须显式 `--level shared` |

## 设计约定

- **指纹**：主站按正文 sha256 去重，同一份文件改名/换路径不会重复入库，`id` 不变；
- **译文单独成条**：`text` 放原文，译文另起一条并打 `译文` 标签，标题加 `[译文 zh]` 前缀；
- **幂等重试**：批次 200 条，5xx 指数退避，413 自动拆批，403 立刻停手；
- **LQA 可定位**：每条 finding 带段号、规则、原文、译文，不是一句「质检不通过」。

## 契约

主站接口与字段见 [anlangen/docs/PLUGIN-CONTRACT.md](https://github.com/Laanlangen/anlangen/blob/main/docs/PLUGIN-CONTRACT.md)。本仓库的 `plugin.json` 即插件清单。

## 测试

```bash
python -m unittest discover -s tests -v
```

## 路线图

- [ ] 扫描件 OCR 与版式还原（表格、页眉页脚剥离）
- [ ] 翻译缓存与增量翻译（只重译改动段）
- [ ] 术语库从客户历史译文抽取
- [ ] LQA Web 面板（与主站 `/owner` 联动）
- [ ] LibreOffice 预处理老格式 Office
