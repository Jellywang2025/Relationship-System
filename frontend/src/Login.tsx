import { ArrowRight, Eye, EyeOff, ShieldCheck } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { ApiError, explain, jsonBody, requestJson } from "./api";
import { Brand, Feedback } from "./Workspace";

export interface User {
  username: string;
}

export function Login({ signedIn, notice }: { signedIn: (user: User) => void; notice: string }) {
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [deadline, setDeadline] = useState(0);
  const [remaining, setRemaining] = useState(0);

  useEffect(() => {
    if (!deadline) return;
    function tick() {
      const seconds = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
      setRemaining(seconds);
      if (seconds === 0) setDeadline(0);
    }
    const clock = window.setInterval(tick, 1000);
    return () => window.clearInterval(clock);
  }, [deadline]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      const result = await requestJson<User>("/api/auth/login", jsonBody("POST", {
        username: form.get("username"),
        password: form.get("password"),
      }));
      signedIn(result);
    } catch (cause) {
      setError(explain(cause));
      if (cause instanceof ApiError && cause.retryAfter > 0) {
        setDeadline(Date.now() + cause.retryAfter * 1000);
        setRemaining(cause.retryAfter);
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login">
      <section className="login-cover" aria-label="脉络">
        <Brand light />
        <div className="cover-copy">
          <h1>公务员履历<br />时空关联知识库</h1>
          <span className="cover-rule" />
        </div>
        <div className="cover-art" aria-hidden="true">
          <span className="map-ring outer" /><span className="map-ring inner" />
          <span className="map-line line-one" /><span className="map-line line-two" />
          <span className="map-line line-three" />
          <i className="map-node node-one" /><i className="map-node node-two" />
          <i className="map-node node-three" /><i className="map-node node-four" />
        </div>
        <span className="cover-lock"><ShieldCheck size={18} aria-hidden="true" /> 私有工作空间</span>
      </section>
      <section className="login-pane">
        <form onSubmit={submit} className="login-form">
          <h2>登录脉络</h2>
          <p className="muted">使用管理员账号进入知识库。</p>
          <Feedback error={error} status={notice} />
          <label>管理员账号
            <input name="username" autoComplete="username" maxLength={128} required />
          </label>
          <label htmlFor="login-password">密码</label>
          <div className="password-control">
            <input id="login-password" name="password" type={showPassword ? "text" : "password"}
              autoComplete="current-password" maxLength={1024} required />
            <button type="button" aria-label={showPassword ? "隐藏密码" : "显示密码"}
              onClick={() => setShowPassword(!showPassword)}>
              {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
            </button>
          </div>
          <button className="button primary enter" type="submit" disabled={busy || remaining > 0}>
            {busy ? "正在登录…" : remaining > 0 ? `${Math.floor(remaining / 60)} 分 ${remaining % 60} 秒后重试` : "登录"}
            <ArrowRight size={19} aria-hidden="true" />
          </button>
        </form>
      </section>
    </main>
  );
}
