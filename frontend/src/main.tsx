import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { Account } from "./Account";
import { ApiError, explain, requestJson } from "./api";
import { Backup } from "./Backup";
import { Login, type User } from "./Login";
import { Settings } from "./Settings";
import { Organizations } from "./Organizations";
import { OfficialPage, People } from "./People";
import { Timeline } from "./Timeline";
import { GraphPage } from "./GraphPage";
import { Ingestion } from "./Ingestion";
import { Feedback, Workspace } from "./Workspace";
import "@fontsource/jetbrains-mono/latin-400.css";
import "@fontsource/jetbrains-mono/latin-700.css";
import "./styles.css";
import "./exploration.css";

const protectedPaths = ["/", "/officials", "/orgs", "/timeline", "/graph", "/ingestion", "/settings", "/settings/backup", "/settings/security"];

function App() {
  const location = useLocation();
  const [user, setUser] = useState<User | null | undefined>();
  const [loadError, setLoadError] = useState("");
  const [notice, setNotice] = useState("");
  const [operationError, setOperationError] = useState("");

  function signOut(nextNotice = "") {
    setUser(null);
    setOperationError("");
    setNotice(nextNotice);
  }

  async function loadSession() {
    setLoadError("");
    try {
      setUser(await requestJson<User>("/api/auth/me"));
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) setUser(null);
      else setLoadError(explain(error));
    }
  }

  useEffect(() => {
    void loadSession();
    const expire = () => signOut();
    window.addEventListener("session-expired", expire);
    return () => window.removeEventListener("session-expired", expire);
  }, []);

  async function logout() {
    try {
      await requestJson("/api/auth/logout", { method: "POST" });
      signOut();
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 401)) setOperationError(explain(error));
    }
  }

  if (user === undefined) {
    return <main className="loading">
      {loadError ? <>
        <Feedback error={loadError} />
        <button className="button secondary" onClick={loadSession}>重新连接</button>
      </> : <p role="status">正在连接知识库…</p>}
    </main>;
  }
  if (!user) {
    if (location.pathname !== "/login") {
      return <Navigate to="/login" replace state={{ from: location.pathname, search: location.search }} />;
    }
    return <Login notice={notice} signedIn={(next) => {
      setNotice("");
      setUser(next);
    }} />;
  }

  const from: unknown = location.state?.from;
  const search: unknown = location.state?.search;
  const destination = typeof from === "string" &&
    (protectedPaths.includes(from) || /^\/officials\/[a-f\d-]{36}$/u.test(from)) ? from : "/";
  return (
    <Workspace username={user.username} logout={logout}>
      <Feedback error={operationError} />
      <Routes>
        <Route path="/" element={<People />} />
        <Route path="/officials" element={<People archive />} />
        <Route path="/officials/:id" element={<OfficialPage />} />
        <Route path="/orgs" element={<Organizations />} />
        <Route path="/timeline" element={<Timeline />} />
        <Route path="/graph" element={<GraphPage />} />
        <Route path="/ingestion" element={<Ingestion key={location.search} />} />
        <Route path="/settings" element={<Settings username={user.username} signedOut={signOut} />} />
        <Route path="/settings/backup" element={<Backup signedOut={signOut} />} />
        <Route path="/settings/security" element={<Account signedOut={signOut} />} />
        <Route path="/login" element={<Navigate
          to={{ pathname: destination, search: typeof search === "string" ? search : "" }} replace
        />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Workspace>
  );
}

const root = document.getElementById("root");
if (root) createRoot(root).render(<BrowserRouter><App /></BrowserRouter>);
