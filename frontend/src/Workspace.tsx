import {
  Archive, ArrowRight, Building2, CircleUserRound, Clock3, DatabaseBackup, GitFork,
  KeyRound, LogOut, Search, Settings2, UsersRound,
} from "lucide-react";
import type { ReactNode } from "react";
import { Link, NavLink, useNavigate } from "react-router-dom";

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

export function Workspace({
  username, logout, children,
}: {
  username: string;
  logout: () => void;
  children: ReactNode;
}) {
  const navigate = useNavigate();
  return (
    <div className="workspace">
      <a className="skip-link" href="#main">跳到主要内容</a>
      <header className="topbar">
        <Link to="/" aria-label="脉络 · 首页"><Brand light /></Link>
        <form role="search" className="global-search" onSubmit={(event) => {
          event.preventDefault();
          const q = String(new FormData(event.currentTarget).get("q") ?? "").trim();
          navigate(q ? { pathname: "/", search: new URLSearchParams({ q }).toString() } : "/");
        }}>
          <input type="search" name="q" placeholder="全局搜索" aria-label="全局搜索" maxLength={256} />
          <button type="submit" aria-label="搜索"><Search size={18} aria-hidden="true" /></button>
        </form>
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
