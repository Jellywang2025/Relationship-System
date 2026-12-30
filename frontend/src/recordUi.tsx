import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { explain, jsonBody, requestJson } from "./api";
import { Feedback } from "./Workspace";
import { ImeForm, ImeTextarea } from "./ime";

export type Items<T> = { items: T[] };
export type Org = {
  id: string; name: string; parent_id: string | null; region_id: string | null;
  node_type: string; region_level: string | null; org_category: string;
  admin_level: number; lineage_group_id: string | null; aliases: string[];
};
export type Education = {
  school: string; major: string | null; start_year: number | null; end_year: number | null;
  degree: string | null;
};
export type Person = {
  id: string; name: string; aliases: string[]; current_status: string;
  current_title: string | null; highest_rank_level: number;
  hometown_region_id: string | null; hometown_name?: string | null;
};
export type Profile = Person & {
  gender: string | null; ethnicity: string | null; birth_ym: number | null; birth_precision: string | null;
  education: Education[]; tags: string[]; topics: string[];
  family_notes: string | null; business_notes: string | null;
  tenures: Tenure[]; tenure_groups: Group[];
};
export type Tenure = {
  id: string; tenure_group_id: string | null; record_kind: string;
  start_ym: number | null; end_ym: number | null; raw_start_ym: number | null;
  raw_end_ym: number | null; start_precision: string; end_precision: string;
  is_current: boolean; org_node_id: string | null; raw_org_name: string | null;
  title: string; rank_level: number; role_type: string; explicit_principal_name: string | null;
  is_concurrent: boolean; is_acting: boolean; raw_date_text: string | null;
  source_quote: string | null; source_doc_id: string | null;
};
export type Group = {
  id: string; label: string | null; max_rank_level: number; rank_override: number | null;
};
export type Relation = {
  id: string; official_a_id: string; official_b_id: string; direction: string;
  relation_type: string; status: string; note: string | null;
};
export type Archive = {
  id: string; source_type: string; source_url: string | null; external_id: string | null;
  source_note: string | null; raw_text: string; fetched_at: string;
};

export const statuses = {
  active: "在任", retired: "退休", transferred: "调离", investigated: "落马", deceased: "已故",
  unknown: "未知",
};
export const ranks = ["未知", "科员", "副科级", "正科级", "副处级", "正处级", "副厅级", "正厅级",
  "副省部级", "正省部级", "副国级", "正国级"];
export const kinds = { employment: "任职", education: "就读", training: "培训" };
export const roles = {
  top_leader: "主官", deputy_leader: "副职", committee_member: "班子成员", secretary: "秘书",
  hub_staff: "中枢工作人员", dept_head: "部门负责人", staff: "工作人员", student: "学员", other: "其他",
};
export const sourceTypes = {
  wikipedia: "维基百科", baidu_baike: "百度百科", manual_paste: "手动粘贴", file_upload: "文件上传",
};
export const relationTypes = {
  secretary: "秘书", superior_subordinate: "上下级", colleague_team: "搭班子", relative: "亲属姻亲",
  mentor: "师徒", classmate: "同学", hometown: "同乡", close_friend: "密友", introducer: "引荐人", other: "其他",
};
export const relationStatuses = {
  confirmed: "已确认", high_suspect: "高度怀疑", to_verify: "待查证", excluded: "已排除",
};
export const directions = { a_to_b: "前者指向后者", b_to_a: "后者指向前者", undirected: "无方向" };

export function label(options: Record<string, string>, key: string) {
  return options[key] ?? "未知";
}

export function useLoad<T>(path: string | null, delay = 0) {
  const [revision, setRevision] = useState(0);
  const [state, setState] = useState<{ path: string; data?: T; error?: string }>();
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      void requestJson<T>(path, { signal: controller.signal }).then(
        (data) => { if (!controller.signal.aborted) setState({ path, data }); },
        (error) => { if (!controller.signal.aborted) setState({ path, error: explain(error) }); },
      );
    }, delay);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [path, revision, delay]);

  const current = path === state?.path ? state : undefined;
  return { data: current?.data, error: current?.error, busy: !!path && !current,
    refresh: () => setRevision((value) => value + 1) };
}

export function useAction() {
  const active = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  async function run(operation: () => Promise<void>, done = "已保存") {
    if (active.current) return;
    active.current = true;
    setBusy(true); setError(""); setStatus("");
    try {
      await operation();
      setStatus(done);
    } catch (problem) {
      setError(explain(problem));
    } finally {
      active.current = false;
      setBusy(false);
    }
  }
  return { run, busy, message: <Feedback error={error} status={status} /> };
}

export function field(data: FormData, name: string) {
  return String(data.get(name) ?? "").trim();
}
export function nullable(data: FormData, name: string) {
  return field(data, name) || null;
}
export function numeric(data: FormData, name: string) {
  const value = nullable(data, name);
  return value === null ? null : Number(value.replace("-", ""));
}
export function singleLineValue(value: string) {
  return value.replace(/[\r\n]/gu, "").trim();
}
export function normalizeNames(values: string[]) {
  return [...new Set(values.map((value) => value
    // 与服务端短名称规则一致，保留作为空白处理的控制字符。
    .replace(/[\u0000-\u0008\u000e-\u001f\u007f-\u0084\u0086-\u009f\ufeff]/gu, "")
    .replace(/\p{White_Space}+/gu, " ").trim()).filter(Boolean))];
}
export function listField(data: FormData, name: string) {
  return normalizeNames(JSON.parse(String(data.get(name) ?? "[]")) as string[]);
}

export function editPatch(before: object, after: object, original = before) {
  const formValues: Record<string, unknown> = { ...before };
  const serverValues: Record<string, unknown> = { ...original };
  const changes: Record<string, unknown> = {};
  const expected: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(after)) {
    if (JSON.stringify(formValues[key]) !== JSON.stringify(value)) {
      changes[key] = value;
      expected[key] = serverValues[key];
    }
  }
  return { ...changes, expected };
}

export function NameList({ name, title, initial }: { name: string; title: string; initial: string[] }) {
  const sequence = useRef(initial.length);
  const [entries, setEntries] = useState(() => initial.map((value, key) => ({ key, value })));
  return <fieldset className="name-list">
    <legend>{title}</legend>
    <input type="hidden" name={name} value={JSON.stringify(entries.map(({ value }) => value))} />
    {entries.map(({ key, value }, index) => <div className="name-entry" key={key}>
      <ImeTextarea rows={1} aria-label={`${title} ${index + 1}`} maxLength={256} value={value}
        onValueChange={(next) => {
          setEntries((items) => items.map((entry) => entry.key === key ? { key, value: next } : entry));
        }} />
      <button type="button" className="button subtle" aria-label={`移除${title} ${index + 1}`}
        onClick={() => setEntries((items) => items.filter((entry) => entry.key !== key))}>移除</button>
    </div>)}
    <button type="button" className="button secondary record-add" disabled={entries.length >= 100} onClick={() => {
      const key = sequence.current++;
      setEntries((items) => [...items, { key, value: "" }]);
    }}>添加{title}</button>
  </fieldset>;
}
export function dateLabel(ym: number | null, precision?: string) {
  if (!ym) return "未知";
  const year = Math.floor(ym / 100);
  return precision === "year" || ym % 100 === 0 ? String(year) :
    `${year}-${String(ym % 100).padStart(2, "0")}`;
}
export function timestamp(value: string) {
  return new Date(value).toLocaleString("zh-CN");
}
export function saveRecord<T>(path: string, data: object, method: "POST" | "PATCH" = "POST") {
  return requestJson<T>(path, jsonBody(method, data));
}
export function removeRecord(path: string) {
  return requestJson(path, { method: "DELETE" });
}
export function Options({ values }: { values: Record<string, string> }) {
  return Object.entries(values).map(([key, text]) => <option key={key} value={key}>{text}</option>);
}
export function OrgOptions({ orgs, empty = "未指定" }: { orgs: Org[]; empty?: string }) {
  const names = new Map(orgs.map((org) => [org.id, org.name]));
  return <><option value="">{empty}</option>{orgs.map((org) => <option key={org.id} value={org.id}>
    {org.parent_id && names.has(org.parent_id) ? `${names.get(org.parent_id)} / ` : ""}{org.name}
  </option>)}</>;
}
export function RecordForm({ submit, children, button, busy, className = "form-grid" }: {
  submit: (data: FormData, form: HTMLFormElement) => void; children: ReactNode;
  button: string; busy: boolean; className?: string;
}) {
  function handle(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    submit(new FormData(event.currentTarget), event.currentTarget);
  }
  return <ImeForm className={className} onSubmit={handle}>
    <fieldset className="record-form-fields" disabled={busy}>
      {children}<div className="whole"><button className="button primary" disabled={busy}>{button}</button></div>
    </fieldset>
  </ImeForm>;
}
export function Loading({ busy, error }: { busy: boolean; error?: string }) {
  if (busy) return <p className="muted" role="status">正在读取…</p>;
  return <Feedback error={error} />;
}
