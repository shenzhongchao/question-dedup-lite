import { useEffect, useState } from "react";
import { ArrowRight, FileSpreadsheet, Search } from "lucide-react";
import { api } from "../api/client";
import { MathHtml } from "../components/MathHtml";

interface OverviewPageProps {
  namespace: string;
  onJumpToGroup: (groupId: number) => void;
  onNavigate: (tab: string) => void;
}

export function OverviewPage({ namespace, onJumpToGroup, onNavigate }: OverviewPageProps) {
  const [data, setData] = useState<Awaited<ReturnType<typeof api.overview>> | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    setError(null);
    api
      .overview(namespace)
      .then(setData)
      .catch((e) => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => setLoading(false));
  }, [namespace]);

  if (loading) return <div className="card muted">正在加载题库健康度数据...</div>;
  if (error) return <div className="alert-err">{error}</div>;
  if (!data) return null;

  const { summary, top_duplicate_groups } = data;
  const totalQ = Math.max(1, summary.total_questions);
  const keptPct = (summary.kept_questions / totalQ) * 100;
  const pendingPct = (summary.pending_questions / totalQ) * 100;
  const discPct = (summary.discarded_questions / totalQ) * 100;

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">题库质量总览看板</h1>
          <p className="page-subtitle">
            查看本地题库的重复情况、待审题组和需要人工确认的题目。
          </p>
        </div>
        <div className="row">
          <button className="btn" onClick={() => onNavigate("batch")}>
            <FileSpreadsheet size={15} /> 批量查重与导入
          </button>
          <button className="btn btn-primary" onClick={() => onNavigate("check")}>
            <Search size={15} /> 立即实时查重
          </button>
        </div>
      </div>

      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">总入库题量</div>
          <div className="kpi-value tabular">{summary.total_questions.toLocaleString()}</div>
          <div className="seg-bar" style={{ height: 6, marginTop: 10 }}>
            <div className="seg-green" style={{ width: `${keptPct}%` }} />
            <div className="seg-amber" style={{ width: `${pendingPct}%` }} />
            <div className="seg-red" style={{ width: `${discPct}%` }} />
          </div>
          <div className="kpi-sub">
            保留 {summary.kept_questions} · 待审 {summary.pending_questions} · 舍弃{" "}
            {summary.discarded_questions}
          </div>
        </div>

        <div className="kpi-card clickable" onClick={() => onNavigate("groups")}>
          <div className="kpi-label">唯一题组数</div>
          <div className="kpi-value tabular">{summary.unique_groups.toLocaleString()}</div>
          <div className="kpi-sub">
            含多成员重复题组 <strong>{summary.multi_member_groups_count}</strong> 个
          </div>
        </div>

        <div className="kpi-card">
          <div className="kpi-label">整体重复率</div>
          <div
            className="kpi-value tabular"
            style={{ color: summary.duplicate_rate > 0.25 ? "var(--red)" : "var(--accent)" }}
          >
            {(summary.duplicate_rate * 100).toFixed(1)}%
          </div>
          <div className="kpi-sub">按单跳题组归并后的冗余占比</div>
        </div>

        <div className="kpi-card clickable" onClick={() => onNavigate("groups")}>
          <div className="kpi-top">
            <span className="kpi-label">待审题组积压</span>
            <ArrowRight size={14} color="var(--ink-muted)" />
          </div>
          <div className="kpi-value tabular" style={{ color: "var(--amber)" }}>
            {summary.pending_groups_count}
          </div>
          <div className="kpi-sub">点击进入题组审核工作台</div>
        </div>

        <div className="kpi-card clickable" onClick={() => onNavigate("reviews")}>
          <div className="kpi-top">
            <span className="kpi-label">待确认疑似复核</span>
            <ArrowRight size={14} color="var(--ink-muted)" />
          </div>
          <div className="kpi-value tabular" style={{ color: "var(--accent)" }}>
            {summary.open_review_tasks_count}
          </div>
          <div className="kpi-sub">点击进入疑似复核队列</div>
        </div>
      </div>

      <section className="card">
        <div className="card-header">
          <h2 className="card-title">高频重复题组 Top 10</h2>
          <span className="muted">点击直接进入题组多解法策展</span>
        </div>
        {top_duplicate_groups.length === 0 ? (
          <div className="empty-state">
            <div className="empty-state-title">暂无多成员重复题组</div>
            <div>同组有多个版本时，可在这里检查差异并选择保留哪些题目。</div>
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>题组</th>
                  <th>主展示题干</th>
                  <th className="tabular">成员 / 保留</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {top_duplicate_groups.map((g) => (
                  <tr key={g.group_id}>
                    <td className="tabular">
                      <strong>#{g.group_id}</strong>
                      <div className="muted">{g.distinct_sources} 题源</div>
                    </td>
                    <td style={{ maxWidth: 340 }}>
                      <MathHtml
                        content={
                          g.anchor_raw_text.length > 220
                            ? g.anchor_raw_text.slice(0, 220) + "..."
                            : g.anchor_raw_text
                        }
                      />
                    </td>
                    <td className="tabular">
                      <span className="badge badge-blue">{g.member_count} 条</span>{" "}
                      <span className="badge badge-green">留 {g.kept_count}</span>
                    </td>
                    <td>
                      <button
                        className="btn btn-sm"
                        onClick={() => onJumpToGroup(g.group_id)}
                      >
                        审核 <ArrowRight size={12} />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
