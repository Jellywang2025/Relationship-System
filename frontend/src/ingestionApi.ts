import type { Education } from "./recordUi";

export const ingestion = "/api/ingestion";
export const taskPath = (id: string) => ingestion + "/tasks/" + id;
export const statuses = {
  queued: "排队中", fetching: "采集中", extracting: "解析中",
  disambiguation_required: "待选词条", pending_review: "待人工核对",
  manual_paste_required: "遇风控待粘贴", failed: "处理失败",
  committed: "已入库", skipped: "已跳过",
};
export type Status = keyof typeof statuses;
export const active = (status: Status) => ["queued", "fetching", "extracting"].includes(status);

export type Task = {
  id: string;
  batch_id: string | null;
  input_name: string | null;
  input_hint: string | null;
  input_url: string | null;
  source_doc_id: string | null;
  display_name: string | null;
  official_id: string | null;
  target_official_id: string | null;
  status: Status;
  revision: number;
  error_message: string | null;
  paste_url: string | null;
};
export type Organization = { id: string; name: string; node_type: string; parent_id?: string | null };
export type Row = {
  record_kind: "employment" | "education" | "training";
  raw_org_name: string | null;
  title: string;
  start_ym: number | null;
  end_ym: number | null;
  is_current: boolean;
  raw_date_text: string | null;
  is_concurrent: boolean;
  is_acting: boolean;
  role_type: string;
  rank_level: number;
  explicit_principal_name: string | null;
  source_quote: string;
  org_node_id: string | null;
};
export type ReviewRow = Row & {
  org_exact?: Organization | null;
  org_choices?: Organization[];
  date_warning?: string | null;
  change?: string | null;
  action?: string | null;
  principal_candidate?: string | null;
  principal_supported?: boolean;
  group_preview?: { rows: number[]; max_rank_level: number };
  existing_rank_level?: number | null;
};
export type Profile = {
  name: string; birth_ym: number | null; current_status: string | null;
  gender: string | null; ethnicity: string | null; hometown_region_id: string | null;
  education: Education[];
};
export type ProfileEvidence = {
  gender_quote?: string | null; ethnicity_quote?: string | null;
  hometown_text?: string | null; hometown_quote?: string | null;
  education_quotes: (string | null)[];
};
export type Source = {
  raw_text: string; source_url: string | null; source_type: string; source_note: string | null;
  external_id: string | null; fetched_at: string; content_sha256: string | null;
};
export type Draft = {
  official: Profile;
  profile_evidence: ProfileEvidence;
  hometown_choices: Pick<Organization, "id" | "name">[];
  status_candidate: string | null;
  birth_warning: boolean;
  tenures: ReviewRow[];
  matches: (Profile & {
    id: string; hometown: string | null;
    recent_tenures: Pick<Row, "start_ym" | "end_ym" | "is_current" | "title" | "raw_org_name">[];
  })[];
};
export type Detail = Task & {
  draft: Draft | null;
  review_matches: Draft["matches"];
  source: Source | null;
  disambiguation_candidates: { title: string; summary: string; url: string }[];
};
export type TaskList = { items: Task[]; counts: Partial<Record<Status, number>> };
export const taskName = (task: Task) => task.display_name ?? task.input_name ?? "履历原文";
export const sourceTypes: Record<string, string> = {
  wikipedia: "维基百科（中文）", baidu_baike: "百度百科", manual_paste: "手动粘贴",
  file_upload: "文件上传",
};
export const profileStatuses: Record<string, string> = {
  unknown: "状态不明", active: "在任", retired: "退休", transferred: "已调离",
  investigated: "被调查", deceased: "已去世",
};
export const recordKinds: Record<string, string> = {
  employment: "任职", education: "教育", training: "培训",
};
export function dateLabel(date: number | null) {
  if (!date) return "不明";
  if (date < 10000) return String(date);
  return date % 100 ? Math.floor(date / 100) + "." + String(date % 100).padStart(2, "0") :
    String(Math.floor(date / 100));
}
export const dateRange = (row: Pick<Row, "start_ym" | "end_ym" | "is_current">) =>
  dateLabel(row.start_ym) + "–" + (row.is_current ? "至今" : dateLabel(row.end_ym));
