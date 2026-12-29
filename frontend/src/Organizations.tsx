import { useState } from "react";
import { type Items, type Org, Options, OrgOptions, Loading, NameList, RecordForm, editPatch, field,
  nullable, numeric, listField, removeRecord, saveRecord, useAction, useLoad, label } from "./recordUi";

const types = { region: "行政区划", org: "机构", leadership_body: "领导班子",
  school: "高校与党校", soe_or_other: "国企与事业单位" };
const regions = { country: "国家／中央", province: "省", city: "地级市", county: "县区" };
const categories = { party_committee: "党委", government: "政府", hub_office: "中枢办公厅",
  org_dept: "组织", discipline: "纪检", politics_law: "政法", finance_econ: "财经",
  legislature_cppcc: "人大政协", training: "党校培训", other: "其他" };

function OrgEditor({ org, orgs, onSaved }: { org?: Org; orgs: Org[]; onSaved: (id: string) => void }) {
  const [baseline, setBaseline] = useState(org);
  const [kind, setKind] = useState(org?.node_type ?? "org");
  const [formRevision, setFormRevision] = useState(0);
  const action = useAction();
  const others = orgs.filter((node) => node.id !== org?.id);
  const path = org ? `/api/orgs/${org.id}` : "/api/orgs";
  return <section className="panel stack records-panel">
    <h2>{org ? org.name : "新建机构或区划"}</h2>
    {action.message}
    <RecordForm key={formRevision} button={org ? "保存机构" : "创建机构"} busy={action.busy} submit={(data) => void action.run(async () => {
      const values = {
        name: field(data, "name"), node_type: kind, parent_id: nullable(data, "parent"),
        region_id: nullable(data, "region"), region_level: nullable(data, "level"),
        org_category: field(data, "category"), admin_level: numeric(data, "rank") ?? 0,
        aliases: listField(data, "aliases"), lineage_group_id: nullable(data, "lineage"),
      };
      const payload = baseline
        ? editPatch({
          ...baseline, name: baseline.name.trim(), lineage_group_id: baseline.lineage_group_id?.trim() || null,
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
    </RecordForm>
    {org && <details>
      <summary>合并或删除</summary>
      <RecordForm className="stack" button="合并到目标" busy={action.busy} submit={(data) => {
        const target = others.find((node) => node.id === field(data, "target"));
        if (target && window.confirm(`将「${org.name}」合并至「${target.name}」并迁移关联履历？`)) {
          void action.run(async () => {
            await saveRecord(path + "/merge", { target_id: target.id });
            onSaved(target.id);
          });
        }
      }}>
        <label>保留的目标机构<select name="target" required>
          <OrgOptions orgs={others.filter((node) => node.region_level === org.region_level)} empty="请选择" />
        </select></label>
      </RecordForm>
      <button className="button danger" type="button" disabled={action.busy} onClick={() => {
        if (window.confirm(`删除「${org.name}」？`))
          void action.run(async () => { await removeRecord(path); onSaved(""); }, "机构已删除");
      }}>删除机构</button>
    </details>}
  </section>;
}

export function Organizations() {
  const { data, error, busy, refresh } = useLoad<Items<Org>>("/api/orgs");
  const [selected, setSelected] = useState("");
  const [creating, setCreating] = useState(false);
  const [revision, setRevision] = useState(0);
  const orgs = data?.items ?? [];
  const byParent = new Map<string | null, Org[]>();
  for (const node of orgs) {
    const parent = node.parent_id ?? node.region_id;
    byParent.set(parent, [...(byParent.get(parent) ?? []), node]);
  }
  function branch(nodes: Org[]) {
    return <ul className="org-branch">{nodes.map((node) => {
      const children = byParent.get(node.id) ?? [];
      return <li key={node.id}>
        <button className="tree-node" type="button" aria-pressed={selected === node.id}
          onClick={() => { setSelected(node.id); setCreating(false); }}>
          <span>{node.name}</span><small>{label(regions, node.region_level ?? "") === "未知"
            ? label(types, node.node_type) : label(regions, node.region_level ?? "")}</small>
        </button>
        {children.length > 0 && branch(children)}
      </li>;
    })}</ul>;
  }
  const root = byParent.get(null) ?? [];
  const special = ["school", "soe_or_other"];
  const active = orgs.find((org) => org.id === selected);
  return <div className="stack">
    <header className="record-heading"><h1>机构树</h1><button className="button primary" onClick={() => {
      setSelected(""); setCreating(true); setRevision((n) => n + 1);
    }}>新建机构</button></header>
    <Loading busy={busy} error={error} />
    {data && <div className="record-split">
      <section className="panel stack records-panel" aria-label="标准机构与行政区划">
        {orgs.length === 0 ? <p className="muted">还没有机构或行政区划。</p> : <>
          {branch(root.filter((node) => !special.includes(node.node_type)))}
          {special.map((kind) => {
            const nodes = root.filter((node) => node.node_type === kind);
            return nodes.length > 0 && <section key={kind}><h3>{label(types, kind)}</h3>{branch(nodes)}</section>;
          })}
        </>}
      </section>
      {(active || creating) && <OrgEditor key={`${selected}-${revision}`} org={active} orgs={orgs}
        onSaved={(id) => { setSelected(id); setCreating(false); refresh(); }} />}
    </div>}
  </div>;
}
