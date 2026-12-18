import { useEffect, useState } from "react";
import { api, type DedupConfig, type NamespaceItem } from "../api/client";

interface SettingsOpsPageProps {
  currentNamespace: NamespaceItem | null;
  onRefreshNamespaces: () => Promise<void>;
}

export function SettingsOpsPage({
  currentNamespace,
  onRefreshNamespaces,
}: SettingsOpsPageProps) {
  const [tab, setTab] = useState<"config" | "ops">("config");
  const [cfg, setCfg] = useState<DedupConfig | null>(currentNamespace?.config ?? null);
  const [msg, setMsg] = useState<string | null>(null);

  // Ops state
  const [apiKeys, setApiKeys] = useState<Array<Record<string, unknown>>>([]);
  const [newKeyName, setNewKeyName] = useState("");
  const [createdKeyPlain, setCreatedKeyPlain] = useState<string | null>(null);
  const [index, setIndex] = useState<Awaited<ReturnType<typeof api.indexStatus>> | null>(null);

  useEffect(() => {
    setCfg(currentNamespace?.config ?? null);
  }, [currentNamespace]);

  async function loadOps() {
    const [keys, stats] = await Promise.all([api.listApiKeys(), api.indexStatus()]);
    setApiKeys(keys);
    setIndex(stats);
  }

  useEffect(() => {
    if (tab === "ops") loadOps();
  }, [tab, currentNamespace?.code]);

  async function handleSaveConfig() {
    if (!currentNamespace || !cfg) return;
    await api.updateNamespaceConfig(currentNamespace.code, cfg);
    await onRefreshNamespaces();
    setMsg(`已热更新题库组「${currentNamespace.name}」的参数配置`);
  }

  async function handleCreateKey() {
    if (!newKeyName.trim()) return;
    const res = await api.createApiKey(newKeyName.trim());
    setCreatedKeyPlain(String(res.plaintext_key));
    setNewKeyName("");
    await loadOps();
  }

  async function handleReindex() {
    await api.triggerReindex();
    setMsg("已从本地题库重建索引");
    await loadOps();
  }

  return (
    <section className="card">
      <div className="tabs">
        <button
          className={`tab-btn ${tab === "config" ? "active" : ""}`}
          onClick={() => setTab("config")}
        >
          参数热更新
        </button>
        <button
          className={`tab-btn ${tab === "ops" ? "active" : ""}`}
          onClick={() => setTab("ops")}
        >
          API Key 与本地索引
        </button>
      </div>

      {msg && (
        <div className="badge badge-green" style={{ marginBottom: 14, padding: "6px 10px" }}>
          {msg}
        </div>
      )}

      {tab === "config" && currentNamespace && cfg && (
        <div style={{ maxWidth: 640 }}>
          <h3 className="card-title" style={{ marginBottom: 12 }}>
            当前题库组：{currentNamespace.name}（{currentNamespace.code} ·{" "}
            {currentNamespace.preset_type}）
          </h3>
          <div className="grid-2">
            <div>
              <label className="field-label">明确重复阈值 (confirmed_threshold)</label>
              <input
                type="number"
                step="0.01"
                className="input tabular"
                value={cfg.confirmed_threshold}
                onChange={(e) =>
                  setCfg({ ...cfg, confirmed_threshold: parseFloat(e.target.value) || 0.88 })
                }
              />
            </div>
            <div>
              <label className="field-label">疑似重复阈值 (suspected_threshold)</label>
              <input
                type="number"
                step="0.01"
                className="input tabular"
                value={cfg.suspected_threshold}
                onChange={(e) =>
                  setCfg({ ...cfg, suspected_threshold: parseFloat(e.target.value) || 0.68 })
                }
              />
            </div>
            <div>
              <label className="field-label">候选题组数量</label>
              <input
                type="number"
                className="input tabular"
                value={cfg.recall_top_k}
                onChange={(e) => setCfg({ ...cfg, recall_top_k: parseInt(e.target.value, 10) || 20 })}
              />
            </div>
            <div>
              <label className="field-label">每题组代表样本上限</label>
              <input
                type="number"
                className="input tabular"
                value={cfg.representative_limit}
                onChange={(e) =>
                  setCfg({ ...cfg, representative_limit: parseInt(e.target.value, 10) || 10 })
                }
              />
            </div>
          </div>

          <div className="row" style={{ marginTop: 14 }}>
            <label className="row" style={{ cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={cfg.enable_numeric_guardrail}
                onChange={(e) => setCfg({ ...cfg, enable_numeric_guardrail: e.target.checked })}
              />
              <span>开启数字常量变式护栏</span>
            </label>
            <label className="row" style={{ cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={cfg.enable_antonym_guardrail}
                onChange={(e) => setCfg({ ...cfg, enable_antonym_guardrail: e.target.checked })}
              />
              <span>开启反义词 / 比较符号护栏</span>
            </label>
          </div>

          <button className="btn btn-primary" style={{ marginTop: 16 }} onClick={handleSaveConfig}>
            保存并热生效
          </button>
        </div>
      )}

      {tab === "ops" && (
        <div className="grid-2">
          <div>
            <h3 className="card-title" style={{ marginBottom: 10 }}>
              API Key 管理（业务系统调用 X-API-Key）
            </h3>
            <div className="row" style={{ marginBottom: 10 }}>
              <input
                className="input"
                style={{ width: 220 }}
                placeholder="Key 名称（如：教研题库后台）"
                value={newKeyName}
                onChange={(e) => setNewKeyName(e.target.value)}
              />
              <button className="btn btn-primary btn-sm" onClick={handleCreateKey}>
                生成 Key
              </button>
            </div>
            {createdKeyPlain && (
              <div className="alert-warn" style={{ marginBottom: 10 }}>
                请立即复制保存（仅显示一次）：<code>{createdKeyPlain}</code>
              </div>
            )}
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>名称</th>
                    <th>前缀</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {apiKeys.map((k) => (
                    <tr key={String(k.id)}>
                      <td>{String(k.name)}</td>
                      <td className="tabular">
                        <code>{String(k.key_prefix)}...</code>
                      </td>
                      <td>
                        <button
                          className="btn btn-sm"
                          onClick={async () => {
                            await api.revokeApiKey(Number(k.id));
                            await loadOps();
                          }}
                        >
                          吊销
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div>
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
              <h3 className="card-title">本地检索索引</h3>
              <button className="btn btn-primary btn-sm" onClick={handleReindex}>
                重建索引
              </button>
            </div>
            {index && (
              <p className="muted">已索引 {index.total_docs} 条代表样本，共 {index.unique_tokens} 个检索词。</p>
            )}
            <p className="muted">其他本地工具写入题库后，可在这里重新加载索引。重建时请暂停写入。</p>
          </div>
        </div>
      )}
    </section>
  );
}
