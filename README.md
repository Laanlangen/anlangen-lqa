# anlangen-lqa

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
| 直投解析 | txt/md/html/csv/json/srt/vtt/docx/pptx/xlsx 内置零依赖；PDF 走可选包；扫描件 OCR 未做 |
| 语言识别 | CJK / 拉丁停用词启发式（zh/ja/ko/en/pt/es/fr/de/it），够用即可 |
| 翻译 | 本地 `ollama` 优先；`openai` 兼容接口 BYOK；不配置就不翻译，**不会拿原文冒充译文** |
| LQA | 占位符、数字/单位、术语一致性、禁用译法、歧义词提醒、漏译/照抄、长度比、半角标点、段落错位 |
| 质检结果去向 | 不塞正文；写进 `tags`（`LQA:n`、`已本地化`）与 `--report` JSON |

## 设计约定

- **已本地化标记**：原文条打 `已本地化`，译文单独成条打 `译文`，标题加 `[译文 zh]`——再次拉取不会重复翻；
- **指纹**：主站按正文 sha256 去重，同一份文件改名/换路径不会重复入库，`id` 不变；
- **幂等重试**：批次 200 条，5xx 指数退避，413 自动拆批，403 立刻停手；
- **LQA 可定位**：每条 finding 带段号、规则、原文、译文，不是一句「质检不通过」。

## 测试

```bash
python -m unittest discover -s tests -v
```

## 路线图

- [ ] 扫描件 OCR 与版式还原（表格、页眉页脚剥离）
- [ ] 翻译缓存与翻译记忆（只重译改动段）
- [ ] 术语库从客户历史译文自动抽取
- [ ] 大湾区产业带词库预制（佛山家具 / 中山灯饰 / 东莞电子 / 广州美妆）
- [ ] LQA Web 面板（与主站 `/owner` 联动）
- [ ] LibreOffice 预处理老格式 Office
