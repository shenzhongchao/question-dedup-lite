import { useEffect, useState } from "react";
import { api } from "../api/client";
import { DiffView } from "../components/DiffView";
import { MathHtml } from "../components/MathHtml";

export function ReviewsPage({ namespace }: { namespace: string }) {
  const [statusFilter, setStatusFilter] = useState("open");
  const [items, setItems] = useState<Awaited<ReturnType<typeof api.listReviews>>["items"]>([]);
  const [total, setTotal] = useState(0);
  const [msg, setMsg] = useState<string | null>(null);

  async function load() {
    const res = await api.listReviews(namespace, statusFilter, 1);
    setItems(res.items);
    setTotal(res.total);
  }

  useEffect(() => {
    load();
  }, [namespace, statusFilter]);

  async function handleResolve(taskId: number, action: "merge" | "dismiss") {
    await api.resolveReview(taskId, action);
    setMsg(
      `复核任务 #${taskId} 已处理（${action === "merge" ? "已并入目标题组" : "已确认为独立新题"}）`
    );
    await load();
  }

  return (
    <div>
      <section className="card">
        <div className="card-header">
          <div className="row">
            <h2 className="card-title">疑似复核队列（{total}）</h2>
            <button
              className={`btn btn-sm ${statusFilter === "open" ? "btn-primary" : ""}`}
              onClick={() => setStatusFilter("open")}
            >
              待处理
            </button>
            <button
              className={`btn btn-sm ${statusFilter === "merged" ? "btn-primary" : ""}`}
              onClick={() => setStatusFilter("merged")}
            >
              已并入
            </button>
            <button
              className={`btn btn-sm ${statusFilter === "dismissed" ? "btn-primary" : ""}`}
              onClick={() => setStatusFilter("dismissed")}
            >
              已独立
            </button>
          </div>
        </div>

        {msg && (
          <div className="badge badge-green" style={{ marginBottom: 12, padding: "6px 10px" }}>
            {msg}
          </div>
        )}

        {items.length === 0 ? (
          <div className="muted">当前状态下暂无疑似复核任务。</div>
        ) : (
          items.map((task) => (
            <div
              key={task.id}
              style={{
                border: "1px solid var(--border)",
                borderRadius: 8,
                padding: 16,
                marginBottom: 14,
              }}
            >
              <div className="row" style={{ marginBottom: 10 }}>
                <strong className="tabular">任务 #{task.id}</strong>
                <span className="badge badge-amber">
                  {task.task_type === "cross_group_conflict" ? "跨组冲突" : "疑似重复 / 变式"}
                </span>
                <span className="badge badge-blue tabular">
                  相似度 {(task.score * 100).toFixed(1)}%
                </span>
                {task.guardrail_reasons.map((g, idx) => (
                  <span key={idx} className="badge badge-red">
                    {g.detail}
                  </span>
                ))}
                {task.status === "open" && (
                  <div className="row" style={{ marginLeft: "auto" }}>
                    <button
                      className="btn btn-sm btn-primary"
                      onClick={() => handleResolve(task.id, "merge")}
                    >
                      并入目标题组 #{task.target_group_id}
                    </button>
                    <button
                      className="btn btn-sm btn-success"
                      onClick={() => handleResolve(task.id, "dismiss")}
                    >
                      确认为独立新题
                    </button>
                  </div>
                )}
              </div>

              <div className="grid-2">
                <div style={{ background: "#f8fafc", padding: 12, borderRadius: 6 }}>
                  <div className="field-label">
                    新题（题组 #{task.source_group_id} · {task.source_question?.source || "无来源"}）
                  </div>
                  <MathHtml content={task.source_question?.raw_text} />
                </div>
                <div style={{ background: "#f8fafc", padding: 12, borderRadius: 6 }}>
                  <div className="field-label">
                    库内候选目标（题组 #{task.target_group_id} ·{" "}
                    {task.target_question?.source || "无来源"}）
                  </div>
                  <MathHtml content={task.target_question?.raw_text} />
                </div>
              </div>

              <div style={{ marginTop: 10 }}>
                <div className="field-label">逐字符差异对比</div>
                <DiffView segments={task.diff} />
              </div>
            </div>
          ))
        )}
      </section>
    </div>
  );
}
