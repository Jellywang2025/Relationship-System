import { ArrowRight, FilePlus2, FolderOpen, Pencil, Plus } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import {
  type Archive, type Education, type Items, type Org, type Person, type Profile, dateLabel,
  editPatch, field, label, listField, Loading, NameList, nullable, numeric, Options, OrgOptions, ranks, RecordForm,
  normalizeNames, removeRecord, saveRecord, singleLineValue, statuses, useAction, useLoad,
} from "./recordUi";
import { Career } from "./Career";
import { HighScoreActivity, OverviewStats, useHomeOverview } from "./HomeOverview";
import { ProfileRelations } from "./ProfileRelations";
import { QuickNote, Research, Sources } from "./Research";
import { GlobalSearch } from "./Workspace";
import { ImeTextarea } from "./ime";
import type { Edge, GraphPerson } from "./relationship";

type SearchPerson = Person & { tags: string[]; topics: string[] };

const rankOptions = ranks.map((rank, index) => <option key={rank} value={index}>{rank}</option>);

export function People({ archive = false }: { archive?: boolean }) {
  const [parameters, setParameters] = useSearchParams();
  const [creating, setCreating] = useState(false);
  const filtered = parameters.size > 0;
  const catalog = useLoad<Items<SearchPerson>>(archive && filtered ? null : "/api/search");
  const matches = useLoad<Items<SearchPerson>>(filtered ? "/api/search?" + parameters.toString() : null, 175);
  const result = filtered ? matches : catalog;
  const orgs = useLoad<Items<Org>>("/api/orgs");
  const home = useHomeOverview(!archive);
  const action = useAction();
  const navigate = useNavigate();
  function change(key: string, value: string) {
    const next = new URLSearchParams(parameters);
    if (value) next.set(key, value); else next.delete(key);
    setParameters(next, { replace: true });
  }
  const all = catalog.data?.items;
  const tracked = all?.filter((person) => person.tags.some((tag) => tag === "重点跟踪" || tag === "重点追踪")) ?? [];
  const topics = [...new Set(all?.flatMap((person) => person.topics))];
  const tags = [...new Set(all?.flatMap((person) => person.tags))];
  const shortcuts = [...tags.map((name) => ({ name, key: "tag" })),
    ...topics.map((name) => ({ name, key: "topic" }))].slice(0, 5);
  function topicFilter(name: string) {
    change("topic", name);
  }
  return <div className="stack overview">
    {archive && <header className="record-heading"><h1>官员档案库</h1></header>}
    <section className="panel stack records-panel search-panel" aria-label="人物检索">
      <div className="search-toolbar">
        <GlobalSearch controls={{
          query: parameters.get("q") ?? "",
          change: (value) => change("q", value),
          submit: () => change("q", (parameters.get("q") ?? "").trim()),
          result,
        }} />
        <select aria-label="当前状态" value={parameters.get("status") ?? ""}
          onChange={(event) => change("status", event.target.value)}>
          <option value="">全部状态</option><Options values={statuses} />
        </select>
        <select aria-label="最低级别" value={parameters.get("min_rank") ?? ""}
          onChange={(event) => change("min_rank", event.target.value)}>
          <option value="">行政级别</option>{rankOptions}
        </select>
        {archive ? <button className="button primary" type="button" aria-expanded={creating}
          onClick={() => setCreating(!creating)}><Plus size={17} aria-hidden="true" /> 新建档案</button> :
          <Link className="button primary" to="/ingestion?mode=paste"><Plus size={17} aria-hidden="true" /> 采集或粘贴履历</Link>}
      </div>
      <div className="search-shortcuts">
        {shortcuts.length > 0 && <div className="records-controls">
          <span className="muted">常用检索</span>
          {shortcuts.map(({ name, key }) => <button key={key + name} type="button" className="chip"
            onClick={() => change(key, name)}>{name}</button>)}
        </div>}
        <details className="search-advanced">
          <summary>筛选条件</summary>
          <div className="form-grid">
            <label>籍贯<select value={parameters.get("hometown_region_id") ?? ""}
              onChange={(event) => change("hometown_region_id", event.target.value)}>
              <OrgOptions orgs={(orgs.data?.items ?? []).filter((org) => org.node_type === "region")} empty="不限" />
            </select></label>
            <label>最高级别<select value={parameters.get("max_rank") ?? ""}
              onChange={(event) => change("max_rank", event.target.value)}>
              <option value="">不限</option>{rankOptions}
            </select></label>
            <label>标签<ImeTextarea rows={1} maxLength={256} value={parameters.get("tag") ?? ""}
              onValueChange={(value) => change("tag", value)} /></label>
            <label>专题<ImeTextarea rows={1} maxLength={256} value={parameters.get("topic") ?? ""}
              onValueChange={topicFilter} /></label>
          </div>
          {filtered && <button type="button" className="button secondary"
            onClick={() => setParameters({}, { replace: true })}>清除检索条件</button>}
        </details>
        {!archive && <button className="button subtle" type="button" aria-expanded={creating}
          onClick={() => setCreating(!creating)}><FilePlus2 size={16} aria-hidden="true" /> 新建档案</button>}
      </div>
      <Loading busy={orgs.busy} error={orgs.error} />
    </section>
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
    {!archive && all && orgs.data && <OverviewStats people={all.length} orgs={orgs.data.items} home={home} />}
    <Loading busy={result.busy} error={result.error} />
    {result.data && <div className={archive || filtered ? "" : "overview-columns"}>
      <section className="records-panel stack" aria-label="检索结果">
      <div className="record-heading">
        <h2>{filtered ? "检索结果" : !archive && tracked.length ? "重点跟踪官员" : "人物档案"}
          {(archive || filtered) && <span className="muted numeric"> ({result.data.items.length})</span>}</h2>
        {!archive && !filtered && <Link className="text-action" to="/officials">查看全部档案 <ArrowRight size={15} aria-hidden="true" /></Link>}
      </div>
      {result.data.items.length === 0 && <p className="muted">没有符合条件的人物。</p>}
      <ul className="person-grid">{(archive || filtered ? result.data.items : (tracked.length ? tracked : result.data.items).slice(0, 4)).map((person) =>
        <li className="panel person-card" key={person.id}>
        <div className="record-heading">
          <Link className="record-link" to={`/officials/${person.id}`}>{person.name}</Link>
          <span className={`badge status-${person.current_status}`}>{label(statuses, person.current_status)}</span>
        </div>
        {person.current_title && <p>{person.current_title}</p>}
        <p className="muted">{[ranks[person.highest_rank_level], person.hometown_name].filter(Boolean).join(" · ")}</p>
        {(person.tags.length > 0 || person.topics.length > 0) && <div className="records-controls">
          {([["tag", "标签", person.tags], ["topic", "专题", person.topics]] as const).map(([filter, title, names]) =>
            [...new Set(names)].map((name) => <button key={`${filter}-${name}`} type="button" className="chip"
              aria-label={`按${title}筛选 ${name}`} onClick={() => change(filter, name)}>{name}</button>))}
        </div>}
      </li>)}</ul>
      </section>
      {!archive && !filtered && <HighScoreActivity data={home.summary.data} />}
      {!archive && !filtered && topics.length > 0 && <section className="records-panel stack">
        <h2>研判专题</h2>
        <ul className="panel topic-list">{topics.slice(0, 6).map((name) => <li key={name}>
          <button type="button" className="text-action" onClick={() => topicFilter(name)}>
            <FolderOpen size={17} aria-hidden="true" /> {name}<ArrowRight size={15} aria-hidden="true" />
          </button>
        </li>)}</ul>
      </section>}
    </div>}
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
        name: singleLineValue(baseline.name),
        aliases: normalizeNames(baseline.aliases),
        gender: singleLineValue(baseline.gender ?? "") || null,
        ethnicity: singleLineValue(baseline.ethnicity ?? "") || null,
        current_title: singleLineValue(baseline.current_title ?? "") || null,
        birth_ym: baseline.birth_ym ? Number(dateLabel(baseline.birth_ym).replace("-", "")) : null,
        education: baseline.education.map((row) => ({
          school: singleLineValue(row.school), major: singleLineValue(row.major ?? "") || null,
          start_year: row.start_year, end_year: row.end_year, degree: singleLineValue(row.degree ?? "") || null,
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
  const relations = useLoad<Items<Edge>>(path + "/relations");
  const people = useLoad<Items<GraphPerson>>("/api/officials");
  const action = useAction();
  const navigate = useNavigate();
  const [parameters, setParameters] = useSearchParams();
  const compare = parameters.get("compare");
  const tab = parameters.get("view") ?? "relations";
  function setTab(view: string) {
    setParameters(view === "relations" ? (compare ? { compare } : {}) : { view }, { replace: true, preventScrollReset: true });
  }
  const profile = result.data;
  if (!profile || !orgs.data) {
    return <Loading busy={result.busy || orgs.busy} error={result.error || orgs.error} />;
  }
  const hometown = orgs.data.items.find((org) => org.id === profile.hometown_region_id)?.name;
  const basics = [
    profile.gender, profile.birth_ym && dateLabel(profile.birth_ym, profile.birth_precision ?? undefined),
    profile.ethnicity, hometown,
  ].filter(Boolean).join(" · ");
  return <div className="stack dossier" data-clues={tab === "relations"}>
    <header className="panel dossier-heading">
      <div className="dossier-identity">
        <div className="records-controls"><h1>{profile.name}</h1>
          <span className={`badge status-${profile.current_status}`}>{label(statuses, profile.current_status)}</span>
          <span className="badge rank-badge">{ranks[profile.highest_rank_level]}</span>
        </div>
        {profile.current_title && <p className="dossier-title">{profile.current_title}</p>}
        {basics && <p className="muted numeric">{basics}</p>}
        {profile.tags.length > 0 && <div className="records-controls">
          {profile.tags.map((tag) => <span key={tag} className="chip">{tag}</span>)}
        </div>}
      </div>
      <div className="records-controls dossier-actions">
        <Link className="button secondary" to={"/ingestion?" + new URLSearchParams({ mode: "paste", official: id })}>
          <FilePlus2 size={16} aria-hidden="true" /> 更新履历
        </Link>
        <button type="button" className="button secondary" onClick={() => setTab("edit")}>
          <Pencil size={16} aria-hidden="true" /> 编辑档案
        </button>
        <a href="#quick-note-input" className="button primary"><Plus size={17} aria-hidden="true" /> 记一条笔记</a>
      </div>
    </header>
    {action.message}
    <nav className="record-tabs profile-tabs" aria-label="档案内容">
      <button type="button" className="button subtle" aria-pressed={tab === "relations"}
        onClick={() => setTab("relations")}><span className="desktop-label">并排履历时间轴</span><span className="mobile-label">强关联</span></button>
      <button type="button" className="button subtle" aria-pressed={tab === "career"} onClick={() => setTab("career")}>履历</button>
      <button type="button" className="button subtle" aria-label="私有研判" aria-pressed={tab === "research"} onClick={() => setTab("research")}>
        <span className="desktop-label">私有研判</span><span className="mobile-label">笔记</span>
      </button>
      <Link className="button subtle" to={"/graph?" + new URLSearchParams({ focus: id, ...(compare ? { compare } : {}) })}>
        <span className="desktop-label">关系图谱</span><span className="mobile-label">简图</span>
      </Link>
      <button type="button" className="button subtle desktop-label" aria-pressed={tab === "sources"} onClick={() => setTab("sources")}>原始资料</button>
    </nav>
    {tab === "relations" && <>
      <Loading busy={relations.busy || people.busy} error={relations.error ?? people.error} />
      {relations.data && people.data && <ProfileRelations profile={profile} edges={relations.data.items}
        people={people.data.items} orgs={orgs.data.items} compare={compare} refresh={relations.refresh} />}
    </>}
    {(tab === "career" || (tab === "relations" && relations.data?.items.length === 0 && !compare)) && <div className="dossier-layout">
      <section className="panel records-panel stack dossier-facts">
        <h2>档案摘要</h2>
        <dl className="facts">
          <div><dt>履历记录</dt><dd><span className="numeric">{profile.tenures.length}</span> 段</dd></div>
          <div><dt>任期组</dt><dd><span className="numeric">{profile.tenure_groups.length}</span> 组</dd></div>
          {profile.aliases.length > 0 && <div><dt>曾用名</dt><dd>{profile.aliases.join("、")}</dd></div>}
        </dl>
        {profile.topics.length > 0 && <div className="records-controls">
          {profile.topics.map((topic) => <Link key={topic} className="chip" to={`/?${new URLSearchParams({ topic })}`}>{topic}</Link>)}
        </div>}
      </section>
      {source.data
        ? <div className="stack"><Link className="text-action mobile-label" to="?view=sources">原始资料</Link>
          <Career profile={profile} orgs={orgs.data.items} sources={source.data.items}
            refresh={() => { result.refresh(); relations.refresh(); }} /></div>
        : <Loading busy={source.busy} error={source.error} />}
    </div>}
    {tab === "edit" && <div className="stack">
      <ProfileEditor profile={profile} orgs={orgs.data.items} onSaved={() => { result.refresh(); relations.refresh(); }} />
      <button type="button" className="button secondary remove-profile" disabled={action.busy} onClick={() => {
        if (window.confirm(`删除「${profile.name}」及其关联履历、研判与人工关系？`))
          void action.run(async () => { await removeRecord(path); navigate("/"); });
      }}>删除档案</button>
    </div>}
    {tab === "research" && <Research profile={profile} refresh={result.refresh} refreshRelations={relations.refresh} />}
    {tab === "sources" && <Sources path={path} result={source} />}
    {tab !== "research" && <QuickNote path={path} person={profile.name} />}
  </div>;
}
