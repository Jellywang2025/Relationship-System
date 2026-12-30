import { BrainCircuit, RotateCcw, Save, ShieldCheck, Waypoints } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, explain, jsonBody, requestJson } from "./api";
import { Backup } from "./Backup";
import { ImeForm, ImeInput, ImeTextarea } from "./ime";
import { Feedback, PageTitle } from "./Workspace";

type SecretName = "llm_api_key" | "proxy_username" | "proxy_password";

interface SettingsData {
  llm_base_url: string;
  llm_model: string;
  llm_timeout_seconds: number;
  llm_api_key: string | null;
  proxy_enabled: boolean;
  proxy_url: string;
  proxy_username: string | null;
  proxy_password: string | null;
  extraction_prompt: string;
  rank_reference: string;
  llm_credentials_need_update: boolean;
  proxy_credentials_need_update: boolean;
}

interface Probe {
  ok: boolean;
  latency_ms: number;
  detail: string;
}

type Field = Exclude<keyof SettingsData, SecretName>;

export function Settings({ username, signedOut }: { username: string; signedOut: (notice: string) => void }) {
  const [saved, setSaved] = useState<SettingsData | null>(null);
  const [draft, setDraft] = useState<Partial<SettingsData>>({});
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [conflict, setConflict] = useState(false);

  async function load() {
    setError("");
    setBusy("load");
    try {
      setSaved(await requestJson<SettingsData>("/api/settings"));
      setDraft({});
      setConflict(false);
    } catch (cause) {
      setError(explain(cause));
    } finally {
      setBusy("");
    }
  }

  useEffect(() => { void load(); }, []);

  if (!saved) {
    return (
      <>
        <PageTitle title="系统设置" description="模型与采集、账号安全及全库备份。" />
        <Feedback error={error} />
        {error ? <button className="button secondary" onClick={load}>重新加载</button>
          : <p role="status">正在读取设置…</p>}
      </>
    );
  }

  const current = saved;
  const changed = Object.keys(draft).length > 0;

  function update<K extends keyof SettingsData>(key: K, value: SettingsData[K]) {
    setDraft((previous) => {
      const next = { ...previous };
      if (current[key] === value) delete next[key];
      else next[key] = value;
      return next;
    });
    setStatus("");
    setError("");
  }

  function value<K extends Field>(key: K): SettingsData[K] {
    return draft[key] ?? current[key];
  }

  function secret(name: SecretName, label: string) {
    const configured = current[name] !== null;
    const removing = draft[name] === null;
    return (
      <div className="secret-field">
        <label htmlFor={name}>{label}</label>
        <div className="secret-row">
          <ImeInput id={name} type="password" autoComplete="off" maxLength={1024} value={draft[name] ?? ""}
            placeholder={removing ? "保存后清除" : configured ? "已保存" : "未配置"}
            onValueChange={(text) => {
              if (text) update(name, text);
              else setDraft((previous) => {
                const next = { ...previous };
                delete next[name];
                return next;
              });
            }} />
          {(configured || removing || draft[name]) && (
            <button className="button subtle" type="button"
              onClick={() => removing ? update(name, current[name]) : update(name, null)}>
              {removing ? "撤销" : "清除"}
            </button>
          )}
        </div>
      </div>
    );
  }

  async function operate(action: string) {
    setBusy(action);
    setError("");
    setStatus("");
    try {
      if (action === "save" || action === "reset-defaults") {
        const expectedAddresses: Partial<Pick<SettingsData, "llm_base_url" | "proxy_url">> = {};
        if (draft.llm_api_key !== undefined || draft.llm_base_url !== undefined) {
          expectedAddresses.llm_base_url = current.llm_base_url;
        }
        if (draft.proxy_username !== undefined || draft.proxy_password !== undefined || draft.proxy_url !== undefined) {
          expectedAddresses.proxy_url = current.proxy_url;
        }
        const options = action === "save"
          ? jsonBody("PATCH", { ...draft, expected_addresses: expectedAddresses })
          : { method: "POST" };
        const path = action === "save" ? "/api/settings" : "/api/settings/reset-defaults";
        setSaved(await requestJson<SettingsData>(path, options));
        setDraft({});
        setStatus(action === "save" ? "设置已保存" : "已恢复默认抽取指令和定级参考");
      } else {
        const result = await requestJson<Probe>(`/api/settings/${action}`, { method: "POST" });
        const message = `${result.detail}（${result.latency_ms} 毫秒）`;
        if (result.ok) setStatus(message);
        else setError(message);
      }
    } catch (cause) {
      setError(explain(cause));
      if (cause instanceof ApiError && cause.status === 409) setConflict(true);
    } finally {
      setBusy("");
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (changed && !conflict) void operate("save");
  }

  return (
    <>
      <PageTitle title="系统设置" description="管理履历解析模型、维基百科代理、账号安全及全库备份。" />
      <ImeForm onSubmit={submit} className="settings-layout">
        <section className="panel settings-card stack" aria-labelledby="model-heading">
          <h2 id="model-heading"><BrainCircuit size={20} aria-hidden="true" /> 履历解析模型</h2>
          <fieldset disabled={Boolean(busy) || conflict} className="settings-fields stack" aria-label="模型接口">
          {current.llm_credentials_need_update && (
            <Feedback error="模型地址已变更，请重填或清除已保存的 API Key。" />
          )}
          <div className="form-grid">
            <label className="whole">API Base URL
              <ImeInput type="url" value={value("llm_base_url")} placeholder="https://api.example.com/v1"
                maxLength={1024} onValueChange={(text) => update("llm_base_url", text)} />
            </label>
            <div className="whole">{secret("llm_api_key", "API Key")}</div>
            <label>模型名称
              <ImeInput value={value("llm_model")} maxLength={1024}
                onValueChange={(text) => update("llm_model", text)} />
            </label>
            <label>超时（秒）
              <input type="number" min={1} max={120} required value={value("llm_timeout_seconds")}
                onChange={(event) => update("llm_timeout_seconds", event.target.valueAsNumber)} />
            </label>
          </div>
          <div className="panel-actions">
            <button type="button" className="button secondary" disabled={changed}
              onClick={() => void operate("test-llm")}>
              {busy === "test-llm" ? "正在测试…" : "测试模型连通性"}
            </button>
          </div>
          <details open className="template-panel" onInvalid={(event) => { event.currentTarget.open = true; }}>
            <summary>抽取指令与定级参考</summary>
            <div className="form-grid">
              <label className="whole">抽取指令
                <ImeTextarea rows={5} maxLength={64000} required value={value("extraction_prompt")}
                  onValueChange={(text) => update("extraction_prompt", text)} />
              </label>
              <label className="whole">行政级别参考
                <ImeTextarea className="rank-template" rows={5} maxLength={64000} value={value("rank_reference")}
                  onValueChange={(text) => update("rank_reference", text)} />
              </label>
            </div>
            <div className="panel-actions">
              <button className="button subtle" type="button" disabled={changed}
                onClick={() => void operate("reset-defaults")}>
                <RotateCcw size={17} aria-hidden="true" /> 恢复默认
              </button>
            </div>
          </details>
          </fieldset>
        </section>
        <div className="stack">
        <section className="panel settings-card stack" aria-labelledby="proxy-heading">
          <h2 id="proxy-heading"><Waypoints size={20} aria-hidden="true" /> 采集源策略与网络代理</h2>
          <fieldset disabled={Boolean(busy) || conflict} className="settings-fields stack" aria-label="维基百科代理">
          <div className="proxy-scope">
            <span className="badge rank-badge">维基百科</span>
            <span className="confirmed"><ShieldCheck size={17} aria-hidden="true" /> 禁止访问政府官网域名</span>
          </div>
          <label className="check-row">
            <input type="checkbox" checked={value("proxy_enabled")}
              onChange={(event) => update("proxy_enabled", event.target.checked)} />
            启用维基百科代理
          </label>
          <p className="muted">支持 HTTP 和 SOCKS5，仅用于维基百科连接。</p>
          {value("proxy_enabled") && current.proxy_credentials_need_update && (
            <Feedback error="代理地址已变更，请重填或清除已保存的代理账号和密码。" />
          )}
          {value("proxy_enabled") && (
            <div className="form-grid">
              <label className="whole">代理地址
                <ImeInput type="url" placeholder="socks5://proxy.example.com:1080" value={value("proxy_url")}
                  required maxLength={1024} onValueChange={(text) => update("proxy_url", text)} />
              </label>
              {secret("proxy_username", "代理账号")}
              {secret("proxy_password", "代理密码")}
            </div>
          )}
          <div className="panel-actions">
            <button className="button secondary" type="button" disabled={changed}
              onClick={() => void operate("test-wikipedia")}>
              {busy === "test-wikipedia" ? "正在测试…" : "测试维基百科连通性"}
            </button>
          </div>
          </fieldset>
        </section>
        <section className="panel settings-card stack" aria-labelledby="security-heading">
          <h2 id="security-heading"><ShieldCheck size={20} aria-hidden="true" /> 账号安全与全库备份</h2>
          <dl className="facts security-facts">
            <div><dt>管理员账号</dt><dd>{username}</dd></div>
            <div><dt>登录保护</dt><dd><span className="numeric">5</span> 次失败锁定 <span className="numeric">15</span> 分钟</dd></div>
          </dl>
          <div><Link className="button secondary" to="/settings/security">账号安全</Link></div>
          <Backup signedOut={signedOut} compact />
        </section>
        </div>
        <div className="save-bar">
          <div className="save-message">
            <Feedback error={error} status={status} />
            {changed && !error && !status && <p className="muted">有未保存的更改</p>}
          </div>
          {conflict && (
            <button className="button secondary" type="button" disabled={Boolean(busy)} onClick={load}>
              刷新设置
            </button>
          )}
          <button className="button primary" type="submit" disabled={!changed || Boolean(busy) || conflict}>
            <Save size={17} aria-hidden="true" /> {busy === "save" ? "正在保存…" : "保存设置"}
          </button>
        </div>
      </ImeForm>
    </>
  );
}
