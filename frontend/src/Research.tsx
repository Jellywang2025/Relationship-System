import { useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { requestJson } from "./api";
import { ImeTextarea } from "./ime";
import {
  type Archive, type Items, type Person, type Profile, type Relation, directions, field, label,
  listField, Loading, NameList, normalizeNames, nullable, Options, RecordForm, relationStatuses, relationTypes, removeRecord,
  saveRecord, sourceTypes, timestamp, useAction, useLoad,
} from "./recordUi";

type Note = { id: string; content_md: string; created_at: string; updated_at: string };
type ResearchFields = Pick<Profile, "tags" | "topics" | "family_notes" | "business_notes">;

function memoText(value: string | null) {
  return (value ?? "").replace(/\r\n?/gu, "\n");
}

export function QuickNote({ path, refresh, person }: { path: string; refresh?: () => void; person?: string }) {
  const action = useAction();
  return <section className="panel stack records-panel quick-note" aria-label="快捷笔记">
    {action.message}
    <RecordForm className="quick-note-form" button="保存笔记" busy={action.busy} submit={(data, form) => void action.run(async () => {
      await saveRecord(path + "/notes", { content_md: String(data.get("note") ?? "") });
      form.reset();
      refresh?.();
    }, "已记一笔")}>
      <label><span className="note-label">记一笔</span><textarea id="quick-note-input" name="note" rows={1}
        maxLength={100000} required placeholder={person ? `追加关于${person}的私有研判…` : "写下私有研判"} /></label>
    </RecordForm>
  </section>;
}

function EditNote({ path, note, refresh }: { path: string; note: Note; refresh: () => void }) {
  const action = useAction();
  return <details>
    <summary>编辑笔记</summary>
    {action.message}
    <RecordForm className="stack" button="保存修改" busy={action.busy} submit={(data) => void action.run(async () => {
      await saveRecord(path, { content_md: String(data.get("note") ?? "") }, "PATCH");
      refresh();
    })}>
      <label>笔记正文<textarea name="note" rows={4} required maxLength={100000} defaultValue={note.content_md} /></label>
    </RecordForm>
    <button type="button" className="button subtle" disabled={action.busy} onClick={() => {
      if (window.confirm("删除这条研判笔记？"))
        void action.run(async () => { await removeRecord(path); refresh(); }, "笔记已删除");
    }}>删除笔记</button>
  </details>;
}

function RelationEditor({ official, relation, people, refresh }: {
  official: Profile; relation?: Relation; people: Person[]; refresh: () => void;
}) {
  const otherId = relation?.official_a_id === official.id ? relation.official_b_id : relation?.official_a_id;
  const other = people.find((person) => person.id === otherId);
  const action = useAction();
  const path = relation ? `/api/manual-relations/${relation.id}` : "/api/manual-relations";
  const a = relation && people.find((person) => person.id === relation.official_a_id);
  const b = relation && people.find((person) => person.id === relation.official_b_id);
  return <details><summary>{relation
    ? `${other?.name ?? "关联人物"} · ${label(relationTypes, relation.relation_type)} · ${label(relationStatuses, relation.status)}`
    : "新增人工关系"}</summary>
    {action.message}
    {other && <p><Link to={`/officials/${other.id}`} className="record-link">查看{other.name}的档案</Link></p>}
    <RecordForm button={relation ? "保存关系" : "建立关系"} busy={action.busy} submit={(data, form) => void action.run(async () => {
      await saveRecord(path, {
        ...(relation ? {} : { official_a_id: official.id, official_b_id: field(data, "person") }),
        relation_type: field(data, "type"), direction: field(data, "direction"),
        status: field(data, "status"), note: nullable(data, "note"),
      }, relation ? "PATCH" : "POST");
      if (!relation) form.reset();
      refresh();
    })}>
      {relation ? <p className="whole">{a?.name} ／ {b?.name}</p> :
        <label>关联人物<select name="person" required defaultValue=""><option value="">请选择</option>
          {people.filter((person) => person.id !== official.id).map((person) =>
            <option key={person.id} value={person.id}>{person.name}{person.current_title ? ` · ${person.current_title}` : ""}</option>)}
        </select></label>}
      <label>关系类型<select name="type" defaultValue={relation?.relation_type ?? "other"}><Options values={relationTypes} /></select></label>
      <label>{relation ? "关系方向" : `关系方向（前者为${official.name}）`}
        <select name="direction" defaultValue={relation?.direction ?? "undirected"}><Options values={directions} /></select>
      </label>
      <label>确认状态<select name="status" defaultValue={relation?.status ?? "to_verify"}><Options values={relationStatuses} /></select></label>
      <label className="whole">人工备注<textarea name="note" rows={2} maxLength={100000} defaultValue={relation?.note ?? ""} /></label>
    </RecordForm>
    {relation && <button type="button" className="button subtle" disabled={action.busy} onClick={() => {
      if (window.confirm("删除这条人工关系？"))
        void action.run(async () => { await removeRecord(path); refresh(); }, "关系已删除");
    }}>删除关系</button>}
  </details>;
}

function ResearchEditor({ path, profile, refresh }: { path: string; profile: Profile; refresh: () => void }) {
  const action = useAction();
  const [baseline, setBaseline] = useState(profile);
  const [revision, setRevision] = useState(0);
  const [memos, setMemos] = useState<Partial<Pick<Profile, "family_notes" | "business_notes">>>({});
  function accept(current: Profile) {
    setBaseline(current);
    setMemos({});
    setRevision((value) => value + 1);
    refresh();
  }
  return <section className="panel stack records-panel"><h2>档案私有备注</h2>
    {action.message}
    <RecordForm key={revision} button="保存研判备注" busy={action.busy} submit={(data) => void action.run(async () => {
      const expected: Partial<ResearchFields> = {};
      const values: Partial<ResearchFields> = {};
      for (const key of ["family_notes", "business_notes"] as const) {
        const value = memos[key];
        if (value !== undefined && memoText(value) !== memoText(baseline[key])) {
          values[key] = value;
          expected[key] = baseline[key];
        }
      }
      for (const key of ["tags", "topics"] as const) {
        const value = listField(data, key);
          if (JSON.stringify(value) !== JSON.stringify(normalizeNames(baseline[key]))) {
          values[key] = value;
          expected[key] = baseline[key];
        }
      }
      const current = Object.keys(values).length
        ? await saveRecord<Profile>(path, { ...values, expected_research: expected }, "PATCH")
        : await requestJson<Profile>(path);
      accept(current);
    })}>
      <NameList name="tags" title="标签" initial={baseline.tags} />
      <NameList name="topics" title="专题" initial={baseline.topics} />
      <label>家族与亲属备注<ImeTextarea rows={3} maxLength={100000}
        value={(memos.family_notes === undefined ? baseline.family_notes : memos.family_notes) ?? ""}
        onValueChange={(text) => setMemos((previous) => ({ ...previous, family_notes: text || null }))} /></label>
      <label>关联企业与商界备注<ImeTextarea rows={3} maxLength={100000}
        value={(memos.business_notes === undefined ? baseline.business_notes : memos.business_notes) ?? ""}
        onValueChange={(text) => setMemos((previous) => ({ ...previous, business_notes: text || null }))} /></label>
    </RecordForm>
    <button className="button secondary record-add" type="button" disabled={action.busy}
      onClick={() => void action.run(async () => accept(await requestJson<Profile>(path)), "已重新读取研判备注")}>
      重新读取研判备注
    </button>
  </section>;
}

export function Research({ profile, refresh, refreshRelations }: {
  profile: Profile; refresh: () => void; refreshRelations: () => void;
}) {
  const path = `/api/officials/${profile.id}`;
  const notes = useLoad<Items<Note>>(path + "/notes");
  const relations = useLoad<Items<Relation>>(`/api/manual-relations?official_id=${profile.id}`);
  const people = useLoad<Items<Person>>("/api/officials");
  function updateRelations() { relations.refresh(); refreshRelations(); }
  return <div className="stack research-layout">
    <section className="panel stack records-panel"><h2>人工关系</h2>
      <Loading busy={people.busy || relations.busy} error={people.error || relations.error} />
      {people.data && relations.data && <>
        {relations.data.items.map((relation) => <RelationEditor key={relation.id} official={profile} relation={relation}
          people={people.data!.items} refresh={updateRelations} />)}
        <RelationEditor official={profile} people={people.data.items} refresh={updateRelations} />
      </>}
    </section>
    <section className="panel stack records-panel"><h2>研判笔记</h2>
      <Loading busy={notes.busy} error={notes.error} />
      {notes.data?.items.length === 0 && <p className="muted">还没有研判笔记。</p>}
      <ul className="record-list">{notes.data?.items.map((note) => <li key={note.id}>
        <time className="muted" dateTime={note.created_at}>{timestamp(note.created_at)}</time>
        {note.updated_at !== note.created_at && <small className="muted"> · 更新于 {timestamp(note.updated_at)}</small>}
        <p className="archive-text">{note.content_md}</p>
        <EditNote path={path + "/notes/" + note.id} note={note} refresh={notes.refresh} />
      </li>)}</ul>
    </section>
    <ResearchEditor path={path} profile={profile} refresh={refresh} />
    <QuickNote path={path} refresh={notes.refresh} person={profile.name} />
  </div>;
}

export function safeLink(raw: string | null) {
  if (!raw) return "";
  try {
    const url = new URL(raw);
    return ["http:", "https:"].includes(url.protocol) && !url.username && !url.password ? url.href : "";
  } catch { return ""; }
}

export function Sources({ path, result }: { path: string; result: ReturnType<typeof useLoad<Items<Archive>>> }) {
  const action = useAction();
  const { hash } = useLocation();
  return <section className="panel stack records-panel"><h2>原始资料</h2>
    <Loading busy={result.busy} error={result.error} />
    {result.data?.items.length === 0 && <p className="muted">还没有原始资料。</p>}
    <div className="stack">{result.data?.items.map((source) => {
      const url = safeLink(source.source_url);
      return <details key={source.id} id={"source-" + source.id} open={hash === "#source-" + source.id || undefined}>
        <summary>{label(sourceTypes, source.source_type)} · {timestamp(source.fetched_at)}
        {source.source_note && ` · ${source.source_note}`}</summary>
        {url && <p><a className="record-link" href={url} target="_blank" rel="noreferrer noopener">查看来源</a>
          {source.external_id && ` · ${source.external_id}`}</p>}
        {!url && source.external_id && <p>{source.external_id}</p>}
        <p className="archive-text">{source.raw_text}</p>
      </details>;
    })}</div>
    <details><summary>追加原始资料</summary>
      {action.message}
      <RecordForm button="保存原文" busy={action.busy} submit={(data, form) => void action.run(async () => {
        await saveRecord(path + "/sources", {
          source_type: field(data, "type"), source_url: nullable(data, "url"),
          external_id: nullable(data, "external"), source_note: nullable(data, "remark"),
          raw_text: String(data.get("text") ?? ""),
        });
        form.reset();
        result.refresh();
      })}>
        <label>来源类型<select name="type" defaultValue="manual_paste"><Options values={sourceTypes} /></select></label>
        <label>来源链接<input type="url" name="url" maxLength={2048} /></label>
        <label>外部编号<input name="external" maxLength={256} /></label>
        <label>来源备注<input name="remark" maxLength={100000} /></label>
        <label className="whole">原始文本<textarea name="text" rows={6} maxLength={500000} required /></label>
      </RecordForm>
    </details>
  </section>;
}
