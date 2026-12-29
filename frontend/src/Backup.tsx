import { Download, FileUp, ShieldAlert } from "lucide-react";
import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { explain, request, requestJson } from "./api";
import { Feedback, PageTitle } from "./Workspace";

export function Backup({ signedOut, compact = false }: { signedOut: (notice: string) => void; compact?: boolean }) {
  const [file, setFile] = useState<File | null>(null);
  const [validated, setValidated] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);

  async function perform(action: "export" | "validate" | "restore") {
    setBusy(action);
    setError("");
    setStatus("");
    try {
      if (action === "export") {
        const response = await request("/api/backup");
        const objectUrl = URL.createObjectURL(await response.blob());
        try {
          const link = document.createElement("a");
          link.href = objectUrl;
          link.download = /filename="?(relationship-[0-9-]+\.sqlite)/.exec(
            response.headers.get("Content-Disposition") ?? "",
          )?.[1] ?? "relationship.sqlite";
          document.body.append(link);
          link.click();
          link.remove();
        } finally {
          window.setTimeout(() => URL.revokeObjectURL(objectUrl), 30_000);
        }
        setStatus("备份已下载");
      } else if (file) {
        const body = new FormData();
        body.set("file", file);
        if (action === "restore") body.set("confirm", "true");
        await requestJson(`/api/backup/${action}`, { method: "POST", body });
        if (action === "restore") signedOut("数据库已恢复，请使用备份中的账号和密码登录。");
        else {
          setValidated(true);
          setStatus("文件校验通过，可以恢复。");
        }
      }
    } catch (cause) {
      setError(explain(cause));
      if (action !== "export") setValidated(false);
    } finally {
      setBusy("");
    }
  }

  const exportButton = <button type="button" className="button primary" disabled={Boolean(busy)}
    onClick={() => void perform("export")}>
    <Download size={17} aria-hidden="true" /> {busy === "export" ? "正在导出…" : "下载备份"}
  </button>;
  const protection = <aside className="notice">
    <ShieldAlert size={19} aria-hidden="true" />
    <p>备份含明文私有资料和加密存储的凭据。请妥善保管备份文件，并单独保存主密钥。</p>
  </aside>;
  if (compact) return <div className="stack backup-summary">
    <h3>私有数据备份与恢复</h3>
    {protection}
    <div className="backup-actions">
      {exportButton}
      <Link className="button secondary" to="/settings/backup"><FileUp size={17} aria-hidden="true" /> 备份与恢复</Link>
    </div>
    <Feedback error={error} status={status} />
  </div>;
  return (
    <>
      <PageTitle title="备份与恢复" description="导出当前知识库，或从已校验的备份恢复。" />
      <div className="stack">
        {protection}
        <div className="backup-page">
        <section className="panel section-panel">
          <h2><Download size={19} aria-hidden="true" /> 导出全库</h2>
          <p className="muted">将当前知识库下载为一个 SQLite 文件。</p>
          <div className="panel-actions">
            {exportButton}
          </div>
        </section>
        <section className="panel section-panel">
          <h2><FileUp size={19} aria-hidden="true" /> 从备份恢复</h2>
          <p className="muted">选择最大 256 MiB 的 SQLite 备份。校验过程不会修改当前数据库。</p>
          <label className="upload">备份文件
            <input type="file" accept=".sqlite,.sqlite3,application/vnd.sqlite3" disabled={Boolean(busy)}
              onChange={(event) => {
                setFile(event.target.files?.[0] ?? null);
                setValidated(false);
                setError("");
                setStatus("");
              }} />
          </label>
          <div className="panel-actions">
            <button className="button secondary" disabled={!file || Boolean(busy)}
              onClick={() => void perform("validate")}>
              {busy === "validate" ? "正在校验…" : "校验备份"}
            </button>
            <button className="button danger" disabled={!validated || Boolean(busy)} onClick={() => {
              if (dialog.current) {
                dialog.current.returnValue = "";
                dialog.current.showModal();
              }
            }}>
              {busy === "restore" ? "正在恢复…" : "恢复数据库"}
            </button>
          </div>
          <Feedback error={error} status={status} />
        </section>
        </div>
      </div>
      <dialog ref={dialog} onClose={(event) => {
        if (event.currentTarget.returnValue === "restore") void perform("restore");
      }} aria-labelledby="restore-title">
        <h2 id="restore-title">用备份覆盖当前数据库？</h2>
        <p>恢复后，当前数据库会被替换，所有设备将退出登录。</p>
        <form method="dialog" className="panel-actions">
          <button className="button secondary" type="submit" value="cancel" autoFocus>先不恢复</button>
          <button className="button danger" type="submit" value="restore">确认覆盖</button>
        </form>
      </dialog>
    </>
  );
}
