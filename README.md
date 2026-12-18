# Question Dedup Lite · 本地题库查重

从一道数学题到一份 Excel，找出重复题，把容易误删的变式留给人判断。支持中文、英文、HTML 和 LaTeX。使用 SQLite 和本地内存索引，无需 GPU、独立数据库或模型服务。

[快速安装](#快速安装) · [原理演示](demo/dedup-mechanism-demo.html) · [AI 助手与 Obsidian](docs/mcp-and-obsidian.md) · [Pro 源码授权](#pro-源码授权)

## 试一次就知道区别

在「实时查重 / 变式」中选第一个示例，查重后将它入库。再试试下面两种改动。

| 题目变化 | 工作台帮你检查什么 |
| --- | --- |
| 同一道题从纯文本变成 HTML 或 LaTeX | 忽略排版差异，显示命中题目和逐字差异 |
| “求最小值”改成“求最大值”，或改动题干中的关键数字 | 标出可能改变题意的部分，供人工复核 |

下载[交互演示](demo/dedup-mechanism-demo.html)后直接用浏览器打开，可查看规范化、打分、归组和代表样本的示例。演示使用预设数据，实际结果以本地引擎为准。

## 快速安装

### 方式一 · Docker 单容器

```bash
git clone https://github.com/shenzhongchao/question-dedup-lite.git
cd question-dedup-lite
```

在仓库根目录创建 `.env`，写入 `ADMIN_PASSWORD=你选择的强密码`。如端口已占用，可另加一行 `APP_PORT=8010`。然后运行以下命令。

```bash
docker compose up -d --build
```

访问[本地工作台](http://127.0.0.1:8000/)，使用刚设置的密码登录。容器默认仅向本机开放。重新启动用 `docker compose up -d`，停止用 `docker compose down`。数据保存在 `./data`。

### 方式二 · 让本地 AI 助手安装

将下方文字发给能操作本机文件的 AI 助手。

> 请按 https://github.com/shenzhongchao/question-dedup-lite/blob/main/docs/coding-agent-setup.md 在独立虚拟环境安装 Question Dedup Lite，启动本地工作台，配置 question-dedup MCP。验证健康检查和工具连接后，告诉我如何打开、使用和重启。不要上传我的题库或回显密码。

### 方式三 · 从源码运行

使用 Python 3.11 或更高版本。Web 工作台还需要 Node.js 22。克隆仓库后，从仓库根目录运行，先把 `ADMIN_PASSWORD` 写入本机 `.env`。

```bash
python -m venv .venv
# 激活虚拟环境。Windows PowerShell 使用 .\.venv\Scripts\Activate.ps1
# macOS / Linux 使用 source .venv/bin/activate
python -m pip install -e ./backend
npm ci --prefix frontend
npm run build --prefix frontend
qdedup serve
```

只使用命令行或 MCP 时，可以跳过 npm 和 `qdedup serve`。用 `qdedup scan "我的题库目录"` 生成 Markdown 报告，或用 `qdedup mcp --data-dir ./data` 启动本地工具服务。[配置指南](docs/mcp-and-obsidian.md) 介绍数据目录、重复扫描和可选的笔记回写。

## 批量查重与导出

准备 CSV、Excel 或 JSONL，每行一道题。示例可保存为 UTF-8 格式的 CSV。

```csv
题干,来源
已知函数 f(x)=x²-4x+3 在闭区间 [0，3] 上，求最小值。,练习一
<p>已知函数 f(x)=x²-4x+3 在闭区间 [0，3] 上，求最小值。</p>,练习二
已知函数 f(x)=x²-4x+3 在闭区间 [0，3] 上，求最大值。,练习三
```

选择「批量查重与导入」，确认题干列和来源列。首次建议选「仅查重」，检查文件内部重复以及与已有题库的重复，导出 Excel 或 CSV 明细。选择入库后，可在「题组审核工作台」保留不同解法，或在「疑似复核队列」逐一确认。

- `GET /api/v1/health` 返回 `storage_mode=lite`。在「查重设置与 API」中创建密钥，使用 `X-API-Key` 调用接口。密钥拥有管理员级访问权限，请勿放进公开网页。
- `POST /api/v1/dedup/check` 查询单题，`POST /api/v1/questions/ingest` 入库。详见本机 [API 文档](http://127.0.0.1:8000/docs)。
- 同一数据目录只用一个写入进程。切换工具写入后请重启原进程或重建本地索引。定期停服并备份整个数据目录，备份包含原题、上传文件和会话密钥，请妥善保管。
- 既有 SQLite 用户可以停服后复制原数据目录，先在副本上验证。单机版保留旧版数据库列名。API 中分词和召回信息改用 `tokens`、`recall_score`、`recall_top_k`，本地索引状态改为 `/api/v1/ops/index-status`。
- 该引擎基于文本比对，无法判断图形、扫描图片或数学语义是否等价。容量随题长、题量和可用内存而变化。

## Pro 源码授权

Lite 按 [Apache-2.0](LICENSE) 开源，可用于商业项目。需要大规模检索、题源分析、参数评测、业务系统增量同步或私有化交付时，可了解 **Question Dedup Pro 的非独占源码授权**。

[咨询 Pro 版](https://github.com/shenzhongchao/question-dedup-lite/issues/new?template=pro.yml)时只需说明大致题量、部署方式和对接场景。GitHub 讨论公开可见，请勿上传真实题目、账号、密钥或联系方式。具体授权和服务范围以双方协议为准。

## 开发与测试

```bash
python -m pip install -e "./backend[dev]"
python -m pytest tests/unit -q
ruff check backend tests
npm ci --prefix frontend
npm run build --prefix frontend
```

[领域术语](GLOSSARY.md) · [规范化与变式识别](docs/adr/0002-two-tier-normalization-and-cpu-variant-guardrails.md) · [安装细节](docs/coding-agent-setup.md)
