# Coding Agent 安装与配置指南（Codex / Claude Code / WorkBuddy 等）

本指南面向两类读者：

1. **终端用户**：把下面的一句话复制给你的本地 Coding Agent（Codex、Claude Code、WorkBuddy、Cursor、Antigravity 等），让它自动完成拉取代码、建虚拟环境、注册 MCP 服务和自检。
2. **Coding Agent 本身**：当你收到用户的安装请求时，请严格按本文的「Agent 执行清单」逐步完成安装、配置与验收。

---

## 一、给用户：复制一句话，让 Agent 自动配置

> 下面任选一句，直接发给你的 Codex / Claude Code / WorkBuddy 即可（无需提前手动 clone 仓库）。

### 方案 1：同时启动本地 Web 工作台 + 接入 MCP（推荐，个人 / 小团队完整体验）

> 会安装 Lite 模式后端、构建并启动本地网页工作台（默认 `http://127.0.0.1:8000/`），同时注册 `question-dedup` MCP 工具。

```text
请按 https://github.com/shenzhongchao/question-dedup-lite.git 里的 docs/coding-agent-setup.md，帮我在本地部署 question-dedup-lite 的 Lite 模式 Web 工作台（默认端口 8000），同时配置好 question-dedup MCP Server；完成后跑通健康检查与 MCP 自检，并用通俗易懂的方式告诉我怎么打开登录、怎么在对话里查重，以及下次如何重新启动。
```

### 方案 2：只接入本地查重 MCP 工具（最轻量，零 Docker、无需 Node.js）

> 仅安装 Lite 模式 Python 后端引擎与 `qdedup` 命令行，并注册为本地 MCP 工具；不启动网页界面，适合纯对话查重或扫描 Obsidian 题库。

```text
请帮我安装并配置 question-dedup-lite（https://github.com/shenzhongchao/question-dedup-lite.git）的 Lite 模式本地 MCP 服务：按仓库里的 docs/coding-agent-setup.md 执行，创建独立 Python 虚拟环境安装依赖，把它注册为你当前客户端可用的 MCP Server（名称 question-dedup），跑通自检后告诉我结果，并说明接下来怎么在对话里直接使用。
```

### 方案 3：已在项目目录内（已 clone 仓库）

```text
请阅读当前项目的 docs/coding-agent-setup.md，帮我完成 Lite 模式环境安装、注册 question-dedup MCP Server 到你当前的客户端（如我需要也请一并启动本地 Web 工作台），执行验收检查并告诉我接下来怎么使用。
```

---

## 二、给 Coding Agent：标准执行清单（Runbook）

当你收到上述指令时，按以下 7 步依次执行；每一步失败都应立即排查，不要跳过验收与交付说明。

### Step 1：检查基础环境

- **Python**：要求 `>= 3.11`（`python --version` 或 `python3 --version`）。若系统低于 3.11，优先用 `uv` / `conda` / `pyenv` 创建 3.11+ 环境，或明确提示用户安装 Python 3.11+。
- **Git**：若尚未进入仓库目录，需要 `git` 克隆仓库。
- **可选依赖**：
  - 仅使用 MCP 或命令行 `qdedup scan`：**不需要** Node.js，也**不需要** Docker。
  - 需要启动本地源码版 Web 工作台界面：需要 Node.js 22（构建 `frontend/dist`）。
  - 用单容器启动 Web 工作台：需要 Docker & Docker Compose。

### Step 2：获取源码并安装到独立虚拟环境

如果当前不在项目目录中，先克隆到合适位置（例如 `~/question-dedup-lite` 或用户指定目录），再创建 `.venv` 并以可编辑模式安装后端包（会自动注册 `qdedup` CLI 入口）：

**Windows (PowerShell)**：

```powershell
git clone https://github.com/shenzhongchao/question-dedup-lite.git
cd question-dedup-lite
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -U pip
.\.venv\Scripts\python.exe -m pip install -e ./backend
```

**macOS / Linux (bash / zsh)**：

```bash
git clone https://github.com/shenzhongchao/question-dedup-lite.git
cd question-dedup-lite
python3 -m venv .venv
.venv/bin/python -m pip install -U pip
.venv/bin/python -m pip install -e ./backend
```

安装完成后，记录下这两个**绝对路径**（后续配置 MCP 时务必使用绝对路径，避免 PATH 找不到）：

| 平台 | `QDEDUP_BIN`（可执行文件） | `DATA_DIR`（默认数据目录示例） |
| :--- | :--- | :--- |
| Windows | `<REPO_ABS_PATH>/.venv/Scripts/qdedup.exe` | `<REPO_ABS_PATH>/data` |
| macOS / Linux | `<REPO_ABS_PATH>/.venv/bin/qdedup` | `<REPO_ABS_PATH>/data` |

> 提示：如果用户主要用它给 Obsidian 题库查重，可以把 `DATA_DIR` 设为 `<用户的题库目录>/.qdedup`，这样 MCP 与 `qdedup scan` 共用同一份 SQLite 数据库。

### Step 3：快速验证 CLI 可用

```bash
# Windows: .\.venv\Scripts\qdedup.exe --help
# macOS/Linux: .venv/bin/qdedup --help
qdedup --help
```

预期输出包含 `serve`、`scan`、`mcp` 三个子命令。

### Step 4：按客户端类型注册 MCP Server

Server 名称统一使用 `question-dedup`，传输方式为 **stdio**，启动命令为：

```text
<QDEDUP_BIN> mcp --data-dir <DATA_DIR>
```

> 说明：通过 `pip install -e ./backend` 安装后，直接使用 `.venv` 里的 `qdedup`（或 `qdedup.exe`）即可，**无需**再手动设置 `PYTHONPATH`。

#### 1. Claude Code

**方式 A（推荐，CLI 一键注册）**：

```bash
# 注册到当前用户全局配置（所有项目可用）
claude mcp add --scope user question-dedup -- "<QDEDUP_BIN>" mcp --data-dir "<DATA_DIR>"

# 如仅限当前项目使用，将 --scope user 改为 --scope project（会写入项目根目录 .mcp.json）
```

**方式 B（手动写入 `.mcp.json` 或 `~/.claude.json`）**：

```json
{
  "mcpServers": {
    "question-dedup": {
      "command": "<QDEDUP_BIN>",
      "args": ["mcp", "--data-dir", "<DATA_DIR>"]
    }
  }
}
```

#### 2. Codex（OpenAI Codex CLI）

**方式 A（推荐，CLI 一键注册）**：

```bash
codex mcp add question-dedup -- "<QDEDUP_BIN>" mcp --data-dir "<DATA_DIR>"
```

**方式 B（手动写入 `~/.codex/config.toml`）**：

```toml
[mcp_servers.question-dedup]
command = "<QDEDUP_BIN>"
args = ["mcp", "--data-dir", "<DATA_DIR>"]
```

> Windows 下写入 TOML 时，建议路径全部使用正斜杠 `/`（例如 `"E:/question-dedup-lite/.venv/Scripts/qdedup.exe"`），避免反斜杠转义报错。

#### 3. WorkBuddy

WorkBuddy 使用标准 JSON 格式的 MCP 配置（可通过 WorkBuddy 的 MCP 设置界面导入，或直接编辑其 MCP 配置文件）：

```json
{
  "mcpServers": {
    "question-dedup": {
      "command": "<QDEDUP_BIN>",
      "args": ["mcp", "--data-dir", "<DATA_DIR>"]
    }
  }
}
```

#### 4. Cursor / Claude Desktop / Antigravity / Cherry Studio

同样使用标准 `mcpServers` JSON 配置：

```json
{
  "mcpServers": {
    "question-dedup": {
      "command": "<QDEDUP_BIN>",
      "args": ["mcp", "--data-dir", "<DATA_DIR>"]
    }
  }
}
```

### Step 5：（可选）启动 Web 工作台

仅当用户明确需要 Web 界面或 HTTP API 时执行。

- **Lite 模式（源码直接运行，零 Docker）**：
  1. 若需要 Web UI 界面（否则仅开放 `/docs` 和 `/api/v1/*`），先构建前端：
     ```bash
     cd frontend && npm ci && npm run build && cd ..
     ```
  2. 在项目根目录的 .env 中设置 ADMIN_PASSWORD，再从根目录启动服务。不要覆盖已有密钥。
     ```bash
     <QDEDUP_BIN> serve --host 127.0.0.1 --port 8000 --data-dir "<DATA_DIR>"
     ```
- **Lite 模式（Docker 单容器，无需本机装 Node/Python）**：先在仓库根目录的 .env 中设置 ADMIN_PASSWORD，保留已有配置。
  ```bash
  docker compose up -d --build
  ```

### Step 6：验收检查

配置完成后，Agent 必须执行以下验证并向用户汇报结果：

1. **验证 Python 工具可正常初始化**（不污染 stdout，且能读取默认学科）：
   ```bash
   # 用虚拟环境的 Python 做一次快速工具自检（验证 SQLite 建表与内置学科初始化）
   # Windows: .\.venv\Scripts\python.exe -c "..."
   # macOS/Linux: .venv/bin/python -c "..."
   ```
   ```python
   import asyncio, os
   os.environ["STORAGE_MODE"] = "lite"
   os.environ["DATA_DIR"] = "<DATA_DIR>"
   from app.mcp_server import list_namespaces
   print(asyncio.run(list_namespaces()))
   ```
   预期返回包含 `math`、`chinese`、`english` 三个默认学科且 `storage_mode` 为 `lite`。
2. **检查客户端配置已生效**：
   - Claude Code：运行 `claude mcp list` 确认存在 `question-dedup`。
   - Codex：运行 `codex mcp list` 确认存在 `question-dedup`。
   - WorkBuddy / 其他 GUI 客户端：提示用户**重启客户端或刷新 MCP 连接**，然后发一句“列出题库学科”触发 `list_namespaces` 确认联通。
3. **如果启动了 Web 工作台**：访问 `GET http://127.0.0.1:8000/api/v1/health`，确认返回 `200 OK`。

### Step 7：向用户交付「上手使用说明」（必做）

验收通过后，**不要只回复“已安装完成”**。请用自然、面向非技术用户也能看懂的中文，一次性告知以下内容：

1. **装好了什么 & 数据存在哪**：
   - 明确告知本次安装了哪些部分（例如“已装好 Lite 模式本地查重引擎 + MCP 对话工具”，如启动了网页版也一并说明）。
   - 告知代码目录与本地题库数据库文件路径（`<DATA_DIR>/question_dedup.db`，停掉所有写入进程后备份整个数据目录）。
2. **怎么在 AI 对话里直接用（MCP 工具）**：
   - 明确提醒：如果当前会话看不到新注册的 `question-dedup` 工具，**新开一个对话或重启客户端**即可生效。
   - 给出 3~4 句用户可直接发给 AI 的实用示例：
     - 查现有学科与题量：“看看本地题库里有哪些学科，各有多少道题”
     - 单题查重与找变式：“帮我查一下 math 题库里有没有这道题或它的变式题：<贴入题目>”
     - 题目入库：“把这道题入库到 math 题库，重复就自动归组”
     - 扫描 Obsidian / 本地 Markdown 题库：“扫描我的目录 `D:\Obsidian\数学题库` 生成查重报告”
3. **怎么打开和使用 Web 工作台（仅当本次启动了 Web 工作台时提供）**：
   - 访问地址（例如 `http://127.0.0.1:8000/`）与管理员密码的本机配置位置，不在聊天中回显密码。
   - 简述最常用的 3 个页面：**实时查重**（粘贴单题秒出结果与变式题）、**批量查重与导入**（上传 CSV/Excel 整卷或整批查重）、**题库浏览与审核**（查看与管理已入库题目）。
   - 给出**下次重启 Web 工作台的单行命令**（填入本机真实绝对路径），方便电脑重启或关闭终端后再次打开。

---

## 三、接入后可用的 4 个 MCP 工具

| 工具名 | 常用对话示例 | 作用 |
| :--- | :--- | :--- |
| `list_namespaces` | “看看本地题库有哪些学科，各有多少道题” | 列出学科题库组及有效题量 |
| `check_question` | “帮我查一下这道数学题库里有没有重复的：……” | 实时查重，返回重复判定、相似度分数与相似变式题 |
| `ingest_question` | “把这道题入库到 math 题库，重复就归组” | 幂等入库并实时更新本地召回索引 |
| `scan_vault` | “扫描 `D:\Obsidian\数学题库` 生成查重报告” | 扫描本地 Markdown / Obsidian 目录，生成双链查重报告，可选回写 YAML frontmatter |

---

## 四、常见问题排查

- **配置完 MCP 后当前对话看不到工具**：大多数客户端（包括 Claude Code、Codex、WorkBuddy、Cursor）只在启动会话或重载 MCP 时加载新注册的 Server。请新开一个会话或重启客户端后再测试。
- **Windows 下报错找不到路径或 TOML 解析失败**：把配置文件中的反斜杠 `\` 全部换成正斜杠 `/`（如 `E:/question-dedup-lite/.venv/Scripts/qdedup.exe`），并且务必使用绝对路径。
- **提示 Python 版本过低**：项目依赖 `requires-python >= 3.11`，不要强行在 Python 3.10 及以下环境安装。
- **打开 `http://127.0.0.1:8000/` 页面空白或 404，但 `/docs` 正常**：说明尚未构建前端静态文件，进入 `frontend/` 运行 `npm ci && npm run build` 后重启 `qdedup serve` 即可。
- **想了解 Obsidian 扫描细节或高级用法**：参见 [AI Agent（MCP）与 Obsidian 题库查重接入指南](mcp-and-obsidian.md)。
