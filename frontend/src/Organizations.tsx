import { Building2, ChevronDown, ChevronRight, Folder, GitMerge, Plus, Search } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { type Items, type Org, Options, OrgOptions, Loading, NameList, RecordForm, editPatch, field,
  nullable, numeric, listField, normalizeNames, removeRecord, saveRecord, singleLineValue, useAction, useLoad, label, ranks } from "./recordUi";
import { monthLabel } from "./relationship";
import { ImeInput } from "./ime";

const types = { region: "行政区划", org: "机构", leadership_body: "领导班子",
  school: "高校与党校", soe_or_other: "国企与事业单位" };
const regions = { country: "国家／中央", province: "省", city: "地级市", county: "县区" };
const categories = { party_committee: "党委", government: "政府", hub_office: "中枢办公厅",
  org_dept: "组织", discipline: "纪检", politics_law: "政法", finance_econ: "财经",
  legislature_cppcc: "人大政协", training: "党校培训", other: "其他" };

type OrgTenures = {
  official_id: string;
  name: string;
  tenures: { id: string; title: string; start_ym: number; end_ym: number | null; is_current: boolean; rank_level: number }[];
};

function OrgAppointments({ org }: { org: Org }) {
  const records = useLoad<Items<OrgTenures>>("/api/timeline?" + new URLSearchParams({
    org_id: org.id, start_ym: "100001", end_ym: "999912", include_descendants: "false",
  }));
  const rows = (records.data?.items ?? []).flatMap((person) =>
    person.tenures.map((tenure) => ({ ...tenure, name: person.name, person: person.official_id })));
  rows.sort((a, b) => b.start_ym - a.start_ym || a.name.localeCompare(b.name, "zh-CN"));
  return <section className="panel records-panel stack">
    <div className="record-heading"><h2>关联任职记录</h2>
      {records.data && <small className="muted">{records.data.items.length} 人 · {rows.length} 段时间明确的任职</small>}</div>
    <Loading busy={records.busy} error={records.error} />
    {records.data && !rows.length && <p className="muted">暂无可按年月定位的直接任职。</p>}
    <ul className="org-appointment-list">{rows.slice(0, 4).map((row) => <li key={row.id}>
      <Link className="record-link" to={`/officials/${row.person}?view=career`}>{row.name}</Link>
      <span className="numeric">{monthLabel(row.start_ym)}–{row.is_current ? "至今" : monthLabel(row.end_ym)}</span>
      <span>{row.title}{row.rank_level > 0 ? ` · ${ranks[row.rank_level]}` : ""}</span>
    </li>)}</ul>
  </section>;
}

function OrgEditor({ org, orgs, mode, onSaved }: {
  org?: Org; orgs: Org[]; mode: "edit" | "merge" | null; onSaved: (id: string) => void;
}) {
  const [baseline, setBaseline] = useState(org);
  const [kind, setKind] = useState(org?.node_type ?? "org");
  const [formRevision, setFormRevision] = useState(0);
  const edit = useAction();
  const merge = useAction();
  const busy = edit.busy || merge.busy;
  const others = orgs.filter((node) => node.id !== org?.id);
  const path = org ? `/api/orgs/${org.id}` : "/api/orgs";
  return <div hidden={mode === null}><section className="panel stack records-panel">
    <h2>{org ? mode === "merge" ? "合并或删除机构" : "编辑机构属性" : "新建机构或区划"}</h2>
    {mode === "merge" ? merge.message : edit.message}
    <div hidden={mode !== "edit"}><RecordForm key={formRevision} button={org ? "保存机构" : "创建机构"} busy={busy} submit={(data) => void edit.run(async () => {
      const values = {
        name: field(data, "name"), node_type: kind, parent_id: nullable(data, "parent"),
        region_id: nullable(data, "region"), region_level: nullable(data, "level"),
        org_category: field(data, "category"), admin_level: numeric(data, "rank") ?? 0,
        aliases: listField(data, "aliases"), lineage_group_id: nullable(data, "lineage"),
      };
      const payload = baseline
        ? editPatch({
          ...baseline, name: singleLineValue(baseline.name), aliases: normalizeNames(baseline.aliases),
          lineage_group_id: singleLineValue(baseline.lineage_group_id ?? "") || null,
        }, values, baseline)
        : values;
      const row = await saveRecord<Org>(path, payload, org ? "PATCH" : "POST");
      setBaseline(row);
      setKind(row.node_type);
      setFormRevision((value) => value + 1);
      onSaved(row.id);
    })}>
      <label>标准名称<input name="name" required maxLength={256} defaultValue={baseline?.name} /></label>
      <label>节点类型<select name="kind" value={kind} onChange={(event) => setKind(event.target.value)}>
        <Options values={types} />
      </select></label>
      {kind === "region" && <label>区划层级<select name="level" defaultValue={baseline?.region_level ?? "city"}>
        <Options values={regions} />
      </select></label>}
      <label>上级节点<select name="parent" defaultValue={baseline?.parent_id ?? ""}>
        <OrgOptions orgs={others} empty="顶层节点" />
      </select></label>
      <label>所属行政区划<select name="region" defaultValue={baseline?.region_id ?? ""}>
        <OrgOptions orgs={others.filter((node) => node.node_type === "region")} />
      </select></label>
      <label>机构类别<select name="category" defaultValue={baseline?.org_category ?? "other"}>
        <Options values={categories} />
      </select></label>
      <label>行政层级<input type="number" name="rank" min="0" max="11" defaultValue={baseline?.admin_level ?? 0} /></label>
      <NameList name="aliases" title="别名" initial={baseline?.aliases ?? []} />
      <label>历史沿革组<input name="lineage" list="lineage-groups" maxLength={256} defaultValue={baseline?.lineage_group_id ?? ""} /></label>
      <datalist id="lineage-groups">{[...new Set(orgs.flatMap((node) => node.lineage_group_id || []))]
        .map((value) => <option key={value} value={value} />)}</datalist>
    </RecordForm></div>
    {org && mode === "merge" && <div className="stack">
      <RecordForm className="stack" button="合并到目标" busy={busy} submit={(data) => {
        const target = others.find((node) => node.id === field(data, "target"));
        if (target && window.confirm(`将「${org.name}」合并至「${target.name}」并迁移关联履历？`)) {
          void merge.run(async () => {
            await saveRecord(path + "/merge", { target_id: target.id });
            onSaved(target.id);
          });
        }
      }}>
        <label>保留的目标机构<select name="target" required>
          <OrgOptions orgs={others.filter((node) => node.region_level === org.region_level)} empty="请选择" />
        </select></label>
      </RecordForm>
      <button className="button danger" type="button" disabled={busy} onClick={() => {
        if (window.confirm(`删除「${org.name}」？`))
          void merge.run(async () => { await removeRecord(path); onSaved(""); }, "机构已删除");
      }}>删除机构</button>
    </div>}
  </section></div>;
}

export function Organizations() {
  const { data, error, busy, refresh } = useLoad<Items<Org>>("/api/orgs");
  const [selected, setSelected] = useState("");
  const [creating, setCreating] = useState(false);
  const [revision, setRevision] = useState(0);
  const [mode, setMode] = useState<"edit" | "merge" | null>(null);
  const [filter, setFilter] = useState("");
  const [category, setCategory] = useState("tree");
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const orgs = data?.items ?? [];
  const byId = new Map(orgs.map((node) => [node.id, node]));
  const byParent = new Map<string | null, Org[]>();
  for (const node of orgs) {
    const parent = node.parent_id ?? node.region_id;
    byParent.set(parent, [...(byParent.get(parent) ?? []), node]);
  }
  const term = filter.trim().toLowerCase();
  const visible = new Set<string>();
  if (term) for (const node of orgs) {
    if (![node.name, ...node.aliases].some((name) => name.toLowerCase().includes(term))) continue;
    let parent: Org | undefined = node;
    while (parent && !visible.has(parent.id)) {
      visible.add(parent.id);
      parent = byId.get(parent.parent_id ?? parent.region_id ?? "");
    }
  }
  function branch(nodes: Org[]) {
    return <ul className="org-branch">{nodes.filter((node) => !term || visible.has(node.id)).map((node) => {
      const children = (byParent.get(node.id) ?? []).filter((child) => !term || visible.has(child.id));
      const expanded = children.length > 0 && (Boolean(term) || !collapsed.has(node.id));
      const Icon = node.node_type === "region" ? Folder : Building2;
      return <li key={node.id}>
        <div className={`tree-row${selected === node.id ? " selected" : ""}`}>
          {children.length > 0 && !term && <button type="button" className="tree-toggle"
            aria-label={`${expanded ? "折叠" : "展开"} ${node.name}`} aria-expanded={expanded}
            onClick={() => setCollapsed((current) => {
              const next = new Set(current);
              if (next.has(node.id)) next.delete(node.id); else next.add(node.id);
              return next;
            })}>{expanded ? <ChevronDown size={16} /> : <ChevronRight size={16} />}</button>}
          <button className="tree-node" type="button" aria-pressed={selected === node.id}
            onClick={() => {
              if (selected !== node.id || creating) setMode(null);
              setSelected(node.id);
              setCreating(false);
            }}>
            <Icon size={17} aria-hidden="true" />
            <span>{node.name}</span><small>{node.region_level ? label(regions, node.region_level) : label(types, node.node_type)}</small>
          </button>
        </div>
        {expanded && branch(children)}
      </li>;
    })}</ul>;
  }
  const root = byParent.get(null) ?? [];
  const special = ["school", "soe_or_other"];
  const visibleRoots = root.filter((node) => {
    if (term) return visible.has(node.id);
    return category === "tree" ? !special.includes(node.node_type) : node.node_type === category;
  });
  const active = byId.get(selected);
  const lineage = active?.lineage_group_id
    ? orgs.filter((node) => active.lineage_group_id === node.lineage_group_id) : [];
  return <div className="stack">
    <header className="page-title"><h1>机构树治理</h1></header>
    <Loading busy={busy} error={error} />
    {data && <div className="record-split">
      <section className="panel records-panel org-tree" aria-label="标准机构与行政区划">
        <div className="org-tree-head stack">
          <h2>标准机构与区划树 <span className="numeric">({orgs.length})</span></h2>
          <div className="org-tree-tools">
            <label className="tree-search"><Search size={17} aria-hidden="true" />
              <ImeInput type="search" aria-label="查找机构" placeholder="标准名称或历史别名" value={filter}
                onValueChange={setFilter} />
            </label>
            <button type="button" className="button primary" onClick={() => {
              setSelected(""); setCreating(true); setMode("edit"); setRevision((n) => n + 1);
            }}><Plus size={17} aria-hidden="true" /> 新建机构</button>
          </div>
          {!term && <div className="records-controls">
            {[{ key: "tree", title: "党政区划树" }, ...special.filter((kind) => root.some((node) => node.node_type === kind))
              .map((kind) => ({ key: kind, title: label(types, kind) }))].map(({ key, title }) =>
              <button type="button" key={key} className="chip" aria-pressed={category === key}
                onClick={() => setCategory(key)}>{title}</button>)}
          </div>}
        </div>
        <div className="org-tree-body">
          {visibleRoots.length > 0 ? branch(visibleRoots) :
            <p className="muted">{term ? "没有符合条件的机构。" : "还没有机构或行政区划。"}</p>}
        </div>
      </section>
      <div className="stack org-details">
        {active && <>
          <section className="panel stack records-panel" aria-label="机构属性">
            <div className="record-heading">
              <div className="records-controls"><h2>{active.name}</h2><span className="badge rank-badge">{label(types, active.node_type)}</span></div>
              <div className="records-controls">
                <button type="button" className="button secondary" aria-expanded={mode === "edit"}
                  onClick={() => setMode(mode === "edit" ? null : "edit")}>编辑属性</button>
                <button type="button" className="button secondary" aria-expanded={mode === "merge"}
                  onClick={() => setMode(mode === "merge" ? null : "merge")}>合并或删除</button>
              </div>
            </div>
            <dl className="facts org-facts">
              <div><dt>所属行政区划</dt><dd>{byId.get(active.region_id ?? "")?.name ?? "未指定"}</dd></div>
              <div><dt>上级节点</dt><dd>{byId.get(active.parent_id ?? "")?.name ?? "无"}</dd></div>
              <div><dt>机构类别</dt><dd>{label(categories, active.org_category)}</dd></div>
              <div><dt>行政层级</dt><dd>{ranks[active.admin_level] ?? "未知"}</dd></div>
            </dl>
          </section>
          {mode === null && <>
            <section className="panel stack records-panel">
              <h2>机构别名归一化词典</h2>
              {active.aliases.length ? <div className="records-controls">
                {active.aliases.map((alias) => <span key={alias} className="chip">{alias}</span>)}
              </div> : <p className="muted">尚未设置别名。</p>}
            </section>
            <section className="panel stack records-panel">
              <h2><GitMerge size={18} aria-hidden="true" /> 历史沿革</h2>
              {active.lineage_group_id ? <>
                <p>{active.lineage_group_id}</p>
                <div className="records-controls">{lineage.map((node) => <button key={node.id} type="button"
                  aria-pressed={node.id === selected} className="chip" onClick={() => setSelected(node.id)}>{node.name}</button>)}</div>
              </> : <p className="muted">尚未绑定沿革组。</p>}
            </section>
            <OrgAppointments org={active} />
          </>}
        </>}
        {(active || creating) && <OrgEditor key={`${selected}-${revision}`} org={active} orgs={orgs} mode={mode}
          onSaved={(id) => {
            if (id !== selected) setMode(null);
            setSelected(id);
            setCreating(false);
            refresh();
          }} />}
        {!active && !creating && orgs.length > 0 && <section className="panel records-panel">
          <p className="muted">从左侧树中选择机构查看详情。</p>
        </section>}
      </div>
    </div>}
  </div>;
}
