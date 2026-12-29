import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import {
  type Archive, type Education, type Items, type Org, type Person, type Profile, dateLabel,
  editPatch, field, label, listField, Loading, NameList, nullable, numeric, Options, OrgOptions, ranks, RecordForm,
  removeRecord, saveRecord, statuses, useAction, useLoad,
} from "./recordUi";
import { Career } from "./Career";
import { QuickNote, Research, Sources } from "./Research";

type SearchPerson = Person & { tags: string[]; topics: string[] };

export function People() {
  const [parameters, setParameters] = useSearchParams();
  const [creating, setCreating] = useState(false);
  const result = useLoad<Items<SearchPerson>>("/api/search?" + parameters.toString(), 175);
  const orgs = useLoad<Items<Org>>("/api/orgs");
  const action = useAction();
  const navigate = useNavigate();
  function change(key: string, value: string) {
    const next = new URLSearchParams(parameters);
    if (value) next.set(key, value); else next.delete(key);
    setParameters(next, { replace: true });
  }
  return <div className="stack">
    <header className="record-heading"><h1>人物检索</h1>
      <button className="button primary" type="button" aria-expanded={creating}
        onClick={() => setCreating(!creating)}>新建档案</button>
    </header>
    {creating && <section className="panel stack records-panel">
      <h2>新建人物档案</h2>{action.message}
      <RecordForm button="创建档案" busy={action.busy} submit={(data) => void action.run(async () => {
        const saved = await saveRecord<Profile>("/api/officials", {
          name: field(data, "name"), current_status: field(data, "status"),
        });
        navigate(`/officials/${saved.id}`);
      })}>
        <label>姓名<input name="name" required maxLength={256} /></label>
        <label>当前状态<select name="status" defaultValue="unknown"><Options values={statuses} /></select></label>
      </RecordForm>
    </section>}
    <section className="panel stack records-panel">
      <label>搜索人物<input type="search" maxLength={256} value={parameters.get("q") ?? ""}
        placeholder="姓名、拼音、职务、机构或笔记" onChange={(event) => change("q", event.target.value)} /></label>
      <details open={["status", "hometown_region_id", "min_rank", "max_rank", "tag", "topic"].some((key) => parameters.has(key)) || undefined}>
        <summary>筛选条件</summary>
        <div className="form-grid">
          <label>当前状态<select value={parameters.get("status") ?? ""}
            onChange={(event) => change("status", event.target.value)}>
            <option value="">全部状态</option><Options values={statuses} />
          </select></label>
          <label>籍贯<select value={parameters.get("hometown_region_id") ?? ""}
            onChange={(event) => change("hometown_region_id", event.target.value)}>
            <OrgOptions orgs={(orgs.data?.items ?? []).filter((org) => org.node_type === "region")} empty="不限" />
          </select></label>
          {([["min_rank", "最低级别"], ["max_rank", "最高级别"]] as const).map(([key, title]) =>
            <label key={key}>{title}<select value={parameters.get(key) ?? ""}
              onChange={(event) => change(key, event.target.value)}>
              <option value="">不限</option>{ranks.map((rank, index) => <option key={rank} value={index}>{rank}</option>)}
            </select></label>)}
          <label>标签<textarea rows={1} maxLength={256} value={parameters.get("tag") ?? ""}
            onChange={(event) => change("tag", event.target.value)} /></label>
          <label>专题<textarea rows={1} maxLength={256} value={parameters.get("topic") ?? ""}
            onChange={(event) => change("topic", event.target.value)} /></label>
        </div>
      </details>
      <Loading busy={orgs.busy} error={orgs.error} />
    </section>
    <Loading busy={result.busy} error={result.error} />
    {result.data && <section className="panel records-panel" aria-label="检索结果">
      <h2>{result.data.items.length} 位人物</h2>
      {result.data.items.length === 0 && <p className="muted">没有符合条件的人物。</p>}
      <ul className="record-list">{result.data.items.map((person) => <li key={person.id}>
        <Link className="record-link" to={`/officials/${person.id}`}>{person.name}</Link>
        <p>{person.current_title || label(statuses, person.current_status)}</p>
        <p className="muted">{[ranks[person.highest_rank_level], person.hometown_name].filter(Boolean).join(" · ")}</p>
        {(person.tags.length > 0 || person.topics.length > 0) && <div className="records-controls">
          {([["tag", "标签", person.tags], ["topic", "专题", person.topics]] as const).map(([filter, title, names]) =>
            [...new Set(names)].map((name) => <button key={`${filter}-${name}`} type="button" className="button subtle"
              aria-label={`按${title}筛选 ${name}`} onClick={() => change(filter, name)}>{name}</button>))}
        </div>}
      </li>)}</ul>
    </section>}
  </div>;
}

function EducationFields({ education }: { education: Education[] }) {
  const [rows, setRows] = useState(education.map((value, key) => ({ value, key })));
  const nextKey = rows.reduce((max, row) => Math.max(max, row.key + 1), 0);
  return <div className="whole stack">
    {rows.map(({ value, key }) => <fieldset key={key} className="panel form-grid">
      <legend>教育经历</legend>
      <input type="hidden" name="education" value={key} />
      <label>院校<input name={`school-${key}`} required maxLength={256} defaultValue={value.school} /></label>
      <label>专业<input name={`major-${key}`} maxLength={256} defaultValue={value.major ?? ""} /></label>
      <label>入学年份<input type="number" min="1000" max="9999" name={`start-${key}`} defaultValue={value.start_year ?? ""} /></label>
      <label>毕业年份<input type="number" min="1000" max="9999" name={`end-${key}`} defaultValue={value.end_year ?? ""} /></label>
      <label>学历<input name={`degree-${key}`} maxLength={256} defaultValue={value.degree ?? ""} /></label>
      <button type="button" className="button subtle" onClick={() => setRows(rows.filter((row) => row.key !== key))}>
        移除这段教育经历
      </button>
    </fieldset>)}
    <button type="button" className="button secondary record-add" onClick={() => setRows([
      ...rows, { key: nextKey, value: { school: "", major: null, start_year: null, end_year: null, degree: null } },
    ])}>添加教育经历</button>
  </div>;
}

function ProfileEditor({ profile, orgs, onSaved }: { profile: Profile; orgs: Org[]; onSaved: () => void }) {
  const action = useAction();
  const [baseline, setBaseline] = useState(profile);
  const [revision, setRevision] = useState(0);
  return <section className="panel stack records-panel"><h2>基础画像</h2>{action.message}
    <RecordForm key={revision} button="保存画像" busy={action.busy} submit={(data) => void action.run(async () => {
      const initial = {
        ...baseline,
        name: baseline.name.trim(),
        gender: baseline.gender?.trim() || null,
        ethnicity: baseline.ethnicity?.trim() || null,
        current_title: baseline.current_title?.trim() || null,
        birth_ym: baseline.birth_ym ? Number(dateLabel(baseline.birth_ym).replace("-", "")) : null,
        education: baseline.education.map((row) => ({
          school: row.school.trim(), major: row.major?.trim() || null,
          start_year: row.start_year, end_year: row.end_year, degree: row.degree?.trim() || null,
        })),
      };
      const values = {
        name: field(data, "name"), aliases: listField(data, "aliases"), gender: nullable(data, "gender"),
        birth_ym: numeric(data, "birth"), ethnicity: nullable(data, "ethnicity"),
        hometown_region_id: nullable(data, "hometown"), current_status: field(data, "status"),
        current_title: nullable(data, "title"),
        education: data.getAll("education").map((key) => ({
          school: field(data, `school-${key}`), major: nullable(data, `major-${key}`),
          start_year: numeric(data, `start-${key}`), end_year: numeric(data, `end-${key}`),
          degree: nullable(data, `degree-${key}`),
        })),
      };
      const saved = await saveRecord<Profile>(`/api/officials/${profile.id}`, editPatch(initial, values, baseline), "PATCH");
      setBaseline(saved);
      setRevision((value) => value + 1);
      onSaved();
    })}>
      <label>姓名<input name="name" required maxLength={256} defaultValue={baseline.name} /></label>
      <NameList name="aliases" title="曾用名" initial={baseline.aliases} />
      <label>性别<input name="gender" maxLength={256} defaultValue={baseline.gender ?? ""} /></label>
      <label>出生年月<input name="birth" inputMode="numeric" pattern="[0-9]{4}(-[0-9]{2})?"
        placeholder="YYYY 或 YYYY-MM" defaultValue={baseline.birth_ym ? dateLabel(baseline.birth_ym) : ""} /></label>
      <label>民族<input name="ethnicity" maxLength={256} defaultValue={baseline.ethnicity ?? ""} /></label>
      <label>籍贯<select name="hometown" defaultValue={baseline.hometown_region_id ?? ""}>
        <OrgOptions orgs={orgs.filter((org) => org.node_type === "region")} />
      </select></label>
      <label>当前状态<select name="status" defaultValue={baseline.current_status}><Options values={statuses} /></select></label>
      <label>现任或最后职务<input name="title" maxLength={256} defaultValue={baseline.current_title ?? ""} /></label>
      <EducationFields education={baseline.education} />
    </RecordForm>
  </section>;
}

export function OfficialPage() {
  const { id } = useParams();
  return id && <OfficialRecord key={id} id={id} />;
}

function OfficialRecord({ id }: { id: string }) {
  const path = `/api/officials/${id}`;
  const result = useLoad<Profile>(path);
  const orgs = useLoad<Items<Org>>("/api/orgs");
  const source = useLoad<Items<Archive>>(path + "/sources");
  const action = useAction();
  const navigate = useNavigate();
  const [tab, setTab] = useState("履历");
  const profile = result.data;
  if (!profile || !orgs.data) {
    return <Loading busy={result.busy || orgs.busy} error={result.error || orgs.error} />;
  }
  return <div className="stack">
    <header className="panel dossier-heading">
      <div><Link className="record-link" to="/">人物检索</Link><h1>{profile.name}</h1>
        <p>{[profile.current_title, label(statuses, profile.current_status), ranks[profile.highest_rank_level]]
          .filter(Boolean).join(" · ")}</p>
      </div>
      <button type="button" className="button subtle" disabled={action.busy} onClick={() => {
        if (window.confirm(`删除「${profile.name}」及其关联履历、研判与人工关系？`))
          void action.run(async () => { await removeRecord(path); navigate("/"); });
      }}>删除档案</button>
    </header>
    {action.message}
    <nav className="record-tabs" aria-label="档案内容">{["履历", "基础画像", "私有研判", "原始资料"].map((name) =>
      <button key={name} type="button" className="button subtle" aria-pressed={tab === name}
        onClick={() => setTab(name)}>{name}</button>)}</nav>
    {tab === "履历" && (source.data
      ? <Career profile={profile} orgs={orgs.data.items} sources={source.data.items} refresh={result.refresh} />
      : <Loading busy={source.busy} error={source.error} />)}
    {tab === "基础画像" && <ProfileEditor profile={profile} orgs={orgs.data.items} onSaved={result.refresh} />}
    {tab === "私有研判" && <Research profile={profile} refresh={result.refresh} />}
    {tab === "原始资料" && <Sources path={path} result={source} />}
    {tab !== "私有研判" && <QuickNote path={path} />}
  </div>;
}
