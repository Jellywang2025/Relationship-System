import { useState } from "react";
import {
  type Archive, type Group, type Org, type Profile, type Tenure, dateLabel, field, kinds, label,
  nullable, numeric, Options, OrgOptions, ranks, RecordForm, removeRecord, roles, saveRecord, useAction,
} from "./recordUi";

function TenureForm({ path, tenure, orgs, groups, sources, onSaved }: {
  path: string; tenure?: Tenure; orgs: Org[]; groups: Group[]; sources: Archive[]; onSaved: () => void;
}) {
  const action = useAction();
  const [current, setCurrent] = useState(tenure?.is_current ?? false);
  const [groupSelection, setGroupSelection] = useState<string | null>(null);
  const originalStart = tenure?.start_ym ? dateLabel(tenure.start_ym, tenure.start_precision) : "";
  const originalEnd = tenure?.end_ym ? dateLabel(tenure.end_ym, tenure.end_precision) : "";
  return <div className="stack">{action.message}
    <RecordForm busy={action.busy} button={tenure ? "保存履历" : "添加履历"} submit={(data, form) =>
      void action.run(async () => {
        const fields = {
          title: field(data, "title"), record_kind: field(data, "kind"), raw_org_name: nullable(data, "rawOrg"),
          org_node_id: nullable(data, "org"),
          ...(!tenure || field(data, "start") !== originalStart ? { start_ym: numeric(data, "start") } : {}),
          ...(!tenure || field(data, "end") !== originalEnd ? { end_ym: numeric(data, "end") } : {}),
          is_current: current, rank_level: numeric(data, "rank"), role_type: field(data, "role"),
          explicit_principal_name: nullable(data, "principal"), raw_date_text: nullable(data, "rawDate"),
          is_concurrent: data.has("concurrent"), is_acting: data.has("acting"),
          source_quote: nullable(data, "quote"), source_doc_id: nullable(data, "source"),
          ...(!tenure || groupSelection !== null ? { tenure_group_id: groupSelection || null } : {}),
        };
        await saveRecord(tenure ? path + "/" + tenure.id : path, fields, tenure ? "PATCH" : "POST");
        if (!tenure) { form.reset(); setCurrent(false); }
        setGroupSelection(null);
        onSaved();
      })}>
      <label>职务或学习内容<input name="title" required maxLength={256} defaultValue={tenure?.title} /></label>
      <label>经历类型<select name="kind" defaultValue={tenure?.record_kind ?? "employment"}><Options values={kinds} /></select></label>
      <label>原机构名<input name="rawOrg" maxLength={256} defaultValue={tenure?.raw_org_name ?? ""} /></label>
      <label>标准机构<select name="org" defaultValue={tenure?.org_node_id ?? ""}><OrgOptions orgs={orgs} /></select></label>
      <label>开始年月<input name="start" inputMode="numeric" pattern="[0-9]{4}(-[0-9]{2})?" placeholder="YYYY 或 YYYY-MM"
        defaultValue={originalStart} /></label>
      <label>结束年月<input name="end" inputMode="numeric" pattern="[0-9]{4}(-[0-9]{2})?" placeholder="YYYY 或 YYYY-MM"
        disabled={current} defaultValue={originalEnd} /></label>
      <label>日期原文<input name="rawDate" maxLength={256} defaultValue={tenure?.raw_date_text ?? ""} /></label>
      <label>行政级别<select name="rank" defaultValue={tenure?.rank_level ?? 0}>
        {ranks.map((rank, index) => <option key={rank} value={index}>{rank}</option>)}
      </select></label>
      <label>职务角色<select name="role" defaultValue={tenure?.role_type ?? "other"}><Options values={roles} /></select></label>
      <label>原文明示服务对象<input name="principal" maxLength={256} defaultValue={tenure?.explicit_principal_name ?? ""} /></label>
      <label>任期组<select name="group" value={groupSelection ?? tenure?.tenure_group_id ?? ""}
        onChange={(event) => setGroupSelection(event.target.value)}>
        <option value="">未分组</option>{groups.map((group) => <option key={group.id} value={group.id}>
          {group.label ?? `任期组 · ${ranks[group.max_rank_level]}`}
        </option>)}
      </select></label>
      <label>原始资料<select name="source" defaultValue={tenure?.source_doc_id ?? ""}>
        <option value="">未指定</option>{sources.map((source) => <option key={source.id} value={source.id}>
          {source.source_note || source.raw_text.slice(0, 30)}
        </option>)}
      </select></label>
      <label className="whole">原文摘录<textarea name="quote" rows={2} maxLength={100000} defaultValue={tenure?.source_quote ?? ""} /></label>
      <div className="whole records-controls">
        <label className="check-row"><input type="checkbox" checked={current} onChange={(event) => setCurrent(event.target.checked)} />至今</label>
        <label className="check-row"><input type="checkbox" name="concurrent" defaultChecked={tenure?.is_concurrent} />兼职</label>
        <label className="check-row"><input type="checkbox" name="acting" defaultChecked={tenure?.is_acting} />代理或挂职</label>
      </div>
    </RecordForm>
    {tenure && <button type="button" className="button danger record-add" disabled={action.busy} onClick={() => {
      if (window.confirm(`删除「${tenure.title}」这条履历？`))
        void action.run(async () => { await removeRecord(path + "/" + tenure.id); onSaved(); }, "履历已删除");
    }}>删除履历</button>}
  </div>;
}

function GroupEditor({ path, group, tenures, refresh }: {
  path: string; group?: Group; tenures: Tenure[]; refresh: () => void;
}) {
  const action = useAction();
  return <details><summary>{group ? group.label || "编辑任期组" : "新建任期组"}</summary>
    {action.message}
    <RecordForm button={group ? "保存分组" : "建立分组"} busy={action.busy} submit={(data, form) => void action.run(async () => {
      await saveRecord(group ? path + "/" + group.id : path, {
        label: nullable(data, "label"), rank_override: numeric(data, "rank"), tenure_ids: data.getAll("tenure"),
      }, group ? "PATCH" : "POST");
      if (!group) form.reset();
      refresh();
    })}>
      <label>任期组名称<input name="label" maxLength={256} defaultValue={group?.label ?? ""} /></label>
      <label>人工修正级别<select name="rank" defaultValue={group?.rank_override ?? ""}>
        <option value="">按组内最高级别</option>{ranks.map((rank, index) => <option key={rank} value={index}>{rank}</option>)}
      </select></label>
      <fieldset className="whole">
        <legend>组内履历</legend>
        {tenures.map((row) => <label key={row.id} className="check-row">
          <input type="checkbox" name="tenure" value={row.id} defaultChecked={!!group && row.tenure_group_id === group.id} />
          {row.title} · {dateLabel(row.start_ym, row.start_precision)}
        </label>)}
      </fieldset>
    </RecordForm>
    {group && <button type="button" className="button secondary" disabled={action.busy}
      onClick={() => void action.run(async () => { await removeRecord(path + "/" + group.id); refresh(); }, "已解散分组")}>
      解散分组
    </button>}
  </details>;
}

export function Career({ profile, orgs, sources, refresh }: {
  profile: Profile; orgs: Org[]; sources: Archive[]; refresh: () => void;
}) {
  const [ascending, setAscending] = useState(false);
  const [grouped, setGrouped] = useState(false);
  const tenures = ascending ? [...profile.tenures].reverse() : profile.tenures;
  const path = `/api/officials/${profile.id}`;
  function renderTenure(row: Tenure) {
    const org = orgs.find((item) => item.id === row.org_node_id)?.name ?? row.raw_org_name;
    return <details key={row.id} className="tenure-item">
      <summary><span>{row.title}</span><small>
        <span className="numeric">{dateLabel(row.start_ym, row.start_precision)} 至 {
          row.is_current ? "今" : dateLabel(row.end_ym, row.end_precision)}</span>
        {org && ` · ${org}`} · {label(kinds, row.record_kind)} · {ranks[row.rank_level]}</small></summary>
      <TenureForm path={path + "/tenures"} tenure={row} orgs={orgs} groups={profile.tenure_groups}
        sources={sources} onSaved={refresh} />
    </details>;
  }
  const groups = new Map(profile.tenure_groups.map((group) => [group.id, group]));
  const byPeriod = new Map<string, Tenure[]>();
  for (const tenure of tenures) {
    const groupId = tenure.tenure_group_id || tenure.id;
    byPeriod.set(groupId, [...(byPeriod.get(groupId) ?? []), tenure]);
  }
  return <section className="panel stack records-panel">
    <div className="record-heading"><h2>履历时间线</h2><div className="records-controls">
      <label>顺序<select value={ascending ? "asc" : "desc"} onChange={(event) => setAscending(event.target.value === "asc")}>
        <option value="desc">时间倒序</option><option value="asc">时间正序</option>
      </select></label>
      <label>展示<select value={grouped ? "groups" : "detail"} onChange={(event) => setGrouped(event.target.value === "groups")}>
        <option value="detail">全部明细</option><option value="groups">折叠任期组</option>
      </select></label>
    </div></div>
    {!tenures.length && <p className="muted">还没有履历。</p>}
    <div className="career-line">{grouped ? [...byPeriod].map(([id, entries]) => {
      const group = groups.get(id);
      return group ? <details key={id} className="tenure-item">
        <summary>{group.label || "任期组"} · {entries.length} 段经历 · {ranks[group.max_rank_level]}</summary>
        {entries.map(renderTenure)}
      </details> : entries.map(renderTenure);
    }) : tenures.map(renderTenure)}</div>
    <details><summary>新增履历</summary>
      <TenureForm path={path + "/tenures"} orgs={orgs} groups={profile.tenure_groups} sources={sources} onSaved={refresh} />
    </details>
    {!!tenures.length && <details><summary>维护任期组</summary>
      <GroupEditor path={path + "/tenure-groups"} tenures={profile.tenures} refresh={refresh} />
      {profile.tenure_groups.map((group) => <GroupEditor key={`${group.id}-${profile.tenures
        .filter((row) => row.tenure_group_id === group.id).map((row) => row.id).join(",")}`}
        path={path + "/tenure-groups"} group={group} tenures={profile.tenures} refresh={refresh} />)}
    </details>}
  </section>;
}
