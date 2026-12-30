import {
  Building2, ChartNoAxesCombined, ClipboardCheck, GitFork, LayoutGrid, LogOut, Menu, Network, Plus, Search, Settings,
  Shield, ShieldCheck, UserRoundSearch,
} from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { ImeForm, ImeInput, isImeKey } from "./ime";
import { type Items, type Person, useLoad } from "./recordUi";

const library = [
  { path: "/", label: "总览与搜索", icon: LayoutGrid },
  { path: "/officials", label: "官员档案库", icon: UserRoundSearch },
  { path: "/ingestion", label: "线索核查", icon: ClipboardCheck },
  { path: "/graph", label: "关系图谱", icon: Network },
  { path: "/timeline", label: "时光机", icon: ChartNoAxesCombined },
  { path: "/orgs", label: "机构树治理", icon: Building2 },
  { path: "/settings", label: "系统设置", icon: Settings },
];

export function Brand() {
  return (
    <span className="brand">
      <span className="brand-mark"><GitFork size={22} aria-hidden="true" /></span>
      <span><strong>脉络</strong><small>政务履历研究台</small></span>
    </span>
  );
}

type SearchControls = {
  query: string;
  change: (value: string) => void;
  submit: () => void;
  result: { data?: Items<Person>; busy: boolean; error?: string };
};

export function GlobalSearch({ controls }: { controls?: SearchControls }) {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const query = controls?.query ?? draft;
  const search = query.trim() ? new URLSearchParams({ q: query.trim() }).toString() : "";
  const directSearch = useLoad<Items<Person>>(!controls && open && search ? "/api/search?" + search : null, 175);
  const suggestions = controls?.result ?? directSearch;
  return <div className="global-search" onFocus={() => setOpen(true)} onBlur={(event) => {
    if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
  }} onKeyDown={(event) => { if (event.key === "Escape" && !isImeKey(event.nativeEvent)) setOpen(false); }}>
    <ImeForm role="search" onSubmit={(event) => {
      event.preventDefault();
      setOpen(false);
      if (controls) controls.submit();
      else navigate({ pathname: "/", search });
    }}>
      <ImeInput type="search" name="q" aria-label="全局搜索"
        placeholder={controls ? "搜索姓名、曾用名、机构、职务、标签或笔记…" : "搜索人物、机构或笔记…"}
        maxLength={256} value={query} onValueChange={(value) => {
          (controls?.change ?? setDraft)(value);
          setOpen(true);
        }} />
      <button type="submit" aria-label="搜索"><Search size={18} aria-hidden="true" /></button>
    </ImeForm>
    {open && search && (suggestions.busy || suggestions.error || suggestions.data) &&
      <section className="global-search-results" aria-label="全局搜索结果">
        {suggestions.busy && <p role="status">正在搜索…</p>}
        {suggestions.error && <Feedback error={suggestions.error} />}
        {suggestions.data?.items.length === 0 && <p>没有符合条件的人物。</p>}
        {suggestions.data?.items.slice(0, 5).map((person) => <Link to={`/officials/${person.id}`}
          key={person.id} onClick={() => setOpen(false)}>
          {person.name}{person.current_title && <small>{person.current_title}</small>}
        </Link>)}
      </section>}
  </div>;
}

export function Workspace({
  username, logout, children,
}: {
  username: string;
  logout: () => void;
  children: ReactNode;
}) {
  const { pathname } = useLocation();
  const compact = pathname.startsWith("/officials/");
  const [mobileOpen, setMobileOpen] = useState(false);
  const encrypted = window.location.protocol === "https:";
  const local = ["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname);
  const ConnectionIcon = encrypted ? ShieldCheck : Shield;
  return (
    <div className="workspace" data-profile={compact}>
      <a className="skip-link" href="#main">跳到主要内容</a>
      <header className="mobile-header">
        <Link to="/" aria-label="脉络 · 首页"><Brand /></Link>
        <button type="button" className="button secondary" aria-controls="main-nav" aria-expanded={mobileOpen}
          onClick={() => setMobileOpen(!mobileOpen)}><Menu size={18} aria-hidden="true" /> 菜单</button>
      </header>
      <aside id="main-nav" className="sidebar" data-open={mobileOpen} aria-label="主导航">
          <Link to="/" className="sidebar-brand" aria-label="脉络 · 首页"><Brand /></Link>
          <nav className="library-navigation" aria-label="知识库">
            {library.map(({ path, label, icon: Icon }) => (
              <NavLink key={path} to={path} end={path === "/"} onClick={() => setMobileOpen(false)}>
                <Icon size={19} aria-hidden="true" /><span>{label}</span>
              </NavLink>
            ))}
          </nav>
          <div className="sidebar-footer">
            <div className="connection" title={username}>
              <ConnectionIcon size={18} className={encrypted ? "confirmed" : ""} aria-hidden="true" />
              <span><strong>{username}</strong><small>{encrypted ? "HTTPS 加密连接" : local ? "本机 HTTP 连接" : "HTTP 未加密连接"}</small></span>
            </div>
            <button className="logout" type="button" onClick={logout} aria-label="退出登录" title="退出登录">
              <LogOut size={18} aria-hidden="true" />
            </button>
          </div>
      </aside>
      <main id="main" className="content" tabIndex={-1}>
        {pathname !== "/" && pathname !== "/officials" && pathname !== "/ingestion" &&
          <div className="workspace-search">
            {compact && <button type="button" className="button secondary mobile-menu" aria-label="菜单" aria-controls="main-nav"
              aria-expanded={mobileOpen} onClick={() => setMobileOpen(!mobileOpen)}><Menu size={19} aria-hidden="true" /></button>}
            <GlobalSearch key={pathname} />
            {compact && <Link className="button secondary mobile-paste" to="/ingestion?mode=paste">
              <Plus size={16} aria-hidden="true" /> 粘贴
            </Link>}
          </div>}
        {children}
      </main>
    </div>
  );
}

export function PageTitle({ title, description }: { title: string; description: string }) {
  return <header className="page-title"><h1>{title}</h1><p>{description}</p></header>;
}

export function Feedback({ error, status }: { error?: string; status?: string }) {
  if (error) return <p className="feedback error" role="alert">{error}</p>;
  if (status) return <p className="feedback success" role="status">{status}</p>;
  return null;
}
