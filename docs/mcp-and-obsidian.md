# AI Agent（MCP）与 Obsidian 题库查重接入指南

本指南介绍如何基于 **Lite 单机模式**（SQLite + 内置本地召回索引，无需独立数据库服务）通过 MCP Server 或命令行将查重服务接入 AI Agent 与本地 Obsidian / Markdown 题库。

---

## 一、接入 AI Agent 客户端（MCP Server）

项目内置了标准 stdio 协议的 MCP Server，支持 Claude Desktop、Cursor、Cherry Studio、Antigravity 等兼容 MCP 的客户端。

### 1. 安装依赖（一次性）

```bash
pip install -e ./backend
```

### 2. 在客户端中配置 MCP Server

将以下配置添加到客户端的 MCP 配置文件中（路径替换为本机实际路径）：

```json
{
  "mcpServers": {
    "question-dedup": {
      "command": "D:/apps/question-dedup-lite/.venv/Scripts/python.exe",
      "args": [
        "-m",
        "app.cli",
        "mcp",
        "--data-dir",
        "E:/my-question-bank/.qdedup"
      ],
      "env": {
        "PYTHONPATH": "D:/apps/question-dedup-lite/backend"
      }
    }
  }
}
```

> 如果已全局安装 `qdedup` 命令，可直接把 `command` 设为 `"qdedup"`，`args` 设为 `["mcp", "--data-dir", "/path/to/data"]`。

### 3. 提供的 4 个 MCP 工具

| 工具名 | 作用 |
| :--- | :--- |
| `check_question` | 实时查重，返回判定结果（`confirmed_duplicate` / `suspected_duplicate` / `unique`）、相似度分数、命中原题与护栏拦截的相似变式 |
| `ingest_question` | 将题目入库并同步本地召回索引（支持 `external_id` 幂等，可选择 attach 或 reject） |
| `list_namespaces` | 列出所有学科题库组（Namespace）及题量 |
| `scan_vault` | 扫描本地 Obsidian / Markdown 题库目录，生成查重报告并可选回写 YAML frontmatter |

---

## 二、Obsidian / Markdown 题库命令行扫描

如果本地使用 Obsidian 管理 Markdown 题库（每个 `.md` 文件一道题，支持 YAML frontmatter 和 `$...$` / `$$...$$` LaTeX 公式），可以用一条命令扫描整个目录：

```powershell
# 仅扫描并生成《题库查重报告.md》（不修改任何原笔记）
python -m app.cli scan "D:\Obsidian\数学题库" --namespace math

# 同时将 dedup_group / duplicate_of / variants 回写到笔记 YAML frontmatter
python -m app.cli scan "D:\Obsidian\数学题库" --namespace math --write-frontmatter
```

### 扫描行为说明

- **默认只读原笔记**：不加 `--write-frontmatter` 时，只在目录根部生成一份带 `[[笔记名]]` 双链的查重报告，不修改任何原文件。
- **幂等重复扫描**：以笔记相对路径作为 `external_id`，重复运行不会重复建题，仅增量索引新增文件。
- **自动剥离答案区**：解析时自动忽略 `## 参考答案` / `## 解析` 等章节和 `![[图片.png]]` 附件引用，仅以题干（保留 LaTeX 公式）做查重比对。
- **索引数据隔离**：使用命令行 scan 时，未指定 `--data-dir` 时，SQLite 数据默认保存在 `<Vault>/.qdedup/question_dedup.db`。

- **MCP 与命令行共用数据**时，将两者的数据目录设为同一个绝对路径。多个进程各有独立的内存索引，请避免同时写入。切换写入工具后，重启 MCP 或在工作台的「查重设置与 API」中重建索引。
- **隐私**：命令行查重在本机进行。使用第三方 AI 客户端时，工具参数和返回的题目可能进入该客户端的模型上下文。请仅处理有权访问和共享的内容。
