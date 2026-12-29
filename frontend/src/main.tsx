import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { Account } from "./Account";
import { ApiError, explain, requestJson } from "./api";
import { Backup } from "./Backup";
import { Login, type User } from "./Login";
import { Settings } from "./Settings";
import { Feedback, Workspace } from "./Workspace";
import "./styles.css";

const protectedPaths = ["/settings", "/settings/backup", "/settings/security"];

function App() {
  const navigate = useNavigate();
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
      return <Navigate to="/login" replace state={{ from: location.pathname }} />;
    }
    return <Login notice={notice} signedIn={(next) => {
      const from = location.state?.from;
      navigate(protectedPaths.includes(from) ? from : "/settings", { replace: true });
      setNotice("");
      setUser(next);
    }} />;
  }

  return (
    <Workspace username={user.username} logout={logout}>
      <Feedback error={operationError} />
      <Routes>
        <Route path="/settings" element={<Settings />} />
        <Route path="/settings/backup" element={<Backup signedOut={signOut} />} />
        <Route path="/settings/security" element={<Account signedOut={signOut} />} />
        <Route path="*" element={<Navigate to="/settings" replace />} />
      </Routes>
    </Workspace>
  );
}

const root = document.getElementById("root");
if (root) createRoot(root).render(<BrowserRouter><App /></BrowserRouter>);
