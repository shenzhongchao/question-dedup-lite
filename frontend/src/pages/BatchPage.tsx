import { useEffect, useRef, useState } from "react";
import { CheckCircle2, Download, FileSpreadsheet, Play, UploadCloud } from "lucide-react";
import { api } from "../api/client";
import { useToast } from "../components/Toast";

const STATUS_LABEL: Record<string, { label: string; cls: string }> = {
  completed: { label: "已完成", cls: "badge-green" },
  running: { label: "处理中", cls: "badge-blue" },
  pending: { label: "排队中", cls: "badge-gray" },
  failed: { label: "失败", cls: "badge-red" },
  interrupted: { label: "已中断", cls: "badge-red" },
};

const VERDICT_LABEL: Record<string, { label: string; cls: string }> = {
  confirmed_duplicate: { label: "明确重复", cls: "badge-red" },
  suspected_duplicate: { label: "疑似 / 变式", cls: "badge-amber" },
  unique: { label: "未发现重复", cls: "badge-green" },
};

export function BatchPage({ namespace }: { namespace: string }) {
  const { pushToast } = useToast();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [preview, setPreview] = useState<Awaited<ReturnType<typeof api.previewBatch>> | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [mode, setMode] = useState<"check_only" | "check_and_ingest">("check_only");
  const [jobs, setJobs] = useState<Array<Record<string, unknown>>>([]);
  const [selectedJob, setSelectedJob] = useState<Record<string, unknown> | null>(null);
  const [jobItems, setJobItems] = useState<Array<Record<string, unknown>>>([]);
  const [verdictFilter, setVerdictFilter] = useState("all");
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function loadJobs() {
    const list = await api.listBatchJobs(namespace);
    setJobs(list);
    if (selectedJob) {
      const updated = list.find((j) => j.id === selectedJob.id);
      if (updated) setSelectedJob(updated);
    } else if (list.length > 0) {
      setSelectedJob(list[0]);
    }
  }

  useEffect(() => {
    setSelectedJob(null);
    loadJobs();
  }, [namespace]);

  useEffect(() => {
    const hasActive = jobs.some((j) => j.status === "pending" || j.status === "running");
    if (!hasActive) return;
    const timer = setInterval(() => {
      loadJobs();
    }, 1500);
    return () => clearInterval(timer);
  }, [jobs, namespace]);

  useEffect(() => {
    if (!selectedJob) return;
    api
      .getBatchItems(Number(selectedJob.id), verdictFilter, 1)
      .then((res) => setJobItems(res.items))
      .catch(() => {});
  }, [selectedJob?.id, selectedJob?.status, verdictFilter]);

  async function handleFileSelect(file: File) {
    setUploading(true);
    setError(null);
    try {
      const p = await api.previewBatch(file);
      setPreview(p);
      const flat: Record<string, string> = {};
      for (const [k, v] of Object.entries(p.suggested_mapping)) {
        if (typeof v === "string") flat[k] = v;
      }
      setMapping(flat);
      pushToast(`已识别 ${p.filename}（${p.headers.length} 列），请确认字段映射`, {
        kind: "info",
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setUploading(false);
    }
  }

  async function handleStartJob() {
    if (!preview) return;
    setError(null);
    const fd = new FormData();
    fd.append("namespace", namespace);
    fd.append("mode", mode);
    fd.append("file_token", preview.file_token);
    fd.append("filename", preview.filename);
    const fullMapping: Record<string, unknown> = {
      ...preview.suggested_mapping,
      ...mapping,
    };
    fd.append("column_mapping", JSON.stringify(fullMapping));
    try {
      const job = await api.createBatchJob(fd);
      setPreview(null);
      setSelectedJob(job);
      await loadJobs();
      pushToast(`批量任务 #${String(job.id)} 已启动，正在后台流式查重`, { kind: "success" });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  const summary = (selectedJob?.summary || {}) as Record<string, unknown>;
  const currentStep = preview ? 2 : selectedJob?.status === "completed" ? 3 : 1;

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">批量查重与导入</h1>
          <p className="page-subtitle">
            选择 CSV、JSONL 或 Excel 文件，同时检查文件内重复和已有题库中的重复。
          </p>
        </div>
      </div>

      <section className="card">
        <div className="stepper">
          <span className={`step-pill ${currentStep === 1 ? "active" : "done"}`}>
            {currentStep > 1 ? <CheckCircle2 size={14} /> : "1"} 上传题库文件
          </span>
          <span className={`step-pill ${currentStep === 2 ? "active" : currentStep > 2 ? "done" : ""}`}>
            {currentStep > 2 ? <CheckCircle2 size={14} /> : "2"} 确认字段与模式
          </span>
          <span className={`step-pill ${currentStep === 3 ? "active" : ""}`}>
            3 查看查重明细
          </span>
        </div>

        <input
          ref={fileInputRef}
          type="file"
          style={{ display: "none" }}
          accept=".csv,.jsonl,.ndjson,.xlsx"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) handleFileSelect(f);
            e.target.value = "";
          }}
        />

        <div
          className={`dropzone ${dragging ? "dragging" : ""}`}
          onClick={() => fileInputRef.current?.click()}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            const f = e.dataTransfer.files?.[0];
            if (f) handleFileSelect(f);
          }}
        >
          <UploadCloud size={28} color="var(--accent)" />
          <div className="dropzone-title">
            {uploading ? "正在解析文件表头与样例行..." : "拖拽题库文件到此处，或点击选择文件"}
          </div>
          <div className="dropzone-sub">支持 .csv / .jsonl / .xlsx，系统自动智能匹配题干与答案列</div>
        </div>

        {error && (
          <div className="alert-err" style={{ marginTop: 12 }}>
            {error}
          </div>
        )}

        {preview && (
          <div className="advanced-drawer" style={{ marginTop: 16 }}>
            <div className="row" style={{ marginBottom: 12, justifyContent: "space-between" }}>
              <div className="row">
                <FileSpreadsheet size={16} color="var(--accent)" />
                <strong>{preview.filename}</strong>
                <span className="badge badge-blue">{preview.headers.length} 列已自动识别</span>
              </div>
              <button className="btn btn-ghost btn-sm" onClick={() => setPreview(null)}>
                取消上传
              </button>
            </div>

            <div className="grid-2" style={{ marginBottom: 14 }}>
              {(
                [
                  ["raw_text", "题干列（必填）"],
                  ["external_id", "外部 ID 列"],
                  ["source", "来源 / 教材列"],
                  ["answer", "答案列"],
                  ["analysis", "解析 / 提示列"],
                  ["question_type", "题型列"],
                ] as const
              ).map(([field, label]) => (
                <div key={field}>
                  <label className="field-label">{label}</label>
                  <select
                    className="select"
                    value={mapping[field] || ""}
                    onChange={(e) => setMapping({ ...mapping, [field]: e.target.value })}
                  >
                    <option value="">（不映射）</option>
                    {preview.headers.map((h) => (
                      <option key={h} value={h}>
                        {h}
                      </option>
                    ))}
                  </select>
                </div>
              ))}
            </div>

            <div className="row" style={{ justifyContent: "space-between" }}>
              <div className="row" style={{ gap: 16 }}>
                <label className="row" style={{ cursor: "pointer" }}>
                  <input
                    type="radio"
                    checked={mode === "check_only"}
                    onChange={() => setMode("check_only")}
                  />
                  <span>仅查重（不改动题库）</span>
                </label>
                <label className="row" style={{ cursor: "pointer" }}>
                  <input
                    type="radio"
                    checked={mode === "check_and_ingest"}
                    onChange={() => setMode("check_and_ingest")}
                  />
                  <span>查重并入库（自动单跳归组）</span>
                </label>
              </div>
              <button
                className="btn btn-primary"
                disabled={!mapping.raw_text}
                onClick={handleStartJob}
              >
                <Play size={14} /> 开始批量查重
              </button>
            </div>
          </div>
        )}
      </section>

      <div className="split-pane" style={{ marginTop: 16 }}>
        <aside className="card">
          <div className="card-header">
            <h3 className="card-title">批量任务记录（{jobs.length}）</h3>
          </div>
          {jobs.length === 0 ? (
            <div className="empty-state">
              <div className="empty-state-title">暂无批量记录</div>
              <div>上传题库文件后，可在这里查看各次查重的结果。</div>
            </div>
          ) : (
            jobs.map((j) => {
              const st = STATUS_LABEL[String(j.status)] ?? {
                label: String(j.status),
                cls: "badge-gray",
              };
              return (
                <button
                  key={String(j.id)}
                  className={`list-item-btn ${selectedJob?.id === j.id ? "selected" : ""}`}
                  onClick={() => setSelectedJob(j)}
                >
                  <div className="row" style={{ marginBottom: 4 }}>
                    <strong className="tabular">#{String(j.id)}</strong>
                    <span className={`badge ${st.cls}`}>{st.label}</span>
                    <span className="badge badge-gray">
                      {j.mode === "check_only" ? "仅查重" : "查重入库"}
                    </span>
                  </div>
                  <div style={{ fontSize: 13, fontWeight: 600 }}>{String(j.filename)}</div>
                  <div className="muted tabular">已处理 {String(j.processed_count)} 题</div>
                </button>
              );
            })
          )}
        </aside>

        <section className="card">
          {!selectedJob ? (
            <div className="empty-state">
              <div className="empty-state-title">选择左侧任务查看查重结果</div>
              <div>查看逐题判定和命中题组，导出 Excel 或 CSV 明细。</div>
            </div>
          ) : (
            <>
              <div className="card-header">
                <div>
                  <h3 className="card-title">
                    任务 #{String(selectedJob.id)} — {String(selectedJob.filename)}
                  </h3>
                  <div className="muted" style={{ marginTop: 2 }}>
                    模式：{selectedJob.mode === "check_only" ? "仅查重" : "查重并入库"} · 状态：
                    {(STATUS_LABEL[String(selectedJob.status)]?.label ?? String(selectedJob.status))}
                  </div>
                </div>
                {selectedJob.status === "completed" && (
                  <div className="row">
                    <a
                      className="btn btn-sm"
                      href={`/api/v1/batch/jobs/${String(selectedJob.id)}/export?format=xlsx`}
                    >
                      <Download size={13} /> 导出 Excel 报告
                    </a>
                    <a
                      className="btn btn-sm"
                      href={`/api/v1/batch/jobs/${String(selectedJob.id)}/export?format=csv`}
                    >
                      <Download size={13} /> 导出 CSV
                    </a>
                  </div>
                )}
              </div>

              {selectedJob.status === "completed" && (
                <>
                  <div className="kpi-grid">
                    <div className="kpi-card">
                      <div className="kpi-label">已处理题数</div>
                      <div className="kpi-value tabular">{String(summary.total_count ?? 0)}</div>
                      <div className="kpi-sub">流式分块查重完成</div>
                    </div>
                    <div className="kpi-card">
                      <div className="kpi-label">未发现重复</div>
                      <div className="kpi-value tabular" style={{ color: "var(--green)" }}>
                        {String(summary.unique_count ?? 0)}
                      </div>
                      <div className="kpi-sub">
                        与文件和已有题库比对
                      </div>
                    </div>
                    <div className="kpi-card">
                      <div className="kpi-label">明确重复</div>
                      <div className="kpi-value tabular" style={{ color: "var(--red)" }}>
                        {String(summary.confirmed_duplicate_count ?? 0)}
                      </div>
                      <div className="kpi-sub">
                        其中文件内重复 {String(summary.in_batch_duplicate_count ?? 0)} 题
                      </div>
                    </div>
                    <div className="kpi-card">
                      <div className="kpi-label">疑似重复</div>
                      <div className="kpi-value tabular" style={{ color: "var(--amber)" }}>
                        {String(summary.suspected_duplicate_count ?? 0)}
                      </div>
                      <div className="kpi-sub">
                        其中疑似变式{" "}
                        {String(summary.variant_count ?? 0)}
                      </div>
                    </div>
                  </div>

                </>
              )}

              <div className="row" style={{ marginBottom: 10 }}>
                <strong style={{ fontSize: 13 }}>逐题查重明细（前 30 条）</strong>
                {(["all", "confirmed_duplicate", "suspected_duplicate", "unique"] as const).map(
                  (v) => (
                    <button
                      key={v}
                      className={`btn btn-sm ${verdictFilter === v ? "btn-primary" : ""}`}
                      onClick={() => setVerdictFilter(v)}
                    >
                      {v === "all"
                        ? "全部"
                        : v === "confirmed_duplicate"
                          ? "明确重复"
                          : v === "suspected_duplicate"
                            ? "疑似 / 变式"
                            : "未发现重复"}
                    </button>
                  )
                )}
              </div>

              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>行号</th>
                      <th>判定</th>
                      <th>相似度</th>
                      <th>命中题组 / 来源</th>
                      <th>题干摘要</th>
                    </tr>
                  </thead>
                  <tbody>
                    {jobItems.map((it) => {
                      const vm = VERDICT_LABEL[String(it.verdict)] ?? {
                        label: String(it.verdict),
                        cls: "badge-gray",
                      };
                      return (
                        <tr key={String(it.id)}>
                          <td className="tabular">{String(it.row_index)}</td>
                          <td>
                            <span className={`badge ${vm.cls}`}>{vm.label}</span>
                          </td>
                          <td className="tabular">
                            {it.score !== null ? `${(Number(it.score) * 100).toFixed(1)}%` : "—"}
                          </td>
                          <td>
                            {it.matched_group_id ? `#${String(it.matched_group_id)}` : "—"}
                            {it.matched_source ? (
                              <div className="muted">{String(it.matched_source)}</div>
                            ) : null}
                          </td>
                          <td style={{ maxWidth: 380 }}>
                            {String(it.raw_text || "").slice(0, 110)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
