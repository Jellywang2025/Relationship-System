import {
  Archive, ArrowRight, CircleUserRound, DatabaseBackup, GitFork, KeyRound, LogOut, Settings2,
} from "lucide-react";
import type { ReactNode } from "react";
import { Link, NavLink } from "react-router-dom";

const navigation = [
  { path: "/settings", label: "模型与采集", icon: Settings2 },
  { path: "/settings/backup", label: "备份与恢复", icon: DatabaseBackup },
  { path: "/settings/security", label: "账号安全", icon: KeyRound },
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
  return (
    <div className="workspace">
      <a className="skip-link" href="#main">跳到主要内容</a>
      <header className="topbar">
        <Link to="/settings" aria-label="脉络 · 系统设置"><Brand light /></Link>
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
