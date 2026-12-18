import { useEffect, useState } from "react";
import { Check, Edit3, GitMerge, Scissors, Star, Trash2 } from "lucide-react";
import { api, type QuestionRecord } from "../api/client";
import { DiffView } from "../components/DiffView";
import { MathHtml } from "../components/MathHtml";
import { useToast } from "../components/Toast";

interface GroupsPageProps {
  namespace: string;
  initialGroupId: number | null;
}

const RETENTION_LABEL: Record<string, { label: string; cls: string }> = {
  kept: { label: "已保留", cls: "badge-green" },
  pending: { label: "待审核", cls: "badge-amber" },
  discarded: { label: "已舍弃", cls: "badge-red" },
};

export function GroupsPage({ namespace, initialGroupId }: GroupsPageProps) {
  const { pushToast } = useToast();
  const [filterMode, setFilterMode] = useState<"needs_review" | "multi" | "all">("needs_review");
  const [groups, setGroups] = useState<Awaited<ReturnType<typeof api.listGroups>>["items"]>([]);
  const [total, setTotal] = useState(0);
  const [selectedId, setSelectedId] = useState<number | null>(initialGroupId);
  const [detail, setDetail] = useState<Awaited<ReturnType<typeof api.getGroupDetail>> | null>(null);
  const [splitSelection, setSplitSelection] = useState<number[]>([]);
  const [mergeTargetId, setMergeTargetId] = useState("");
  const [confirmAction, setConfirmAction] = useState<null | { type: "merge"; targetId: number } | { type: "split" }>(null);
  const [editingQ, setEditingQ] = useState<QuestionRecord | null>(null);
  const [editDraft, setEditDraft] = useState({ raw_text: "", answer: "", analysis: "", source: "" });

  async function loadList() {
    const res = await api.listGroups(namespace, filterMode, 1, 40);
    setGroups(res.items);
    setTotal(res.total);
    if (!selectedId && res.items.length > 0) {
      setSelectedId(res.items[0].id);
    }
  }

  async function loadDetail(gid: number) {
    const d = await api.getGroupDetail(gid);
    setDetail(d);
    setSplitSelection([]);
  }

  useEffect(() => {
    setSelectedId(initialGroupId);
  }, [initialGroupId]);

  useEffect(() => {
    loadList();
  }, [namespace, filterMode]);

  useEffect(() => {
    if (selectedId) {
      loadDetail(selectedId);
    } else {
      setDetail(null);
    }
  }, [selectedId]);

  async function handleRetention(qid: number, status: "kept" | "pending" | "discarded") {
    await api.updateRetention(qid, status);
    const label = RETENTION_LABEL[status]?.label ?? status;
    pushToast(`题目 #${qid} 已标记为「${label}」，代表样本池已同步更新`, { kind: "success" });
    if (selectedId) await loadDetail(selectedId);
    await loadList();
  }

  async function handleAnchor(qid: number) {
    if (!detail) return;
    await api.setGroupAnchor(detail.id, qid);
    pushToast(`已将题目 #${qid} 设为题组主展示题`, { kind: "success" });
    await loadDetail(detail.id);
    await loadList();
  }

  async function handleSaveEdit() {
    if (!editingQ) return;
    await api.microEditQuestion(editingQ.id, editDraft);
    const qid = editingQ.id;
    setEditingQ(null);
    pushToast(`题目 #${qid} 微编辑已保存，双层规范化与搜索索引已刷新`, { kind: "success" });
    if (selectedId) await loadDetail(selectedId);
  }

  async function executeSplit() {
    if (!detail || splitSelection.length === 0) return;
    const res = await api.splitGroup(detail.id, splitSelection);
    setConfirmAction(null);
    pushToast(
      `已拆出新题组 #${String(res.new_group_id)}`,
      { kind: "success" }
    );
    await loadDetail(detail.id);
    await loadList();
  }

  async function executeMerge(tgt: number) {
    if (!detail) return;
    await api.mergeGroups(detail.id, tgt);
    setConfirmAction(null);
    pushToast(
      `题组 #${detail.id} 已安全合并至 #${tgt}`,
      { kind: "success" }
    );
    setMergeTargetId("");
    setSelectedId(tgt);
    await loadList();
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">题组审核与多解法策展</h1>
          <p className="page-subtitle">
            同一道题可保留多个不同解法，舍弃题自动移出代表样本池；拆合组操作受二次确认保护。
          </p>
        </div>
      </div>

      <div className="split-pane">
        <aside className="card">
          <div className="card-header">
            <h2 className="card-title">题组列表（{total}）</h2>
          </div>
          <div className="row" style={{ marginBottom: 12 }}>
            <button
              className={`btn btn-sm ${filterMode === "needs_review" ? "btn-primary" : ""}`}
              onClick={() => setFilterMode("needs_review")}
            >
              待审 / 多成员
            </button>
            <button
              className={`btn btn-sm ${filterMode === "multi" ? "btn-primary" : ""}`}
              onClick={() => setFilterMode("multi")}
            >
              仅多成员
            </button>
            <button
              className={`btn btn-sm ${filterMode === "all" ? "btn-primary" : ""}`}
              onClick={() => setFilterMode("all")}
            >
              全部
            </button>
          </div>

          {groups.length === 0 ? (
            <div className="empty-state">
              <div className="empty-state-title">当前筛选下暂无题组</div>
              <div>可切换为「全部」查看已入库题组。</div>
            </div>
          ) : (
            groups.map((g) => (
              <button
                key={g.id}
                className={`list-item-btn ${selectedId === g.id ? "selected" : ""}`}
                onClick={() => setSelectedId(g.id)}
              >
                <div className="row" style={{ marginBottom: 5 }}>
                  <strong className="tabular">#{g.id}</strong>
                  <span className="badge badge-blue tabular">{g.member_count} 题</span>
                  <span className="badge badge-green tabular">留 {g.kept_count}</span>
                  {g.pending_count > 0 && (
                    <span className="badge badge-amber tabular">待审 {g.pending_count}</span>
                  )}
                </div>
                <div className="muted" style={{ fontSize: 12, lineHeight: 1.45 }}>
                  {(g.anchor_scoring_text || g.anchor_raw_text).slice(0, 72)}
                </div>
              </button>
            ))
          )}
        </aside>

        <section className="card">
          {!detail ? (
            <div className="empty-state">
              <div className="empty-state-title">请从左侧选择一个题组</div>
              <div>查看组内全部成员差异、保留状态与代表样本标记。</div>
            </div>
          ) : (
            <>
              <div className="card-header">
                <div>
                  <h2 className="card-title">
                    题组 #{detail.id}
                    <span className="muted" style={{ fontWeight: 500, marginLeft: 8 }}>
                      共 {detail.member_count} 题 · 已保留 {detail.kept_count} · 待审 {detail.pending_count}
                    </span>
                  </h2>
                </div>
                <div className="row">
                  {splitSelection.length > 0 && (
                    <button
                      className="btn btn-sm btn-primary"
                      onClick={() => setConfirmAction({ type: "split" })}
                    >
                      <Scissors size={13} /> 拆出选中 ({splitSelection.length})
                    </button>
                  )}
                </div>
              </div>

              <div className="row" style={{ marginBottom: 16 }}>
                <input
                  className="input"
                  style={{ width: 190 }}
                  placeholder="输入目标题组 ID（如 12）"
                  value={mergeTargetId}
                  onChange={(e) => setMergeTargetId(e.target.value)}
                />
                <button
                  className="btn btn-sm"
                  disabled={!mergeTargetId.trim() || Number.isNaN(parseInt(mergeTargetId, 10))}
                  onClick={() => {
                    const tgt = parseInt(mergeTargetId, 10);
                    if (!Number.isNaN(tgt) && tgt !== detail.id) {
                      setConfirmAction({ type: "merge", targetId: tgt });
                    } else {
                      pushToast("请输入有效的、与当前不同的目标题组 ID", { kind: "warning" });
                    }
                  }}
                >
                  <GitMerge size={13} /> 合并到目标题组
                </button>
              </div>

              {detail.members.map((m) => {
                const isAnchor = m.id === detail.anchor_question_id;
                const isChecked = splitSelection.includes(m.id);
                const rm = RETENTION_LABEL[m.retention_status] ?? {
                  label: m.retention_status,
                  cls: "badge-gray",
                };
                return (
                  <div
                    key={m.id}
                    style={{
                      border: `1px solid ${isAnchor ? "var(--accent-border)" : "var(--border)"}`,
                      borderRadius: 10,
                      padding: 16,
                      marginBottom: 12,
                      background: isAnchor ? "#f8fbff" : "#ffffff",
                    }}
                  >
                    <div className="row" style={{ marginBottom: 10 }}>
                      <input
                        type="checkbox"
                        checked={isChecked}
                        onChange={(e) =>
                          setSplitSelection((prev) =>
                            e.target.checked ? [...prev, m.id] : prev.filter((x) => x !== m.id)
                          )
                        }
                      />
                      <strong className="tabular">题目 #{m.id}</strong>
                      {isAnchor && <span className="badge badge-blue">主展示题</span>}
                      <span className={`badge ${rm.cls}`}>{rm.label}</span>
                      {m.is_representative && <span className="badge badge-gray">代表样本</span>}
                      {m.source && <span className="badge badge-gray">{m.source}</span>}
                      <div className="row" style={{ marginLeft: "auto" }}>
                        <button
                          className="btn btn-sm btn-success"
                          onClick={() => handleRetention(m.id, "kept")}
                        >
                          <Check size={13} /> 保留
                        </button>
                        <button
                          className="btn btn-sm"
                          onClick={() => handleRetention(m.id, "discarded")}
                        >
                          <Trash2 size={13} /> 舍弃
                        </button>
                        {!isAnchor && (
                          <button className="btn btn-sm" onClick={() => handleAnchor(m.id)}>
                            <Star size={13} /> 设为主展示
                          </button>
                        )}
                        <button
                          className="btn btn-sm"
                          onClick={() => {
                            setEditingQ(m);
                            setEditDraft({
                              raw_text: m.raw_text,
                              answer: m.answer || "",
                              analysis: m.analysis || "",
                              source: m.source || "",
                            });
                          }}
                        >
                          <Edit3 size={13} /> 微编辑
                        </button>
                      </div>
                    </div>

                    <MathHtml content={m.raw_text} />

                    {m.answer && (
                      <div style={{ marginTop: 10, paddingTop: 8, borderTop: "1px dashed var(--border)" }}>
                        <span className="field-label">答案 / 解法：</span>
                        <MathHtml content={m.answer} />
                      </div>
                    )}
                    {m.analysis && (
                      <div style={{ marginTop: 6 }}>
                        <span className="field-label">解析：</span>
                        <MathHtml content={m.analysis} />
                      </div>
                    )}

                    {m.diff_vs_anchor && m.diff_vs_anchor.length > 0 && (
                      <div style={{ marginTop: 10 }}>
                        <span className="field-label">与主展示题差异：</span>
                        <DiffView segments={m.diff_vs_anchor} />
                      </div>
                    )}
                  </div>
                );
              })}

              <div style={{ marginTop: 18 }}>
                <div className="field-label">来源轨迹时间线</div>
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>题目 ID</th>
                        <th>来源</th>
                        <th>批次</th>
                        <th>状态</th>
                        <th>入库时间</th>
                      </tr>
                    </thead>
                    <tbody>
                      {detail.provenance_timeline.map((t) => {
                        const trm = RETENTION_LABEL[t.retention_status] ?? {
                          label: t.retention_status,
                          cls: "badge-gray",
                        };
                        return (
                          <tr key={t.question_id}>
                            <td className="tabular">#{t.question_id}</td>
                            <td>{t.source || "—"}</td>
                            <td className="tabular">{t.batch_id ? `批次 #${t.batch_id}` : "实时"}</td>
                            <td>
                              <span className={`badge ${trm.cls}`}>{trm.label}</span>
                            </td>
                            <td className="muted tabular">
                              {t.created_at ? new Date(t.created_at).toLocaleString() : "—"}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </section>
      </div>

      {confirmAction && detail && (
        <div className="modal-backdrop" onClick={() => setConfirmAction(null)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <h3 className="card-title" style={{ marginBottom: 8, fontSize: 16 }}>
              {confirmAction.type === "merge" ? "确认合并题组？" : "确认拆出新题组？"}
            </h3>
            <p className="muted" style={{ margin: "0 0 18px", fontSize: 13.5, lineHeight: 1.6 }}>
              {confirmAction.type === "merge"
                ? `即将把题组 #${detail.id} 的全部 ${detail.member_count} 道题目合并至目标题组 #${confirmAction.targetId}，并自动重算代表样本池。`
                : `即将把已勾选的 ${splitSelection.length} 道题目从题组 #${detail.id} 中拆分出去，建立独立新题组。`}
            </p>
            <div className="row" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setConfirmAction(null)}>
                取消
              </button>
              <button
                className="btn btn-primary"
                onClick={() =>
                  confirmAction.type === "merge"
                    ? executeMerge(confirmAction.targetId)
                    : executeSplit()
                }
              >
                确认执行
              </button>
            </div>
          </div>
        </div>
      )}

      {editingQ && (
        <div className="modal-backdrop" onClick={() => setEditingQ(null)}>
          <div className="modal-card" style={{ maxWidth: 640 }} onClick={(e) => e.stopPropagation()}>
            <h3 className="card-title" style={{ marginBottom: 14, fontSize: 16 }}>
              行内微编辑题目 #{editingQ.id}
            </h3>
            <label className="field-label">题干（保存后自动重算双层规范化并刷新索引）</label>
            <textarea
              className="textarea"
              rows={4}
              value={editDraft.raw_text}
              onChange={(e) => setEditDraft({ ...editDraft, raw_text: e.target.value })}
            />
            <label className="field-label" style={{ marginTop: 10 }}>
              答案
            </label>
            <textarea
              className="textarea"
              rows={3}
              value={editDraft.answer}
              onChange={(e) => setEditDraft({ ...editDraft, answer: e.target.value })}
            />
            <label className="field-label" style={{ marginTop: 10 }}>
              解析
            </label>
            <textarea
              className="textarea"
              rows={2}
              value={editDraft.analysis}
              onChange={(e) => setEditDraft({ ...editDraft, analysis: e.target.value })}
            />
            <label className="field-label" style={{ marginTop: 10 }}>
              来源
            </label>
            <input
              className="input"
              value={editDraft.source}
              onChange={(e) => setEditDraft({ ...editDraft, source: e.target.value })}
            />
            <div className="row" style={{ marginTop: 16, justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setEditingQ(null)}>
                取消
              </button>
              <button className="btn btn-primary" onClick={handleSaveEdit}>
                保存并刷新索引
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
