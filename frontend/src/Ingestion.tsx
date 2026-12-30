import { ClipboardCheck, ExternalLink, Plus } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { explain, jsonBody, requestJson } from "./api";
import { IngestionReview } from "./IngestionReview";
import { ImeForm, ImeTextarea } from "./ime";
import {
  active, ingestion, sourceTypes, statuses, taskName, taskPath, type Detail, type Task,
  type TaskList,
} from "./ingestionApi";
import { Feedback } from "./Workspace";
import { Loading, useLoad, type Items } from "./recordUi";
import type { Edge } from "./relationship";
import "./ingestion.css";

type Mode = "single" | "batch" | "paste";
type BatchResult = { id: string; items: Task[] };
type BatchEntry = { input_name: string; input_hint: string | null };
type TaskSelection = { id: string; manual?: true };
const modes: Record<Mode, string> = {
  single: "单人姓名采集", batch: "批量名单建库", paste: "直接粘贴文本 / 上传文件",
};
const inputModes = Object.entries(modes) as [Mode, string][];

function SourceReference({ url, title }: { url: string; title: string }) {
  return <a className="ingest-source-link" href={url} target="_blank" rel="noreferrer">
    {title} <ExternalLink size={14} aria-hidden="true" />
  </a>;
}

function Entry({
  mode, add, error, busy, official,
}: { mode: Mode; add: (task: Task) => void; error: (message: string) => void; busy: boolean; official?: string }) {
  const [pending, setPending] = useState(false);
  const [names, setNames] = useState("");
  const [batch, setBatch] = useState<BatchEntry[]>();
  const [upload, setUpload] = useState(false);
  const [urlMode, setUrlMode] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const value = (key: string) => String(form.get(key) ?? "").trim() || undefined;
    error("");
    setPending(true);
    try {
      if (mode === "batch") {
        if (!batch) {
          const result = await requestJson<{ items: BatchEntry[] }>(
            ingestion + "/batches/preview", jsonBody("POST", { names }),
          );
          setBatch(result.items);
        } else {
          const result = await requestJson<BatchResult>(ingestion + "/batches", jsonBody("POST", { names }));
          add(result.items[0]);
        }
      } else if (mode === "paste" && upload) {
        if (official) form.set("official_id", official);
        for (const key of ["source_url", "source_note"]) {
          if (!value(key)) form.delete(key);
        }
        add(await requestJson<Task>(ingestion + "/tasks/upload", { method: "POST", body: form }));
      } else {
        const body = mode === "single" ? urlMode ? { url: value("url") } :
          { input_name: value("name"), input_hint: value("hint") } : {
            input_raw_text: form.get("raw"), source_url: value("source_url"), source_note: value("source_note"),
            official_id: official,
          };
        add(await requestJson<Task>(ingestion + "/tasks", jsonBody("POST", body)));
      }
    } catch (failure) {
      error(explain(failure));
    } finally {
      setPending(false);
    }
  }

  return <ImeForm className="ingest-entry" onSubmit={submit}>
    {mode === "single" && <>
      <label className="ingest-check"><input type="checkbox" checked={urlMode}
        onChange={(event) => setUrlMode(event.target.checked)} />使用百科词条链接</label>
      {urlMode ? <label>百科词条链接<input type="url" name="url" maxLength={2048} required /></label> :
        <div className="ingest-fields"><label>姓名<input name="name" maxLength={256} required /></label>
          <label>辨认线索<input name="hint" maxLength={256} placeholder="地区、职务或出生年" /></label></div>}
      <p className="muted">按姓名优先查询维基百科，确切标题缺失时转查百度百科。</p>
    </>}
    {mode === "batch" && <>
      <label>名单<ImeTextarea rows={4} maxLength={52000} placeholder="每行一人，可写「姓名，地区或职务」"
        required value={names} onValueChange={(value) => { setNames(value); setBatch(undefined); }} /></label>
      {batch && <section aria-label="名单预览" className="ingest-batch-preview">
        <strong>去重后 {batch.length} 人</strong>
        <ul>{batch.map((entry, index) => <li key={index}>{entry.input_name}
          {entry.input_hint && " · " + entry.input_hint}</li>)}</ul>
      </section>}
    </>}
    {mode === "paste" && <>
      <label className="ingest-check"><input type="checkbox" checked={upload}
        onChange={(event) => setUpload(event.target.checked)} />上传文件</label>
      {upload ? <label>公开履历文件<input type="file" name="file" accept=".txt,.md" required /></label>
        : <label>公开履历原文<textarea rows={5} name="raw" required maxLength={100000} /></label>}
      <div className="ingest-fields">
        <label>出处链接<input type="url" name="source_url" maxLength={2048} /></label>
        <label>来源备注<input name="source_note" maxLength={256} /></label>
      </div>
    </>}
    <p className="muted">抽取会将公开原文发送给已配置的模型，请勿提交私有研判或其他敏感内容。</p>
    <button className="button primary" disabled={busy || pending}>
      {pending ? "正在提交…" : mode === "batch" ? batch ? "确认加入队列" : "预览去重名单" : "加入采集队列"}
    </button>
  </ImeForm>;
}

function PasteForTask({ task, submit, busy }: {
  task: Detail; submit: (action: string, body?: object) => void; busy: boolean;
}) {
  return <ImeForm className="ingest-entry" onSubmit={(event) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    submit("paste", { input_raw_text: form.get("raw"), source_url: task.paste_url });
  }}>
    <label>粘贴公开履历原文<textarea name="raw" rows={6} required maxLength={100000} /></label>
    <p className="muted">抽取会将公开原文发送给已配置的模型。</p>
    <button className="button primary" disabled={busy}>提交原文并解析</button>
  </ImeForm>;
}

function ReviewReceipt({ official, name }: { official: string; name: string }) {
  const result = useLoad<Items<Edge>>("/api/officials/" + official + "/relations?max_tier=1");
  const strong = result.data?.items.filter((edge) => edge.tier === 1 && edge.evidence.length > 0).length;
  return <aside className="panel review-receipt records-controls" aria-label="入库回执">
    <span className="confirmed" role="status">{name}已入库</span>
    <Loading busy={result.busy} error={result.error} />
    {strong !== undefined && <span>当前强关联线索 <strong className="numeric">{strong}</strong> 条</span>}
    <Link className="text-action" to={"/officials/" + official}>查看档案与证据</Link>
  </aside>;
}

export function Ingestion() {
  const [parameters] = useSearchParams();
  const paste = parameters.get("mode") === "paste";
  const official = parameters.get("official") || undefined;
  const [mode, setMode] = useState<Mode>(paste ? "paste" : "batch");
  const [editing, setEditing] = useState<boolean | undefined>(paste ? true : undefined);
  const [receipt, setReceipt] = useState<{ task: string; official: string; name: string }>();
  const [list, setList] = useState<TaskList>();
  const [batch, setBatch] = useState<string>();
  const [offset, setOffset] = useState(0);
  const loadedOffset = useRef(0);
  const [selection, setSelection] = useState<TaskSelection>();
  const [detail, setDetail] = useState<Detail>();
  const [loadError, setLoadError] = useState("");
  const [detailError, setDetailError] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [sequence, refresh] = useState(0);
  const selected = selection?.id;
  const manual = selection?.manual;
  const current = list?.items.find((item) => item.id === selected);
  const revision = current?.revision;
  const state = current?.status;
  const selectedOutsidePage = Boolean(list && selected && !current);
  const update = () => refresh((value) => value + 1);

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ offset: String(offset) });
    if (batch) params.set("batch_id", batch);
    async function load() {
      try {
        const result = await requestJson<TaskList>(ingestion + "/tasks?" + params.toString(), {
          signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        setList(result);
        setEditing((current) => current ?? (result.items.length === 0));
        setLoadError("");
        // 新进件可能把当前任务挤出本页。只有主动切页才按列表重新选取任务。
        const changedPage = offset !== loadedOffset.current;
        loadedOffset.current = offset;
        setSelection((previous) => {
          if (previous && (!changedPage || result.items.some((item) => item.id === previous.id))) return previous;
          const next = result.items.find((item) => item.status === "pending_review") ?? result.items[0];
          return next && { id: next.id };
        });
      } catch (failure) {
        if (!controller.signal.aborted) setLoadError(explain(failure));
      }
    }
    void load();
    const interval = window.setInterval(() => void load(), 1800);
    return () => { controller.abort(); window.clearInterval(interval); };
  }, [batch, offset, sequence]);

  useEffect(() => {
    if (!selected) return;
    const path = taskPath(selected);
    const controller = new AbortController();
    let timer: number | undefined;
    setDetailError("");
    async function loadDetail() {
      try {
        const task = await requestJson<Detail>(path, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setDetail(task);
        setDetailError("");
      } catch (failure) {
        if (!controller.signal.aborted) setDetailError(explain(failure));
      } finally {
        if (selectedOutsidePage && !controller.signal.aborted) timer = window.setTimeout(loadDetail, 1800);
      }
    }
    void loadDetail();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [selected, revision, state, sequence, selectedOutsidePage]);

  const task = detail?.id === selected ? detail : undefined;
  const counts = list?.counts ?? {};
  const total = Object.values(counts).reduce((sum, count) => sum + count, 0);
  const activeCount = (counts.queued ?? 0) + (counts.fetching ?? 0) + (counts.extracting ?? 0);
  const waiting = list?.items.find((item) => item.id !== selected && item.status === "pending_review");

  function changePage(nextOffset: number) {
    setOffset(nextOffset);
    setError("");
  }

  async function action(name: string, body: object = {}) {
    if (!task || busy) return;
    setBusy(true);
    setError("");
    try {
      const updated = await requestJson<Task>(taskPath(task.id) + "/" + name, jsonBody("POST", { ...body, revision: task.revision }));
      if (name === "commit" && updated.official_id) {
        setReceipt({ task: updated.id, official: updated.official_id, name: taskName(updated) });
      }
      setSelection((previous) => {
        if (previous?.id !== task.id) return previous;
        if ((name === "commit" || name === "skip") && waiting) return { id: waiting.id };
        return previous.manual ? { id: task.id } : previous;
      });
      update();
    } catch (failure) {
      setError(explain(failure));
    } finally {
      setBusy(false);
    }
  }

  return <section className="ingestion-page" aria-label="线索核查">
    <header className="ingest-toolbar">
      <nav className="ingest-tabs" aria-label="采集方式">{inputModes.map(([key, label]) =>
        <button className={"button " + (mode === key ? "primary" : "subtle")} type="button"
          aria-pressed={mode === key} key={key} onClick={() => { setMode(key); setEditing(true); setError(""); }}>
          {label}
        </button>)}</nav>
      <div className="ingest-summary">
        <strong>{batch ? "当前批次" : "采集队列"}{list && "（" + total + " 人）"}</strong>
        {batch && <button className="button subtle" onClick={() => { setBatch(undefined); setOffset(0); }}>
          查看全部
        </button>}
        <span className="ingest-count confirmed">已入库 {counts.committed ?? 0}</span>
        <span className="ingest-count alert">待人工核对 {counts.pending_review ?? 0}</span>
        <span className="ingest-count risk">待粘贴 {counts.manual_paste_required ?? 0}</span>
        <span className="ingest-count running">处理中 {activeCount}</span>
        <button className="button primary" type="button" onClick={() => {
          setMode("batch"); setEditing(true);
        }}>
          <Plus size={16} aria-hidden="true" /> 新建批次 / 粘贴名单
        </button>
      </div>
      {editing && <Entry key={mode} mode={mode} official={official} add={(item) => {
        setEditing(false); setBatch(item.batch_id ?? undefined); setOffset(0);
        setSelection({ id: item.id }); update();
      }} error={setError} busy={busy} />}
    </header>
    {receipt && <ReviewReceipt key={receipt.task} official={receipt.official} name={receipt.name} />}
    <Feedback error={error || loadError || detailError || undefined} />
    {!list && !loadError && <p role="status">正在读取采集队列…</p>}
    {list && list.items.length > 0 && <div className="ingest-queue" aria-label="待核对队列">
      <strong>核对队列</strong>
      <div className="ingest-queue-items">{list.items.map((item) => <button className="ingest-pill" key={item.id} type="button"
        aria-pressed={item.id === selected} data-status={item.status} disabled={busy}
        onClick={() => {
          setSelection((previous) => previous?.id === item.id ? previous : { id: item.id }); setError("");
        }}>
        {taskName(item)} · {statuses[item.status]}
      </button>)}</div>
    </div>}
    {total > 100 && <div className="ingest-pagination">
      <button className="button secondary" disabled={busy || offset === 0}
        onClick={() => changePage(Math.max(0, offset - 100))}>上一页</button>
      <button className="button secondary" disabled={busy || offset + 100 >= total}
        onClick={() => changePage(offset + 100)}>下一页</button>
    </div>}
    {selected && !task && !detailError && <p role="status">正在读取任务…</p>}
    {task && <div className="ingest-workbench">
      <article className="ingest-panel ingest-source">
        <header><h2>原始资料原文</h2>
          {task.source && <span className="ingest-count">{sourceTypes[task.source.source_type]}</span>}
          {task.source?.external_id && <small className="numeric">Wikidata {task.source.external_id}</small>}
          {task.source?.source_url && <SourceReference url={task.source.source_url} title="打开原出处" />}
        </header>
        {!!counts.manual_paste_required && <p className="ingest-risk-banner">
          队列中有 {counts.manual_paste_required} 条词条待粘贴，可选中任务后提交公开原文。
        </p>}
        {task.source ? <details key={task.source_doc_id ?? task.id}
          open={!window.matchMedia("(max-width: 900px)").matches} className="ingest-original">
          <summary>查看只读原文</summary>
          <div className="ingest-original-text">{task.source.raw_text}</div>
          <footer>
            {task.source.source_note && <span>{task.source.source_note}</span>}
            {task.source.content_sha256 && <span>快照校验值 <code>{task.source.content_sha256}</code></span>}
            <span>归档时间 <time dateTime={task.source.fetched_at}>{new Date(task.source.fetched_at).toLocaleString("zh-CN")}</time></span>
          </footer>
        </details> : <p className="ingest-empty">这条任务还没有原文快照。</p>}
      </article>
      <article className="ingest-panel">
        <header><ClipboardCheck size={18} aria-hidden="true" /><h2>结构化预抽取核对</h2>
          <span className="ingest-count">{statuses[task.status]}</span>
        </header>
        {task.status === "pending_review" || manual ?
          <IngestionReview key={task.id + "-" + task.revision} task={task} busy={busy}
            next={waiting && taskName(waiting)} submit={action} /> :
          <div className="ingest-review-body">
            {task.input_hint && <p className="muted">辨认线索 · {task.input_hint}</p>}
            {task.error_message && <p className="ingest-warning" role="status">{task.error_message}</p>}
            {task.status === "committed" && task.official_id &&
              <Link to={"/officials/" + task.official_id}>打开已入库档案</Link>}
            {active(task.status) && <p role="status">{statuses[task.status]}，完成后会自动更新。</p>}
            {task.status === "disambiguation_required" &&
              <ul className="ingest-choices">{task.disambiguation_candidates.map((candidate) =>
                <li key={candidate.url}><strong>{candidate.title}</strong><p>{candidate.summary}</p>
                  <button className="button secondary" disabled={busy}
                    onClick={() => void action("select", { url: candidate.url })}>选择该词条</button>
                </li>)}</ul>}
            {task.paste_url && <SourceReference url={task.paste_url} title="打开百度百科词条" />}
            {["manual_paste_required", "failed", "disambiguation_required"].includes(task.status) &&
              <PasteForTask key={task.id} task={task} submit={action} busy={busy} />}
            {!["committed", "skipped", "fetching", "extracting"].includes(task.status) &&
              <div className="ingest-actions">
                <button className="button secondary" disabled={busy} onClick={() => void action("skip")}>跳过此条</button>
                {task.status === "failed" && <>
                  <button className="button secondary" disabled={busy} onClick={() => void action("retry")}>重试</button>
                  {task.source && <button className="button primary" disabled={busy}
                    onClick={() => setSelection({ id: task.id, manual: true })}>手工核对入库</button>}
                </>}
              </div>}
          </div>}
      </article>
    </div>}
  </section>;
}
