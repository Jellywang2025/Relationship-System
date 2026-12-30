import { KeyRound } from "lucide-react";
import { type FormEvent, useState } from "react";
import { explain, jsonBody, requestJson } from "./api";
import { Feedback, PageTitle } from "./Workspace";
import { ImeForm } from "./ime";

export function Account({ signedOut }: { signedOut: (notice: string) => void }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    if (values.get("new_password") !== values.get("confirm_password")) {
      setError("两次输入的新密码不一致");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await requestJson("/api/auth/password", jsonBody("POST", {
        current_password: values.get("current_password"),
        new_password: values.get("new_password"),
      }));
      signedOut("密码已更新，请使用新密码登录。");
    } catch (cause) {
      setError(explain(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageTitle title="账号安全" description="更改用于登录私有知识库的管理员密码。" />
      <ImeForm className="stack account-form" onSubmit={submit}>
        <fieldset className="panel" disabled={busy}>
          <legend><span><KeyRound size={19} aria-hidden="true" /> 修改密码</span></legend>
          <p className="muted section-intro">新密码至少 12 个字符。修改后需要在所有设备上重新登录。</p>
          <div className="form-grid">
            <label className="whole">当前密码
              <input type="password" name="current_password" autoComplete="current-password"
                required maxLength={1024} />
            </label>
            <label>新密码
              <input type="password" name="new_password" autoComplete="new-password"
                required minLength={12} maxLength={1024} />
            </label>
            <label>确认新密码
              <input type="password" name="confirm_password" autoComplete="new-password"
                required minLength={12} maxLength={1024} />
            </label>
          </div>
          <Feedback error={error} />
          <div className="panel-actions">
            <button className="button primary" type="submit">{busy ? "正在修改…" : "更新密码"}</button>
          </div>
        </fieldset>
      </ImeForm>
    </>
  );
}
