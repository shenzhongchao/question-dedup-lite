import { useEffect, useState } from "react";
import {
  Activity,
  Database,
  FileSpreadsheet,
  GitCompare,
  Layers,
  LogOut,
  Plus,
  Search,
  Settings,
  SlidersHorizontal,
} from "lucide-react";
import { api, ApiError, type NamespaceItem } from "./api/client";
import { ToastProvider, useToast } from "./components/Toast";
import { BatchPage } from "./pages/BatchPage";
import { DedupCheckPage } from "./pages/DedupCheckPage";
import { GroupsPage } from "./pages/GroupsPage";
import { OverviewPage } from "./pages/OverviewPage";
import { QuestionsPage } from "./pages/QuestionsPage";
import { ReviewsPage } from "./pages/ReviewsPage";
import { SettingsOpsPage } from "./pages/SettingsOpsPage";

type NavKey = "overview" | "check" | "groups" | "reviews" | "batch" | "questions" | "settings";

const VALID_TABS: NavKey[] = [
  "overview",
  "check",
  "groups",
  "reviews",
  "batch",
  "questions",
  "settings",
];

function readHashState(): { tab: NavKey; ns: string; groupId: number | null } {
  const raw = window.location.hash.replace(/^#/, "");
  const params = new URLSearchParams(raw);
  const t = params.get("tab") as NavKey | null;
  const tab: NavKey = t && VALID_TABS.includes(t) ? t : "overview";
  const ns = params.get("ns") || "math";
  const g = params.get("group");
  const groupId = g && !Number.isNaN(Number(g)) ? Number(g) : null;
  return { tab, ns, groupId };
}

function writeHashState(tab: NavKey, ns: string, groupId: number | null) {
  const params = new URLSearchParams();
  params.set("tab", tab);
  params.set("ns", ns);
  if (tab === "groups" && groupId) {
    params.set("group", String(groupId));
  }
  const next = `#${params.toString()}`;
  if (window.location.hash !== next) {
    window.history.replaceState(null, "", next);
  }
}

function BrandLogo() {
  return (
    <span className="brand-mark" aria-hidden="true">
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
        <rect x="3" y="4" width="12" height="12" rx="3" stroke="currentColor" strokeWidth="2.2" opacity="0.55" />
        <rect x="9" y="8" width="12" height="12" rx="3" fill="rgba(255,255,255,0.16)" stroke="currentColor" strokeWidth="2.2" />
        <path d="M12.5 14L14.5 16L18.2 12.3" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </span>
  );
}

function WorkbenchShell() {
  const { pushToast } = useToast();
  const initial = readHashState();

  const [authed, setAuthed] = useState<boolean | null>(null);
  const [password, setPassword] = useState("");
  const [loginLoading, setLoginLoading] = useState(false);
  const [loginError, setLoginError] = useState<string | null>(null);

  const [namespaces, setNamespaces] = useState<NamespaceItem[]>([]);
  const [nsCode, setNsCode] = useState(initial.ns);
  const [activeTab, setActiveTab] = useState<NavKey>(initial.tab);
  const [jumpGroupId, setJumpGroupId] = useState<number | null>(initial.groupId);
  const [badges, setBadges] = useState({ pendingGroups: 0, openReviews: 0 });

  const [showCreateNs, setShowCreateNs] = useState(false);
  const [newNs, setNewNs] = useState({ code: "", name: "", preset_type: "stem", description: "" });
  const [nsErr, setNsErr] = useState<string | null>(null);

  async function refreshNamespaces() {
    const list = await api.listNamespaces();
    setNamespaces(list);
    if (list.length > 0 && !list.some((n) => n.code === nsCode)) {
      setNsCode(list[0].code);
    }
  }

  async function refreshBadges(ns: string) {
    try {
      const ov = await api.overview(ns);
      setBadges({
        pendingGroups: ov.summary.pending_groups_count,
        openReviews: ov.summary.open_review_tasks_count,
      });
    } catch {
      // ignore non-critical badge refresh errors
    }
  }

  useEffect(() => {
    api
      .me()
      .then(async () => {
        setAuthed(true);
        await refreshNamespaces();
      })
      .catch((e) => {
        if (e instanceof ApiError && e.status === 401) {
          setAuthed(false);
        } else {
          setAuthed(false);
        }
      });
  }, []);

  useEffect(() => {
    if (authed) {
      writeHashState(activeTab, nsCode, jumpGroupId);
      refreshBadges(nsCode);
    }
  }, [authed, activeTab, nsCode, jumpGroupId]);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setLoginError(null);
    setLoginLoading(true);
    try {
      await api.login(password);
      setAuthed(true);
      setPassword("");
      await refreshNamespaces();
      pushToast("已登录题库质量与查重工作台", { kind: "success" });
    } catch (err) {
      setLoginError(err instanceof Error ? err.message : "密码错误或登录失败");
    } finally {
      setLoginLoading(false);
    }
  }

  async function handleCreateNamespace(e: React.FormEvent) {
    e.preventDefault();
    setNsErr(null);
    try {
      const created = await api.createNamespace(newNs);
      setShowCreateNs(false);
      setNewNs({ code: "", name: "", preset_type: "stem", description: "" });
      await refreshNamespaces();
      setNsCode(created.code);
      pushToast(`已创建题库组「${created.name}」并自动套用学科预设`, { kind: "success" });
    } catch (err) {
      setNsErr(err instanceof Error ? err.message : String(err));
    }
  }

  if (authed === null) {
    return (
      <div className="login-shell">
        <div className="muted">正在连接 Question Dedup Lite 工作台...</div>
      </div>
    );
  }

  if (!authed) {
    return (
      <div className="login-shell">
        <form className="login-card" onSubmit={handleLogin}>
          <div className="login-brand">
            <BrandLogo />
            <div>
              <div style={{ fontSize: 18, fontWeight: 800, letterSpacing: "-0.02em" }}>
                Question Dedup Lite
              </div>
              <div className="muted">题库质量与实时查重工作台</div>
            </div>
          </div>

          <label className="field-label">管理员密码</label>
          <input
            type="password"
            className="input"
            autoFocus
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="请输入管理员密码"
          />
          {loginError && (
            <div className="alert-err" style={{ marginTop: 12 }}>
              {loginError}
            </div>
          )}
          <button
            type="submit"
            className="btn btn-primary"
            disabled={loginLoading || !password}
            style={{ width: "100%", marginTop: 16, padding: "10px 14px" }}
          >
            {loginLoading ? "正在验证..." : "登录工作台"}
          </button>
          <div className="muted" style={{ marginTop: 14, textAlign: "center" }}>
            Lite · 数据存储在本机
          </div>
        </form>
      </div>
    );
  }

  const currentNsObj = namespaces.find((n) => n.code === nsCode) ?? null;

  const primaryNav: Array<{ key: NavKey; label: string; icon: typeof Activity; count?: number }> = [
    { key: "overview", label: "总览看板", icon: Activity },
    { key: "check", label: "实时查重 / 变式", icon: Search },
    { key: "batch", label: "批量查重与导入", icon: FileSpreadsheet },
  ];

  const reviewNav: Array<{ key: NavKey; label: string; icon: typeof Activity; count?: number }> = [
    { key: "groups", label: "题组审核工作台", icon: Layers, count: badges.pendingGroups },
    { key: "reviews", label: "疑似复核队列", icon: GitCompare, count: badges.openReviews },
    { key: "questions", label: "题库浏览与导出", icon: Database },
  ];

  return (
    <div className="app-layout">
      <aside className="sidebar">
        <div className="brand">
          <BrandLogo />
          <div>
            <div className="brand-title">Question Dedup</div>
            <div className="brand-sub">本地题库查重</div>
          </div>
        </div>

        <nav className="nav-list">
          <div className="nav-section-label">本地查重</div>
          {primaryNav.map(({ key, label, icon: Icon }) => (
            <button
              key={key}
              className={`nav-item ${activeTab === key ? "active" : ""}`}
              onClick={() => setActiveTab(key)}
            >
              <Icon size={16} />
              <span>{label}</span>
            </button>
          ))}

          <div className="nav-section-label" style={{ marginTop: 10 }}>
            题库策展与复核
          </div>
          {reviewNav.map(({ key, label, icon: Icon, count }) => (
            <button
              key={key}
              className={`nav-item ${activeTab === key ? "active" : ""}`}
              onClick={() => setActiveTab(key)}
            >
              <Icon size={16} />
              <span>{label}</span>
              {count && count > 0 ? <span className="nav-badge tabular">{count}</span> : null}
            </button>
          ))}

          <div className="nav-section-label" style={{ marginTop: 10 }}>
            系统
          </div>
          <button
            className={`nav-item ${activeTab === "settings" ? "active" : ""}`}
            onClick={() => setActiveTab("settings")}
          >
            <Settings size={16} />
            <span>查重设置与 API</span>
          </button>
        </nav>

        <div className="sidebar-footer">
          <span className="mode-pill">
            <span className="mode-dot" />
            Lite 单机
          </span>
          <button
            className="btn btn-ghost btn-sm"
            title="退出登录"
            onClick={async () => {
              await api.logout();
              setAuthed(false);
            }}
          >
            <LogOut size={14} /> 退出
          </button>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="topbar-left">
            <div className="ns-picker">
              <span className="muted" style={{ fontWeight: 650 }}>
                学科题库
              </span>
              <select
                className="select"
                value={nsCode}
                onChange={(e) => {
                  setNsCode(e.target.value);
                  setJumpGroupId(null);
                }}
              >
                {namespaces.map((n) => (
                  <option key={n.code} value={n.code}>
                    {n.name} ({n.code})
                  </option>
                ))}
              </select>
            </div>
            <button className="btn btn-sm" onClick={() => setShowCreateNs(true)}>
              <Plus size={14} /> 新建学科组
            </button>
          </div>

          <div className="topbar-right">
            {currentNsObj && (
              <button
                className="btn btn-ghost btn-sm"
                title="前往调整当前学科阈值与护栏策略"
                onClick={() => setActiveTab("settings")}
              >
                <SlidersHorizontal size={13} />
                <span className="tabular">
                  明确 ≥ {(currentNsObj.config.confirmed_threshold * 100).toFixed(0)}% · 疑似 ≥{" "}
                  {(currentNsObj.config.suspected_threshold * 100).toFixed(0)}%
                </span>
              </button>
            )}
          </div>
        </header>

        <main className="content">
          {activeTab === "overview" && (
            <OverviewPage
              namespace={nsCode}
              onJumpToGroup={(gid) => {
                setJumpGroupId(gid);
                setActiveTab("groups");
              }}
              onNavigate={(t) => setActiveTab(t as NavKey)}
            />
          )}
          {activeTab === "check" && (
            <DedupCheckPage
              namespace={nsCode}
              onJumpToGroup={(gid) => {
                setJumpGroupId(gid);
                setActiveTab("groups");
              }}
            />
          )}
          {activeTab === "groups" && <GroupsPage namespace={nsCode} initialGroupId={jumpGroupId} />}
          {activeTab === "reviews" && <ReviewsPage namespace={nsCode} />}
          {activeTab === "batch" && <BatchPage namespace={nsCode} />}
          {activeTab === "questions" && (
            <QuestionsPage
              namespace={nsCode}
              onJumpToGroup={(gid) => {
                setJumpGroupId(gid);
                setActiveTab("groups");
              }}
            />
          )}
          {activeTab === "settings" && (
            <SettingsOpsPage
              currentNamespace={currentNsObj}
              onRefreshNamespaces={refreshNamespaces}
            />
          )}
        </main>
      </div>

      {showCreateNs && (
        <div className="modal-backdrop" onClick={() => setShowCreateNs(false)}>
          <form
            className="modal-card"
            onSubmit={handleCreateNamespace}
            onClick={(e) => e.stopPropagation()}
          >
            <h3 className="card-title" style={{ marginBottom: 4, fontSize: 16 }}>
              新建学科题库组
            </h3>
            <p className="muted" style={{ margin: "0 0 16px" }}>
              不同学科相互隔离，并自动套用对应的护栏与查重阈值预设。
            </p>
            <label className="field-label">题库组代码（英文小写，如 physics）</label>
            <input
              className="input"
              required
              placeholder="physics"
              value={newNs.code}
              onChange={(e) => setNewNs({ ...newNs, code: e.target.value })}
            />
            <label className="field-label" style={{ marginTop: 12 }}>
              显示名称（如 高中物理）
            </label>
            <input
              className="input"
              required
              placeholder="高中物理"
              value={newNs.name}
              onChange={(e) => setNewNs({ ...newNs, name: e.target.value })}
            />
            <label className="field-label" style={{ marginTop: 12 }}>
              学科参数预设
            </label>
            <select
              className="select"
              value={newNs.preset_type}
              onChange={(e) => setNewNs({ ...newNs, preset_type: e.target.value })}
            >
              <option value="stem">理科预设（开启数字 + 反义护栏，88% / 68%）</option>
              <option value="humanities">文科预设（关闭纯数字护栏，85% / 65%）</option>
              <option value="english">英语预设（适配英文整词分词，86% / 66%）</option>
            </select>
            {nsErr && (
              <div className="alert-err" style={{ marginTop: 12 }}>
                {nsErr}
              </div>
            )}
            <div className="row" style={{ marginTop: 18, justifyContent: "flex-end" }}>
              <button type="button" className="btn" onClick={() => setShowCreateNs(false)}>
                取消
              </button>
              <button type="submit" className="btn btn-primary">
                创建题库组
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}

export default function App() {
  return (
    <ToastProvider>
      <WorkbenchShell />
    </ToastProvider>
  );
}
