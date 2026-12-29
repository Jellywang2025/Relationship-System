import {
  Archive, ArrowRight, Building2, CircleUserRound, Clock3, DatabaseBackup, GitFork,
  KeyRound, LogOut, Search, Settings2, UsersRound,
} from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link, NavLink, useNavigate } from "react-router-dom";
import { type Items, type Person, useLoad } from "./recordUi";

const navigation = [
  { path: "/settings", label: "模型与采集", icon: Settings2 },
  { path: "/settings/backup", label: "备份与恢复", icon: DatabaseBackup },
  { path: "/settings/security", label: "账号安全", icon: KeyRound },
];
const library = [
  { path: "/", label: "人物检索", icon: UsersRound },
  { path: "/orgs", label: "机构树", icon: Building2 },
  { path: "/timeline", label: "时光机", icon: Clock3 },
];

export function Brand({ light = false }: { light?: boolean }) {
  return (
    <span className={light ? "brand brand-light" : "brand"}>
      <span className="brand-mark"><GitFork size={22} aria-hidden="true" /></span>
      <span>脉络</span>
    </span>
  );
}

function GlobalSearch() {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const search = query.trim() ? new URLSearchParams({ q: query.trim() }).toString() : "";
  const suggestions = useLoad<Items<Person>>(open && search ? "/api/search?" + search : null, 175);
  return <div className="global-search" onFocus={() => setOpen(true)} onBlur={(event) => {
    if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
  }} onKeyDown={(event) => { if (event.key === "Escape") setOpen(false); }}>
    <form role="search" onSubmit={(event) => {
      event.preventDefault();
      setOpen(false);
      navigate({ pathname: "/", search });
    }}>
      <input type="search" name="q" placeholder="全局搜索" aria-label="全局搜索" maxLength={256}
        value={query} onChange={(event) => { setQuery(event.target.value); setOpen(true); }} />
      <button type="submit" aria-label="搜索"><Search size={18} aria-hidden="true" /></button>
    </form>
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
  return (
    <div className="workspace">
      <a className="skip-link" href="#main">跳到主要内容</a>
      <header className="topbar">
        <Link to="/" aria-label="脉络 · 首页"><Brand light /></Link>
        <GlobalSearch />
        <div className="account">
          <span className="account-name" title={username}>
            <CircleUserRound size={18} aria-hidden="true" /><span>{username}</span>
          </span>
          <button className="logout" onClick={logout}>
            <LogOut size={17} aria-hidden="true" /> 退出登录
          </button>
        </div>
      </header>
      <div className="workspace-body">
        <aside className="sidebar">
          <nav className="library-navigation" aria-label="知识库">
            {library.map(({ path, label, icon: Icon }) => (
              <NavLink key={path} to={path} end>
                <Icon size={19} aria-hidden="true" /><span>{label}</span>
                <ArrowRight size={15} className="nav-arrow" aria-hidden="true" />
              </NavLink>
            ))}
          </nav>
          <div className="sidebar-title"><Archive size={17} aria-hidden="true" /> 系统设置</div>
          <nav aria-label="系统设置">
            {navigation.map(({ path, label, icon: Icon }) => (
              <NavLink key={path} to={path} end>
                <Icon size={19} aria-hidden="true" />
                <span>{label}</span>
                <ArrowRight size={15} className="nav-arrow" aria-hidden="true" />
              </NavLink>
            ))}
          </nav>
        </aside>
        <main id="main" className="content" tabIndex={-1}>
          {children}
        </main>
      </div>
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
