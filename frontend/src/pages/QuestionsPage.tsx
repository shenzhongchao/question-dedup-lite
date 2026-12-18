import { useEffect, useState } from "react";
import { api, type QuestionRecord } from "../api/client";
import { MathHtml } from "../components/MathHtml";

export function QuestionsPage({
  namespace,
  onJumpToGroup,
}: {
  namespace: string;
  onJumpToGroup: (groupId: number) => void;
}) {
  const [retention, setRetention] = useState("all");
  const [sourceFilter, setSourceFilter] = useState("");
  const [qFilter, setQFilter] = useState("");
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [items, setItems] = useState<QuestionRecord[]>([]);

  async function load(targetPage = page) {
    const params: Record<string, string> = {
      namespace,
      retention_status: retention,
      page: String(targetPage),
      page_size: "20",
    };
    if (sourceFilter.trim()) params.source = sourceFilter.trim();
    if (qFilter.trim()) params.q = qFilter.trim();
    const res = await api.browseQuestions(params);
    setTotal(res.total);
    setItems(res.items);
  }

  useEffect(() => {
    setPage(1);
    load(1);
  }, [namespace, retention]);

  return (
    <section className="card">
      <div className="card-header">
        <div>
          <h2 className="card-title">题库浏览与导出（共 {total.toLocaleString()} 题）</h2>
          <div className="muted">按保留状态、题源或关键词检索，一键流式导出清洗后题库</div>
        </div>
        <div className="row">
          <a
            className="btn btn-sm btn-primary"
            href={`/api/v1/questions/export?namespace=${encodeURIComponent(namespace)}&scope=kept&format=csv`}
          >
            导出仅保留题 (CSV)
          </a>
          <a
            className="btn btn-sm"
            href={`/api/v1/questions/export?namespace=${encodeURIComponent(namespace)}&scope=all&format=csv`}
          >
            导出全量 (CSV)
          </a>
          <a
            className="btn btn-sm"
            href={`/api/v1/questions/export?namespace=${encodeURIComponent(namespace)}&scope=kept&format=jsonl`}
          >
            导出保留题 (JSONL)
          </a>
        </div>
      </div>

      <div className="row" style={{ marginBottom: 14 }}>
        <select
          className="select"
          style={{ width: 140 }}
          value={retention}
          onChange={(e) => setRetention(e.target.value)}
        >
          <option value="all">全部状态</option>
          <option value="kept">仅保留 (kept)</option>
          <option value="pending">待审 (pending)</option>
          <option value="discarded">已舍弃 (discarded)</option>
        </select>
        <input
          className="input"
          style={{ width: 220 }}
          placeholder="按来源/教材筛选..."
          value={sourceFilter}
          onChange={(e) => setSourceFilter(e.target.value)}
        />
        <input
          className="input"
          style={{ width: 260 }}
          placeholder="搜索题干关键词..."
          value={qFilter}
          onChange={(e) => setQFilter(e.target.value)}
        />
        <button
          className="btn btn-primary"
          onClick={() => {
            setPage(1);
            load(1);
          }}
        >
          检索
        </button>
      </div>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>ID / 题组</th>
              <th>状态</th>
              <th>来源 / 题型</th>
              <th>题干（KaTeX 渲染）</th>
            </tr>
          </thead>
          <tbody>
            {items.map((q) => (
              <tr key={q.id}>
                <td className="tabular" style={{ whiteSpace: "nowrap" }}>
                  <div>#{q.id}</div>
                  <button
                    className="btn btn-sm"
                    style={{ marginTop: 4 }}
                    onClick={() => onJumpToGroup(q.group_id)}
                  >
                    题组 #{q.group_id}
                  </button>
                </td>
                <td>
                  <span
                    className={`badge ${
                      q.retention_status === "kept"
                        ? "badge-green"
                        : q.retention_status === "discarded"
                          ? "badge-red"
                          : "badge-amber"
                    }`}
                  >
                    {q.retention_status}
                  </span>
                  {q.is_representative && (
                    <div className="muted" style={{ marginTop: 4 }}>
                      代表样本
                    </div>
                  )}
                </td>
                <td style={{ maxWidth: 200 }}>
                  <div>{q.source || "—"}</div>
                  {q.question_type && <div className="muted">题型: {q.question_type}</div>}
                </td>
                <td>
                  <MathHtml content={q.raw_text} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="row" style={{ marginTop: 14, justifyContent: "space-between" }}>
        <span className="muted tabular">第 {page} 页</span>
        <div className="row">
          <button
            className="btn btn-sm"
            disabled={page <= 1}
            onClick={() => {
              const p = page - 1;
              setPage(p);
              load(p);
            }}
          >
            上一页
          </button>
          <button
            className="btn btn-sm"
            disabled={page * 20 >= total}
            onClick={() => {
              const p = page + 1;
              setPage(p);
              load(p);
            }}
          >
            下一页
          </button>
        </div>
      </div>
    </section>
  );
}
