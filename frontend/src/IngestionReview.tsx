import { AlertTriangle, CalendarDays, CheckCircle2, Landmark } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { explain, requestJson } from "./api";
import {
  dateLabel, dateRange, profileStatuses, recordKinds, taskPath,
  type Detail, type Draft, type Organization, type Profile, type ProfileEvidence, type ReviewRow,
} from "./ingestionApi";
import { ranks, roles, useLoad, type Education, type Items } from "./recordUi";
import { Feedback } from "./Workspace";
import { ImeForm, ImeInput, ImeTextarea } from "./ime";

type EditedRow = ReviewRow & {
  key: number; remember_alias?: boolean; newOrg?: string; region?: string; group?: string;
  confirm_date_evidence?: boolean;
  confirm_role_change?: boolean;
  principalEdited?: boolean;
  rankEdited?: boolean;
};
type Choice = "new" | string;
type ProfileValues = Omit<Profile, "name">;
const profileLabels = {
  birth_ym: "出生年月", current_status: "人物状态", gender: "性别", ethnicity: "民族",
  hometown_region_id: "籍贯", education: "教育经历",
} satisfies Record<keyof ProfileValues, string>;
const profileKeys = Object.keys(profileLabels) as (keyof ProfileValues)[];
const emptyEducation: Education = { school: "", major: null, start_year: null, end_year: null, degree: null };
const stages: Record<string, string> = {
  added: "新增", closed: "补全结束时间", same: "无变动",
  canonicalized: "补全标准机构",
  role_update: "角色待确认",
  rank_update: "职级更新",
  unresolved_org: "需确认标准机构",
  ambiguous: "多条履历匹配", manual: "已有人工修订", conflict: "已有履历冲突",
};
const vacantRow: ReviewRow = {
  record_kind: "employment", raw_org_name: null, title: "", start_ym: null, end_ym: null,
  is_current: false, raw_date_text: null, is_concurrent: false, is_acting: false, role_type: "other",
  rank_level: 0, explicit_principal_name: null, source_quote: "", org_node_id: null,
};
const dateEvidenceFields = [
  "record_kind", "raw_org_name", "org_node_id", "newOrg", "region", "title",
  "start_ym", "end_ym", "is_current", "source_quote",
] as const;
const roleEvidenceFields = ["role_type", "explicit_principal_name", "is_acting", "is_concurrent"] as const;
const tenureIdentityFields = ["record_kind", "raw_org_name", "org_node_id", "title", "start_ym"] as const;

function changeRow(row: EditedRow, change: Partial<EditedRow>): EditedRow {
  const updated = { ...row, ...change };
  const dateChanged = dateEvidenceFields.some((field) => row[field] !== updated[field]);
  if (dateChanged) {
    updated.confirm_date_evidence = false;
  }
  if (dateChanged || roleEvidenceFields.some((field) => row[field] !== updated[field])) {
    updated.confirm_role_change = false;
  }
  if (dateChanged || row.rank_level !== updated.rank_level || row.group !== updated.group ||
    row.is_concurrent !== updated.is_concurrent) updated.group_preview = undefined;
  if (!updated.rankEdited && ["record_kind", "raw_org_name", "org_node_id", "newOrg", "title",
    "source_quote", "role_type", "is_acting"].some((field) => field in change)) updated.rank_level = 0;
  return updated;
}

function DateEdit({ title, value, change, disabled, yearOnly = false }: {
  title: string; value: number | null; change: (value: number | null) => void; disabled?: boolean; yearOnly?: boolean;
}) {
  const maxLength = yearOnly ? 4 : 6;
  return <label>{title}<ImeInput inputMode="numeric" maxLength={maxLength}
    pattern={yearOnly ? undefined : "[0-9]{4}([0-9]{2})?"} placeholder={yearOnly ? undefined : "年份或年月"}
    disabled={disabled} value={value === null ? "" : String(value)} onValueChange={(text) => {
      const digits = text.replace(/[０-９]/gu, (digit) => String(digit.charCodeAt(0) - 0xff10));
      if (/^\d*$/.test(digits) && digits.length <= maxLength) change(digits === "" ? null : Number(digits));
    }} /></label>;
}

function educationLabel(row: Education) {
  return [row.school, row.major, row.degree, row.start_year, row.end_year].filter(Boolean).join(" · ");
}

function regionLabel(org: Pick<Organization, "name" | "parent_id">, orgs: Map<string, Organization>): string {
  const parent = org.parent_id ? orgs.get(org.parent_id) : undefined;
  return parent ? regionLabel(parent, orgs) + " / " + org.name : org.name;
}

function PortraitEdit({ profile, evidence, regions, suggested, edit }: {
  profile: Profile; evidence: ProfileEvidence; regions: Map<string, Organization>;
  suggested: Draft["hometown_choices"];
  edit: (profile: Partial<ProfileValues>, evidence?: Partial<ProfileEvidence>) => void;
}) {
  const changeEducation = (index: number, row: Education, quote: string | null) => edit({
    education: profile.education.map((item, i) => i === index ? row : item),
  }, { education_quotes: profile.education.map((_, i) => i === index ? quote : evidence.education_quotes[i] ?? null) });
  return <>
    <div className="ingest-fields">
      <label>性别<ImeInput value={profile.gender ?? ""} maxLength={256}
        onValueChange={(text) => edit({ gender: text || null })} /></label>
      <label>性别原文<ImeInput value={evidence.gender_quote ?? ""} maxLength={1800}
        onValueChange={(text) => edit({ gender: profile.gender }, { gender_quote: text || null })} /></label>
      <label>民族<ImeInput value={profile.ethnicity ?? ""} maxLength={256}
        onValueChange={(text) => edit({ ethnicity: text || null })} /></label>
      <label>民族原文<ImeInput value={evidence.ethnicity_quote ?? ""} maxLength={1800}
        onValueChange={(text) => edit({ ethnicity: profile.ethnicity }, { ethnicity_quote: text || null })} /></label>
      <label>原文籍贯<ImeInput value={evidence.hometown_text ?? ""} maxLength={256}
        onValueChange={(text) => edit({ hometown_region_id: null }, { hometown_text: text || null })} /></label>
      <label>籍贯原文<ImeInput value={evidence.hometown_quote ?? ""} maxLength={1800}
        onValueChange={(text) => edit({ hometown_region_id: profile.hometown_region_id },
          { hometown_quote: text || null })} /></label>
      <label>标准籍贯<select value={profile.hometown_region_id ?? ""}
        onChange={(event) => edit({ hometown_region_id: event.target.value || null })}>
        <option value="">暂不记录</option>
        {suggested.length > 0 && <optgroup label="与原文相符的区划">
          {suggested.map((org) => <option key={org.id} value={org.id}>
            {regionLabel(regions.get(org.id) ?? org, regions)}
          </option>)}
        </optgroup>}
        {[...regions.values()].filter((org) => !suggested.some((item) => item.id === org.id))
          .map((org) => <option key={org.id} value={org.id}>{regionLabel(org, regions)}</option>)}
      </select></label>
    </div>
    <details className="ingest-row-edit">
      <summary>教育经历{profile.education.length > 0 ? " · " + profile.education.length + " 项" : ""}</summary>
      {profile.education.map((row, index) => {
        const quote = evidence.education_quotes[index] ?? null;
        return <div className="ingest-row-edit" key={index}>
          <div className="ingest-fields">
            <label>院校<ImeInput value={row.school} maxLength={256}
              onValueChange={(text) => changeEducation(index, { ...row, school: text }, quote)} /></label>
            {([["major", "专业"], ["degree", "学历"]] as const).map(([field, label]) => <label key={field}>
              {label}<ImeInput value={row[field] ?? ""} maxLength={256}
                onValueChange={(text) => changeEducation(index, { ...row, [field]: text || null }, quote)} />
            </label>)}
            {([["start_year", "入学年份"], ["end_year", "毕业年份"]] as const).map(([field, label]) =>
              <DateEdit key={field} title={label} yearOnly value={row[field]}
                change={(year) => changeEducation(index, { ...row, [field]: year }, quote)} />)}
          </div>
          <label>教育原文<ImeTextarea value={quote ?? ""} rows={2} maxLength={1800}
            onValueChange={(text) => changeEducation(index, row, text || null)} /></label>
          <button className="button subtle" type="button" onClick={() => edit({
            education: profile.education.filter((_, i) => i !== index),
          }, { education_quotes: evidence.education_quotes.filter((_, i) => i !== index) })}>移除此项</button>
        </div>;
      })}
      <button className="button secondary" type="button" disabled={profile.education.length >= 100}
        onClick={() => edit({ education: [...profile.education, emptyEducation] },
          { education_quotes: [...evidence.education_quotes, null] })}>添加教育经历</button>
    </details>
  </>;
}

function OrganizationEdit({ row, organizations, edit }: {
  row: EditedRow; organizations: Organization[]; edit: (change: Partial<EditedRow>) => void;
}) {
  return <>
    <label>标准机构<select value={row.newOrg !== undefined ? "new" : row.org_node_id ?? ""}
      onChange={(event) => {
        const value = event.target.value;
        if (value === "new") edit({ newOrg: row.raw_org_name ?? "", org_node_id: null, remember_alias: false });
        else edit({ newOrg: undefined, org_node_id: value || null, remember_alias: false });
      }}>
      <option value="">保留原始机构名</option>
      {organizations.map((org) => <option key={org.id} value={org.id}>{org.name}</option>)}
      <option value="new">新建标准机构</option>
    </select></label>
    {row.newOrg !== undefined && <>
      <label>标准机构名称<ImeInput required maxLength={256} value={row.newOrg}
        onValueChange={(text) => edit({ newOrg: text })} /></label>
      <label>所属行政区划<select required value={row.region ?? ""}
        onChange={(event) => edit({ region: event.target.value })}>
        <option value="">请选择</option>
        {organizations.filter((org) => org.node_type === "region").map((org) =>
          <option key={org.id} value={org.id}>{org.name}</option>)}
      </select></label>
    </>}
    {(row.org_node_id || row.newOrg !== undefined) && row.raw_org_name &&
      <label className="ingest-check"><input type="checkbox" checked={row.remember_alias ?? false}
        onChange={(event) => edit({ remember_alias: event.target.checked })} />记住原始机构简称</label>}
  </>;
}

function EditRow({ row, organizations, edit, remove, canGroup, merging, existingRank }: {
  row: EditedRow; organizations: Organization[]; edit: (change: Partial<EditedRow>) => void;
  remove: () => void; canGroup: boolean; merging: boolean; existingRank?: number | null;
}) {
  const [editOpen, setEditOpen] = useState(!row.title || !row.source_quote);
  return <details className="ingest-row-edit" open={editOpen}
    onToggle={(event) => setEditOpen(event.currentTarget.open)}>
    <summary>编辑 {row.title || "新增履历"}</summary>
    {editOpen && <><div className="ingest-fields">
      <label>记录类别<select value={row.record_kind} onChange={(event) => {
        const record_kind = event.target.value as ReviewRow["record_kind"];
        edit({ record_kind, role_type: record_kind === "employment" ? "other" : "student" });
      }}>{Object.entries(recordKinds).map(([value, label]) =>
        <option key={value} value={value}>{label}</option>)}</select></label>
      <label>原始机构名<ImeInput value={row.raw_org_name ?? ""} maxLength={256}
        onValueChange={(text) => edit({ raw_org_name: text || null })} /></label>
      <label>职务或学习内容<ImeInput value={row.title} required maxLength={256}
        onValueChange={(text) => edit({ title: text })} /></label>
      <OrganizationEdit row={row} organizations={organizations} edit={edit} />
      <DateEdit title="开始年月" value={row.start_ym} change={(start_ym) => edit({ start_ym })} />
      <DateEdit title="结束年月" value={row.end_ym} disabled={row.is_current}
        change={(end_ym) => edit({ end_ym })} />
      <label className="ingest-check"><input type="checkbox" checked={row.is_current}
        onChange={(event) => edit({ is_current: event.target.checked, end_ym: null })} />原文明确至今</label>
      <label className="ingest-check"><input type="checkbox" checked={row.is_concurrent}
        onChange={(event) => edit({ is_concurrent: event.target.checked })} />同期兼职</label>
      <label className="ingest-check"><input type="checkbox" checked={row.is_acting}
        onChange={(event) => edit({ is_acting: event.target.checked })} />代理或挂职</label>
      <label>明确服务对象<ImeInput value={row.explicit_principal_name ?? ""} maxLength={256}
        onValueChange={(text) => edit({
          explicit_principal_name: text || null, confirm_role_change: false,
          principalEdited: true,
        })} /></label>
      {row.record_kind === "employment" && <label>任职角色<select value={row.role_type}
        onChange={(event) => edit({ role_type: event.target.value, confirm_role_change: false })}>
        {Object.entries(roles).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>}
      {merging && <label className="ingest-check"><input type="checkbox"
        checked={row.confirm_role_change ?? false}
        onChange={(event) => edit({ confirm_role_change: event.target.checked })} />
        确认更新既有任职的角色</label>}
      <label>人工级别<input type="number" min={0} max={11}
        value={row.rankEdited ? row.rank_level : existingRank ?? row.rank_level}
        onChange={(event) => edit({ rank_level: Number(event.target.value), rankEdited: true })} /></label>
      {canGroup && <label>手动任期组<select value={row.group ?? ""} onChange={(event) => edit({
        group: event.target.value || undefined,
      })}><option value="">自动处理</option>
        {Array.from({ length: 10 }, (_, index) => String(index + 1)).map((group) =>
          <option key={group} value={group}>任期组 {group}</option>)}
      </select></label>}
    </div>
    <label>原文摘录<ImeTextarea required value={row.source_quote} rows={2} maxLength={1800}
      onValueChange={(text) => edit({ source_quote: text })} /></label>
    <label className="ingest-check"><input type="checkbox" checked={row.confirm_date_evidence ?? false}
      onChange={(event) => edit({ confirm_date_evidence: event.target.checked })} />
      已人工核对这段履历的日期与出处</label>
    <button className="button subtle" type="button" onClick={remove}>从本次审核移除</button>
    </>}
  </details>;
}

export function IngestionReview({ task, busy, next, submit }: {
  task: Detail; busy: boolean; next?: string; submit: (action: string, body?: object) => void;
}) {
  const draft = task.draft;
  const [official, setOfficial] = useState(draft?.official ?? {
    name: task.input_name ?? "", birth_ym: null, current_status: null,
    gender: null, ethnicity: null, hometown_region_id: null, education: [],
  });
  const [evidence, setEvidence] = useState<ProfileEvidence>(draft?.profile_evidence ?? { education_quotes: [] });
  const [rows, setRows] = useState<EditedRow[]>((draft?.tenures ?? []).map((row, key) => ({ ...row, key })));
  const [tenureEditorOpen, setTenureEditorOpen] = useState(() => rows.some((row) => !row.title || !row.source_quote));
  const nextKey = useRef(rows.length);
  const [decision, decide] = useState<{ name: string; choice: Choice }>();
  const [profileConfirmed, confirmProfile] = useState<Partial<ProfileValues>>({});
  const [archiveDiff, setArchiveDiff] = useState<{ id: string; rows: ReviewRow[] }>();
  const [diffError, setDiffError] = useState("");
  const [groupRanks, setGroupRanks] = useState<Record<string, number | null>>({});
  const orgs = useLoad<Items<Organization>>("/api/orgs");
  const organizations = orgs.data?.items ?? [];
  const regions = new Map(organizations.filter((org) => org.node_type === "region").map((org) => [org.id, org]));
  const groups = [...new Set(rows.map((row) => row.group).filter((group) => group !== undefined))];
  const includesGroup = (row: EditedRow) => row.group_preview &&
    row.group_preview.rows.length > 1 && row.group_preview.rows.every((key) =>
      rows.some((member) => member.key === key && member.group_preview &&
        (!target || diff[key]?.change === "added")));
  const taskId = task.id;
  const lookup = useLoad<Detail>(
    official.name.trim() && official.name !== draft?.official.name
      ? taskPath(taskId) + "?candidate_name=" + encodeURIComponent(official.name.trim()) : null,
    200,
  );
  const matches: Draft["matches"] = lookup.data?.review_matches ?? draft?.matches ?? [];
  const choice = decision?.name === official.name ? decision.choice :
    draft && official.name === draft.official.name && !matches.length ? "new" : undefined;
  const target = choice && choice !== "new" ? choice : undefined;
  const diff = archiveDiff && archiveDiff.id === target ? archiveDiff.rows : [];
  const existingProfile = matches.find((person) => person.id === target);
  const educationAdditions = official.education.filter((row) => !existingProfile?.education.some((old) =>
    (Object.keys(emptyEducation) as (keyof Education)[]).every((field) => row[field] === old[field])));
  const profileChanges = profileKeys.filter((key) => existingProfile && (key === "education"
    ? educationAdditions.length > 0 : official[key] !== null && official[key] !== existingProfile[key]));

  function editProfile(change: Partial<ProfileValues>, quotes?: Partial<ProfileEvidence>) {
    setOfficial((current) => ({ ...current, ...change }));
    if (quotes) setEvidence((current) => ({ ...current, ...quotes }));
    confirmProfile((current) =>
      Object.fromEntries(Object.entries(current).filter(([key]) => !(key in change))));
  }

  function profileValue(profile: Draft["matches"][number] | Profile, key: Exclude<keyof ProfileValues, "education">) {
    if (key === "birth_ym") return dateLabel(profile.birth_ym);
    if (key === "current_status") return profileStatuses[profile.current_status ?? ""] ?? "未确认";
    if (key === "hometown_region_id") {
      const region = regions.get(profile.hometown_region_id ?? "");
      return region ? regionLabel(region, regions) : "hometown" in profile ? profile.hometown ?? "未记录" : "未记录";
    }
    return profile[key] ?? "未记录";
  }

  useEffect(() => {
    if (!target) return;
    const controller = new AbortController();
    setArchiveDiff(undefined);
    setDiffError("");
    void requestJson<Detail>(taskPath(taskId) + "?official_id=" + encodeURIComponent(target), {
      signal: controller.signal,
    }).then((detail) => {
      if (!controller.signal.aborted) setArchiveDiff({ id: target, rows: detail.draft?.tenures ?? [] });
    }).catch((error) => {
      if (!controller.signal.aborted) setDiffError(explain(error));
    });
    return () => controller.abort();
  }, [target, taskId]);

  function edit(key: number, change: Partial<EditedRow>) {
    setRows((previous) => previous.map((row) => row.key === key ? changeRow(row, change) : row));
  }
  const aliases = new Map<string, { choices: Organization[]; rows: EditedRow[] }>();
  for (const row of rows) {
    if (!row.raw_org_name || !row.org_choices?.length) continue;
    const alert = aliases.get(row.raw_org_name) ?? { choices: row.org_choices, rows: [] };
    alert.rows.push(row);
    aliases.set(row.raw_org_name, alert);
  }
  const hometownPending = Boolean(evidence.hometown_text && official.hometown_region_id === null);
  const warnings = rows.filter((row) => row.date_warning).length +
    rows.filter((row) => row.principal_candidate).length + aliases.size +
    (matches.length ? 1 : 0) + (draft?.status_candidate || draft?.birth_warning ? 1 : 0) + Number(hometownPending);
  return <ImeForm onSubmit={(event) => {
    event.preventDefault();
    const tenures = rows.map((row) => ({
      record_kind: row.record_kind, raw_org_name: row.raw_org_name, title: row.title,
      start_ym: row.start_ym, end_ym: row.end_ym, is_current: row.is_current,
      raw_date_text: row.raw_date_text, is_concurrent: row.is_concurrent, is_acting: row.is_acting,
      role_type: row.explicit_principal_name && row.record_kind === "employment" ? "secretary" : row.role_type,
      rank_level: row.rank_level,
      explicit_principal_name: row.principalEdited || row.explicit_principal_name !== null
        ? row.explicit_principal_name : undefined,
      source_quote: row.source_quote, org_node_id: row.org_node_id, remember_alias: row.remember_alias ?? false,
      confirm_date_evidence: row.confirm_date_evidence ?? false,
      confirm_role_change: row.confirm_role_change ?? false,
      confirm_rank_change: Boolean(target && row.rankEdited),
      expected_rank_level: target && row.rankEdited && row.newOrg === undefined &&
        tenureIdentityFields.every((field) => row[field] === draft?.tenures[row.key]?.[field])
        ? diff[row.key]?.existing_rank_level ?? undefined : undefined,
      new_org: row.newOrg === undefined ? null : {
        name: row.newOrg, node_type: "org", parent_id: row.region, region_id: row.region,
      },
    }));
    submit("commit", {
      decision: target ? "merge" : "new", official_id: target, official, tenures,
      profile_evidence: evidence,
      expected_profile: existingProfile ? Object.fromEntries(profileChanges.filter((key) => key in profileConfirmed)
        .map((key) => [key, profileConfirmed[key]])) : undefined,
      groups: groups.map((group) => ({
        rows: rows.flatMap((row, index) => row.group === group ? [index] : []),
        rank_override: groupRanks[group] ?? null,
      })),
    });
  }}>
    <div className="ingest-review-body">
      {(matches.length > 0 || !draft || official.name !== draft.official.name) && <section className="ingest-warning">
        <h3><AlertTriangle size={17} aria-hidden="true" /> {matches.length ? "疑似重名，请选择档案" : "请选择入库方式"}</h3>
        <div className="ingest-match-options">
          {matches.map((person) => <label key={person.id} className="ingest-match">
            <input type="radio" name="person" required value={person.id} checked={choice === person.id}
              onChange={() => {
                decide({ name: official.name, choice: person.id }); confirmProfile({});
                setRows((previous) => previous.map((row) => ({ ...row, confirm_role_change: false })));
              }} />
            <span><strong>合并至 {person.name}</strong>
              <small>{dateLabel(person.birth_ym)} · {person.hometown ?? "籍贯未记录"}</small>
              {person.recent_tenures.map((row, index) => <small key={index}>
                {dateRange(row)} · {row.raw_org_name} {row.title}
              </small>)}
            </span>
          </label>)}
          <label className="ingest-match"><input type="radio" name="person" required value="new"
            checked={choice === "new"} onChange={() => decide({ name: official.name, choice: "new" })} />
            <span><strong>确认为不同人物</strong><small>新建独立档案</small></span>
          </label>
        </div>
      </section>}
      <details open={!draft} className="ingest-row-edit">
        <summary>{official.name || "人物资料"} · 编辑资料{hometownPending ? " · 籍贯待选择" : ""}</summary>
        <div className="ingest-fields">
          <label>人物姓名<ImeInput value={official.name} required maxLength={256}
            onValueChange={(name) => setOfficial((current) => ({ ...current, name }))} /></label>
          <DateEdit title="出生年月" value={official.birth_ym} change={(birth_ym) => editProfile({ birth_ym })} />
          <label>人物状态<select value={official.current_status ?? ""} onChange={(event) =>
            editProfile({ current_status: event.target.value || null })}>
            <option value="">未确认</option>
            {Object.entries(profileStatuses).map(([value, label]) =>
              <option key={value} value={value}>{label}</option>)}
          </select></label>
        </div>
        <PortraitEdit profile={official} evidence={evidence} regions={regions}
          suggested={draft?.profile_evidence.hometown_text === evidence.hometown_text
            ? draft?.hometown_choices ?? [] : []} edit={editProfile} />
      </details>
      {profileChanges.length > 0 && existingProfile && <section className="ingest-warning">
        <h3><AlertTriangle size={17} aria-hidden="true" /> 档案资料存在差异</h3>
        {profileChanges.map((key) => <label className="ingest-check" key={key}>
          <input type="checkbox" checked={key in profileConfirmed} onChange={(event) => {
            if (event.target.checked) confirmProfile({ ...profileConfirmed, [key]: existingProfile[key] });
            else confirmProfile(Object.fromEntries(Object.entries(profileConfirmed).filter(([field]) => key !== field)));
          }} />
          {key === "education" ? "补充教育经历 " + educationAdditions.map(educationLabel).join("；") :
            "更新" + profileLabels[key] + " " + profileValue(existingProfile, key) +
              " → " + profileValue(official, key)}
        </label>)}
      </section>}
      {(draft?.status_candidate || draft?.birth_warning) && <div className="ingest-warning">
        {draft.status_candidate && <p>人物状态缺少明确原文依据，请核对后填写。</p>}
        {draft.birth_warning && <p>出生年月需要核对原文。</p>}
      </div>}
      <Feedback error={orgs.error || diffError || lookup.error || undefined} />
      {[...aliases].map(([name, alert]) => <section key={name} className="ingest-warning">
          <h3><Landmark size={17} aria-hidden="true" /> 机构简称归一化建议</h3>
          <p>原文 <mark>{name}</mark></p>
          <div className="ingest-actions">{alert.choices.map((org) => {
            const chosen = alert.rows.every((row) => row.org_node_id === org.id && row.remember_alias);
            return <button key={org.id} type="button" className={"button " + (chosen ? "primary" : "secondary")}
              aria-pressed={chosen} onClick={() => {
                const keys = new Set(alert.rows.map((row) => row.key));
                setRows((previous) => previous.map((row) => !keys.has(row.key) ? row : changeRow(row, {
                  org_node_id: org.id, remember_alias: true, newOrg: undefined,
                })));
              }}>
              采纳并记住别名 · {org.name}
            </button>;
          })}</div>
        </section>)}
      {rows.filter((row) => row.date_warning).map((row) =>
        <section key={row.key} className="ingest-warning">
          <h3><CalendarDays size={17} aria-hidden="true" /> 日期核对</h3>
          <p><strong className="numeric">{dateRange(row)}</strong> · {row.title} · {row.date_warning}</p>
          <div className="ingest-fields">
            <DateEdit title="核对开始年月" value={row.start_ym}
              change={(start_ym) => edit(row.key, { start_ym })} />
            <DateEdit title="核对结束年月" value={row.end_ym} disabled={row.is_current}
              change={(end_ym) => edit(row.key, { end_ym })} />
          </div>
        </section>)}
      {rows.filter((row) => row.principal_candidate).map((row) =>
        <section key={row.key} className="ingest-warning">
          <h3><AlertTriangle size={17} aria-hidden="true" /> 核对服务对象</h3>
          <p>{row.title} · {row.principal_candidate}</p>
          {row.principal_supported && <label className="ingest-check"><input type="checkbox"
            checked={row.explicit_principal_name === row.principal_candidate} onChange={(event) =>
              edit(row.key, {
                explicit_principal_name: event.target.checked ? row.principal_candidate : null,
                principalEdited: true,
              })} />
            原文明确写明服务对象</label>}
        </section>)}
      <section className="ingest-preview">
        <h3><CheckCircle2 size={17} aria-hidden="true" /> 履历预览
          {warnings > 0 && <span className="ingest-count alert">{warnings} 处待核对</span>}</h3>
        <p className="ingest-rank-note">职级建议供核对。普通城市按地级市估算，特殊编制请按原文人工修正。</p>
        <div className="ingest-table-scroll"><table>
          <thead><tr><th>任期区间</th><th>机构</th><th>职务</th><th>状态</th></tr></thead>
          <tbody>{rows.map((row) => <tr key={row.key}><td className="numeric">{dateRange(row)}</td>
            <td>{row.newOrg ?? organizations.find((org) => org.id === row.org_node_id)?.name ??
              row.org_exact?.name ?? row.raw_org_name}</td>
            <td>{row.title}{row.action && <small>{row.action}</small>}
              {row.rank_level > 0 && <small>{row.rankEdited ? "人工修正" : "职级建议"} · {ranks[row.rank_level]}</small>}
              {includesGroup(row) && row.group_preview && <small>
                同期任期 · {row.group_preview.rows.length} 项 · {ranks[row.group_preview.max_rank_level]}
              </small>}</td>
            <td>{target ? stages[diff[row.key]?.change ?? ""] ?? "待核对" : "待入库"}</td>
          </tr>)}</tbody>
        </table></div>
      </section>
      {rows.length > 0 && <details className="ingest-row-edit" open={tenureEditorOpen}
        onToggle={(event) => setTenureEditorOpen(event.currentTarget.open)}>
        <summary>逐条编辑履历</summary>
        {rows.map((row) => <EditRow key={row.key} row={row} organizations={organizations} merging={!!target}
        existingRank={target ? diff[row.key]?.existing_rank_level : undefined}
        canGroup={!target || diff[row.key]?.change === "added"}
        edit={(change) => edit(row.key, change)} remove={() =>
          setRows((previous) => previous.filter((previousRow) => previousRow.key !== row.key))} />)}
      </details>}
      {groups.map((group) => <label className="ingest-group" key={group}>任期组 {group} · 人工修正级别
        <input type="number" min={0} max={11} value={groupRanks[group] ?? ""} onChange={(event) =>
          setGroupRanks({ ...groupRanks, [group]: event.target.value === "" ? null : Number(event.target.value) })} />
      </label>)}
      <button className="button secondary" type="button" onClick={() => {
        const key = nextKey.current++;
        setRows((previous) => [...previous, { ...vacantRow, key }]);
        setTenureEditorOpen(true);
      }}>添加履历段</button>
    </div>
    <footer className="ingest-review-footer">
      <button className="button secondary" type="button" disabled={busy}
        onClick={() => submit("skip")}>跳过此条</button>
      <button className="button secondary" type="button" disabled={busy}
        onClick={() => submit("retry")}>重新解析</button>
      <button className="button primary" disabled={busy || !choice || lookup.busy || Boolean(lookup.error)}>
        确认入库{next && " · 下一条 " + next}
      </button>
    </footer>
  </ImeForm>;
}
