import { useState } from "react";
import {
  ArrowRight,
  ChevronDown,
  ChevronUp,
  PlusCircle,
  Search,
  ShieldAlert,
  SlidersHorizontal,
  Sparkles,
} from "lucide-react";
import { api, type DedupCheckResponse } from "../api/client";
import { DiffView } from "../components/DiffView";
import { MathHtml } from "../components/MathHtml";
import { useToast } from "../components/Toast";

interface DedupCheckPageProps {
  namespace: string;
  onJumpToGroup: (groupId: number) => void;
}

const VERDICT_META: Record<
  string,
  { label: string; cls: string; barColor: string; desc: string }
> = {
  confirmed_duplicate: {
    label: "明确重复",
    cls: "badge-red",
    barColor: "var(--red)",
    desc: "命中已有题组，入库将单跳挂入最高分组",
  },
  suspected_duplicate: {
    label: "疑似重复 / 变式",
    cls: "badge-amber",
    barColor: "var(--amber)",
    desc: "处于灰色阈值或命中变式护栏，建议人工复核或作为举一反三推荐",
  },
  unique: {
    label: "不重复（独立新题）",
    cls: "badge-green",
    barColor: "var(--green)",
    desc: "库内未命中重复题，可安全入库建立新题组",
  },
};

const QUICK_SAMPLES = [
  {
    label: "例 1：二次函数最值（LaTeX）",
    text: "已知函数 $f(x) = x^2 - 4x + 3$ 在区间 $[0, 3]$ 上，求函数 $f(x)$ 的最小值。",
  },
  {
    label: "例 2：反义翻转对比（求最大值）",
    text: "已知函数 $f(x) = x^2 - 4x + 3$ 在区间 $[0, 3]$ 上，求函数 $f(x)$ 的最大值。",
  },
  {
    label: "例 3：等差数列数字变式",
    text: "已知等差数列 $\\{a_n\\}$ 满足 $a_1 = 3, d = 5$，求 $\\frac{1}{2}a_8$ 的值。",
  },
];

export function DedupCheckPage({ namespace, onJumpToGroup }: DedupCheckPageProps) {
  const { pushToast } = useToast();
  const [rawText, setRawText] = useState("");
  const [source, setSource] = useState("");
  const [includeTokens, setIncludeTokens] = useState(false);
  const [overrideConfirmed, setOverrideConfirmed] = useState("");
  const [overrideSuspected, setOverrideSuspected] = useState("");
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [showNormDetail, setShowNormDetail] = useState(false);
  const [loading, setLoading] = useState(false);
  const [ingesting, setIngesting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<DedupCheckResponse | null>(null);

  async function handleCheck(textOverride?: string) {
    const text = (textOverride ?? rawText).trim();
    if (!text) return;
    setLoading(true);
    setError(null);
    try {
      const payload: Record<string, unknown> = {
        namespace,
        raw_text: text,
        include_tokens: includeTokens,
        include_diff: true,
      };
      if (source.trim()) payload.source = source.trim();
      if (overrideConfirmed) payload.confirmed_threshold = parseFloat(overrideConfirmed);
      if (overrideSuspected) payload.suspected_threshold = parseFloat(overrideSuspected);
      const res = await api.dedupCheck(payload);
      setResult(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }

  async function handleIngest() {
    if (!rawText.trim()) return;
    setIngesting(true);
    setError(null);
    try {
      const res = await api.ingestQuestion({
        namespace,
        raw_text: rawText,
        source: source.trim() || "手动录入",
        on_duplicate: "attach",
      });
      const gid = Number(res.group_id);
      const action = String(res.action || "");
      const humanMsg =
        action === "attached"
          ? `已归入已有题组 #${gid}`
          : action === "created_suspected"
            ? `已独立建组 #${gid}，并加入疑似复核队列`
            : `已作为新题入库，创建题组 #${gid}`;
      pushToast(humanMsg, {
        kind: "success",
        actionLabel: "查看题组",
        onAction: () => onJumpToGroup(gid),
      });
      await handleCheck();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setIngesting(false);
    }
  }

  const vm = result ? VERDICT_META[result.verdict] ?? VERDICT_META.unique : null;

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">实时查重与变式发现</h1>
          <p className="page-subtitle">
            输入任意纯文本、HTML 或 LaTeX 题干，毫秒级识别重复题与相似变式题（按 Ctrl+Enter 快速查重）。
          </p>
        </div>
      </div>

      <section className="card">
        <div className="sample-bar">
          <span className="muted" style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
            <Sparkles size={13} /> 快速试算示例：
          </span>
          {QUICK_SAMPLES.map((s) => (
            <button
              key={s.label}
              type="button"
              className="sample-chip"
              onClick={() => {
                setRawText(s.text);
                handleCheck(s.text);
              }}
            >
              {s.label}
            </button>
          ))}
        </div>

        <textarea
          className="textarea"
          rows={4}
          placeholder="粘贴题干内容，支持 $...$ / $$...$$ 数学公式与 HTML 标签..."
          value={rawText}
          onChange={(e) => setRawText(e.target.value)}
          onKeyDown={(e) => {
            if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
              e.preventDefault();
              handleCheck();
            }
          }}
        />

        {rawText.trim() && (
          <div className="live-preview-box">
            <div className="field-label" style={{ marginBottom: 4 }}>
              公式实时预览
            </div>
            <MathHtml content={rawText} />
          </div>
        )}

        <div className="row" style={{ marginTop: 14, justifyContent: "space-between" }}>
          <button
            type="button"
            className="collapsible-toggle"
            onClick={() => setShowAdvanced((v) => !v)}
          >
            <SlidersHorizontal size={14} />
            <span>高级查重参数（来源 / 临时阈值 / 分词调试）</span>
            {showAdvanced ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
          </button>

          <div className="row">
            <button
              className="btn"
              disabled={ingesting || !rawText.trim()}
              onClick={handleIngest}
            >
              <PlusCircle size={15} />
              {ingesting ? "入库中..." : "查重并入库"}
            </button>
            <button
              className="btn btn-primary"
              disabled={loading || !rawText.trim()}
              onClick={() => handleCheck()}
            >
              <Search size={15} />
              {loading ? "查重计算中..." : "立即查重"}
            </button>
          </div>
        </div>

        {showAdvanced && (
          <div className="advanced-drawer">
            <div className="row">
              <div style={{ flex: "1 1 220px" }}>
                <label className="field-label">题源标签 / 过滤来源（可选）</label>
                <input
                  className="input"
                  placeholder="例如：2025 高考模拟卷"
                  value={source}
                  onChange={(e) => setSource(e.target.value)}
                />
              </div>
              <div style={{ width: 150 }}>
                <label className="field-label">临时明确阈值 (0~1)</label>
                <input
                  className="input tabular"
                  placeholder="沿用学科默认"
                  value={overrideConfirmed}
                  onChange={(e) => setOverrideConfirmed(e.target.value)}
                />
              </div>
              <div style={{ width: 150 }}>
                <label className="field-label">临时疑似阈值 (0~1)</label>
                <input
                  className="input tabular"
                  placeholder="沿用学科默认"
                  value={overrideSuspected}
                  onChange={(e) => setOverrideSuspected(e.target.value)}
                />
              </div>
              <label className="row" style={{ marginTop: 18, cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={includeTokens}
                  onChange={(e) => setIncludeTokens(e.target.checked)}
                />
                <span style={{ fontSize: 13 }}>返回分词词元明细</span>
              </label>
            </div>
          </div>
        )}

        {error && (
          <div className="alert-err" style={{ marginTop: 12 }}>
            {error}
          </div>
        )}
      </section>

      {result && vm && (
        <>
          <section className="card">
            <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
              <div>
                <div className="row" style={{ gap: 10 }}>
                  <span
                    className={`badge ${vm.cls}`}
                    style={{ fontSize: 13.5, padding: "5px 12px" }}
                  >
                    {vm.label}
                  </span>
                  <span className="muted tabular">耗时 {result.latency_ms} ms</span>
                </div>
                <div className="muted" style={{ marginTop: 6 }}>
                  {vm.desc}
                </div>
              </div>

              <div style={{ minWidth: 240 }}>
                <div className="row" style={{ justifyContent: "space-between", marginBottom: 4 }}>
                  <span className="muted">最高精排置信度</span>
                  <strong className="tabular" style={{ fontSize: 18, color: vm.barColor }}>
                    {(result.max_score * 100).toFixed(1)}%
                  </strong>
                </div>
                <div className="score-meter-track">
                  <div
                    className="score-meter-fill"
                    style={{
                      width: `${Math.min(100, Math.round(result.max_score * 100))}%`,
                      background: vm.barColor,
                    }}
                  />
                </div>
              </div>
            </div>

            <div style={{ marginTop: 14, paddingTop: 12, borderTop: "1px solid var(--border)" }}>
              <button
                type="button"
                className="collapsible-toggle"
                onClick={() => setShowNormDetail((v) => !v)}
              >
                <span>查看双层规范化文本与分词明细（{result.normalized.norm_version}）</span>
                {showNormDetail ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
              </button>

              {showNormDetail && (
                <div style={{ marginTop: 12 }}>
                  <div className="grid-2">
                    <div>
                      <div className="field-label">精排文本（保真数学语义）</div>
                      <div className="diff-box">{result.normalized.scoring_text || "（空）"}</div>
                    </div>
                    <div>
                      <div className="field-label">召回文本（强折叠容错）</div>
                      <div className="diff-box">{result.normalized.recall_text || "（空）"}</div>
                    </div>
                  </div>
                  {result.tokens && (
                    <div style={{ marginTop: 12 }}>
                      <div className="field-label">
                        搜索分词词元（共 {result.tokens.smart.length} 项）
                      </div>
                      <div>
                        {result.tokens.smart.map((tok, i) => (
                          <span key={i} className="token-chip">
                            {tok}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          </section>

          {result.variants.length > 0 && (
            <section
              className="card"
              style={{
                borderColor: "var(--amber-border)",
                background: "linear-gradient(180deg, #fffdf7 0%, #ffffff 42%)",
              }}
            >
              <div className="card-header">
                <div className="row">
                  <ShieldAlert size={18} color="var(--amber)" />
                  <h3 className="card-title">
                    变式护栏已拦截 · 相似变式推荐（{result.variants.length} 组）
                  </h3>
                </div>
                <span className="badge badge-amber">已防止误判为重复 · 可用于举一反三</span>
              </div>
              {result.variants.map((v) => (
                <div
                  key={v.group_id}
                  style={{
                    padding: "14px 0",
                    borderTop: "1px solid var(--border)",
                  }}
                >
                  <div className="row" style={{ marginBottom: 8 }}>
                    <strong className="tabular">题组 #{v.group_id}</strong>
                    <span className="badge badge-amber tabular">
                      原始分 {(v.raw_score * 100).toFixed(1)}% → 拦截后 {(v.final_score * 100).toFixed(1)}%
                    </span>
                    {v.guardrails.map((g, idx) => (
                      <span key={idx} className="badge badge-red">
                        {g.detail}
                      </span>
                    ))}
                    <button
                      className="btn btn-sm"
                      style={{ marginLeft: "auto" }}
                      onClick={() => onJumpToGroup(v.group_id)}
                    >
                      查看题组 <ArrowRight size={13} />
                    </button>
                  </div>
                  <MathHtml content={v.raw_text} />
                  <div style={{ marginTop: 8 }}>
                    <DiffView segments={v.diff} />
                  </div>
                </div>
              ))}
            </section>
          )}

          <section className="card">
            <div className="card-header">
              <h3 className="card-title">候选题组比对结果（{result.candidates.length}）</h3>
              <span className="muted">按题组代表样本聚合打分排序</span>
            </div>
            {result.candidates.length === 0 ? (
              <div className="empty-state">
                <div className="empty-state-title">库内未召回相似题组</div>
                <div>这是一道全新题目，可直接点击上方「查重并入库」建立独立题组。</div>
              </div>
            ) : (
              result.candidates.map((c) => {
                const cMeta = VERDICT_META[c.verdict] ?? VERDICT_META.unique;
                return (
                  <div
                    key={c.group_id}
                    style={{
                      padding: "16px 0",
                      borderTop: "1px solid var(--border)",
                    }}
                  >
                    <div className="row" style={{ marginBottom: 10 }}>
                      <strong className="tabular">题组 #{c.group_id}</strong>
                      <span className={`badge ${cMeta.cls}`}>{cMeta.label}</span>
                      <div className="score-meter" style={{ width: 170 }}>
                        <div className="score-meter-track">
                          <div
                            className="score-meter-fill"
                            style={{
                              width: `${Math.min(100, Math.round(c.final_score * 100))}%`,
                              background: cMeta.barColor,
                            }}
                          />
                        </div>
                        <strong className="tabular" style={{ fontSize: 13 }}>
                          {(c.final_score * 100).toFixed(1)}%
                        </strong>
                      </div>
                      <span className="muted tabular">
                        BLEU {(c.bleu_score * 100).toFixed(0)}% · 编辑{" "}
                        {(c.slide_edit_score * 100).toFixed(0)}% · 命中代表 {c.hit_rep_count} 条
                      </span>
                      {c.source && <span className="badge badge-gray">{c.source}</span>}
                      <button
                        className="btn btn-sm"
                        style={{ marginLeft: "auto" }}
                        onClick={() => onJumpToGroup(c.group_id)}
                      >
                        进入题组 <ArrowRight size={13} />
                      </button>
                    </div>
                    {c.guardrails.length > 0 && (
                      <div className="alert-warn" style={{ marginBottom: 10 }}>
                        护栏提示：{c.guardrails.map((g) => g.detail).join("；")}
                      </div>
                    )}
                    <MathHtml content={c.raw_text} />
                    <div style={{ marginTop: 8 }}>
                      <DiffView segments={c.diff} />
                    </div>
                  </div>
                );
              })
            )}
          </section>
        </>
      )}
    </div>
  );
}
