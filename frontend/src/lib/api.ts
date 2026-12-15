import type { Filters } from './state'

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(method: string, path: string, body?: unknown, params?: Record<string, unknown>): Promise<T> {
  const url = new URL(path, window.location.origin)
  for (const [k, v] of Object.entries(params ?? {})) {
    if (v === undefined || v === null || v === '') continue
    url.searchParams.set(k, typeof v === 'object' ? JSON.stringify(v) : String(v))
  }
  const init: RequestInit = { method }
  if (body instanceof FormData) init.body = body
  else if (body !== undefined) {
    init.body = JSON.stringify(body)
    init.headers = { 'Content-Type': 'application/json' }
  }
  let res: Response
  try {
    res = await fetch(url, init)
  } catch {
    throw new ApiError(0, 'The StudentFlow server is not reachable. Is it running?')
  }
  if (!res.ok) {
    let msg = res.statusText
    try {
      const j = await res.json()
      msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, msg)
  }
  return res.json() as Promise<T>
}

export const api = {
  get: <T,>(path: string, params?: Record<string, unknown>) => request<T>('GET', path, undefined, params),
  post: <T,>(path: string, body?: unknown) => request<T>('POST', path, body),
  patch: <T,>(path: string, body?: unknown) => request<T>('PATCH', path, body),
  put: <T,>(path: string, body?: unknown) => request<T>('PUT', path, body),
  del: <T,>(path: string) => request<T>('DELETE', path),
}

/** Filters are sent as one JSON query parameter; empty filters are omitted. */
export function fParam(f: Filters): string | undefined {
  const clean = Object.fromEntries(
    Object.entries(f).filter(([, v]) => v !== undefined && v !== null && v !== '' && !(Array.isArray(v) && v.length === 0) && !(typeof v === 'object' && !Array.isArray(v) && Object.keys(v as object).length === 0)),
  )
  return Object.keys(clean).length ? JSON.stringify(clean) : undefined
}

// ---------- types shared with the backend ----------

export type Settings = {
  student_attr: string
  semester_attr: string | null
  end_activities: string[]
  required_activities: string[]
  instructor_users: string[]
  instructor_attr: string | null
  exclude_instructor: boolean
  process: string | null
  reversal_pattern?: string | null
  roster?: string[]
  stuck_days?: number
}

export type Dataset = {
  id: string
  name: string
  source: 'eventlog' | 'pipeline' | 'sample'
  process: string | null
  created_at: string
  events?: number
  cases?: number
  meta: {
    filename?: string
    case_attributes: string[]
    event_attributes: string[]
    numeric_attributes: string[]
    attribute_labels?: Record<string, string>
    quality?: QualityReport
    pipeline?: { raw_id: string; template: string; template_version?: string; tables?: string[] }
    live?: { connection: string; client: string | null; as_of: string }
  }
  settings: Settings
}

export type Check = {
  id: string
  severity: 'ok' | 'info' | 'warning' | 'error'
  count: number
  affected_cases: number
  examples: { row: number; case_id: string | null; activity: string | null; timestamp: string | null }[]
}

export type QualityReport = {
  rows: number
  events: number
  cases: number
  activities: number
  time_from: string | null
  time_to: string | null
  timestamp_format: string
  importable: boolean
  checks: Check[]
}

export type Mapping = {
  case_id: string | null
  activity: string | null
  timestamp: string | null
  resource: string | null
  document_number: string | null
  document_type: string | null
  attributes: string[]
}

export type UploadedFile = {
  name: string
  rows: number
  columns: string[]
  kind: 'eventlog' | 'sap_table' | 'unknown'
  sap_table: string | null
  suggested_mapping: Mapping
  preview: Record<string, string | null>[]
}

export type AttributeProfile = {
  column: string
  name: string
  level: 'case' | 'event'
  case_constant_share: number
  type: 'number' | 'text'
  distinct: number
  missing: number
  examples: string[]
}

export type Page<T> = { total: number; page: number; size: number; rows: T[] }

export type CaseRow = {
  case_id: string
  sf_student: string | null
  sf_semester: string | null
  start_ts: string
  end_ts: string
  duration_s: number
  n_events: number
  variant_id: number
  last_activity: string
  is_complete: boolean
  sf_instructor: boolean
  [k: string]: unknown
}

export type EventRow = {
  eid: number
  case_id: string
  activity: string
  ts: string
  resource: string | null
  document_number: string | null
  document_type: string | null
  event_idx: number
  [k: string]: unknown
}

export type Options = {
  activities: string[]
  semesters: string[]
  students: string[]
  date_min: string | null
  date_max: string | null
  attributes: Record<string, string[]>
  variants: { id: number; cases: number }[]
  has_model: boolean
}

export type Summary = { cases: number; students: number; events: number; cases_total: number; events_total: number }

export type DfgNode = { id: string; events: number; cases: number; starts: number; ends: number }
export type DfgEdge = { source: string; target: string; count: number; cases: number; median_s: number | null; mean_s: number | null }
export type Dfg = {
  activities: { activity: string; events: number; cases: number; kept: boolean }[]
  nodes: DfgNode[]
  edges: DfgEdge[]
  happy_path: string[]
  cases: number
}
export type Variant = {
  id: number
  activities: string[]
  cases: number
  share: number
  cumulative_share: number
  median_s: number | null
  mean_s: number | null
  events: number
  students: number
  complete_share: number
}
export type Variants = { cases: number; variant_count: number; variants: Variant[] }

// ---------- KPIs ----------
export type Cond = string | Record<string, unknown>
export type Measure = string | Record<string, unknown>
export type KpiDef = {
  id?: string
  name: string | { en: string; de: string }
  description?: string | { en: string; de: string }
  type: 'share' | 'duration' | 'count'
  cond?: Cond
  of?: Cond
  measure?: Measure
  agg?: 'median' | 'mean' | 'p90' | 'min' | 'max'
  issue?: boolean
  better?: 'higher' | 'lower'
  source?: 'library' | 'custom'
}
export type KpiValue = { value: number | null; numerator: number; n: number; error?: string }
export type Kpi = KpiDef & KpiValue & { id: string }
export type BreakdownGroup = { key: string | null; value: number | null; numerator: number; n: number; cases: number }
export type Breakdown = { by: string; groups: BreakdownGroup[]; total_groups: number }
export type Overview = {
  tiles: {
    cases: number; students: number; events: number; median_throughput_s: number | null; mean_throughput_s: number | null
    completion_rate: number | null; conformance_rate: number | null; activities: number; first: string | null; last: string | null
  }
  trend: { month: { key: string; cases: number; students: number }[]; semester: { key: string; cases: number; students: number }[] }
  top_issues: { id: string; name: { en: string; de: string } | string; cond: Cond; cases: number; share: number }[]
}

// ---------- conformance ----------

export type DevClass = 'missing' | 'wrong_order' | 'extra' | 'reversal'
export type ModelNode = { id: string; type: 'start' | 'end' | 'event' | 'task' | 'xor' | 'and' | 'or'; name: string }
export type ModelFlow = { id: string; source: string; target: string; name: string }
export type ModelTask = { label: string; optional: boolean; loop: boolean; log_activity: string | null; limit: number | null; limit_default: boolean }
export type TargetModel = {
  product: string | null // set when these are a product's own steps instead of the model's
  own_products: string[]
  name: string
  kind: 'bpmn' | 'sequence'
  filename: string | null
  created_at: string | null
  steps: { activity: string; optional: boolean }[] | null
  graph: { name: string; nodes: ModelNode[]; flows: ModelFlow[] }
  tasks: ModelTask[]
  ignore: string[]
  unmatched_log: { activity: string; events: number }[]
  reversal_pattern: string
}
export type DevRow = { class: DevClass; activity: string; detail: string | null; cases: number; share: number; occurrences: number; after: string | null; expected_after: string | null; lim: number | null }
export type Conformance =
  | { available: false }
  | {
      available: true
      summary: { cases: number; fit: number; rate: number | null; mean_fitness: number | null; deviations: number }
      by_class: Record<DevClass, number>
      table: DevRow[]
      steps: { label: string; done: number; missing: number; wrong_order: number; extra: number }[]
      fitness_hist: { bucket: number; cases: number }[]
    }
export type CaseDeviation = {
  seq: number; class: DevClass; activity: string; detail: string | null; event_idx: number | null; after: string | null; expected_after: string | null
  n: number | null; lim: number | null; ts: string | null; resource: string | null; document_number: string | null; document_type: string | null
}
export type CaseConformance = { fitness: number; n_dev: number; deviations: CaseDeviation[] } | null

// ---------- students & cohort (M5) ----------

export type StudentStatus = 'complete' | 'complete_issues' | 'incomplete' | 'not_started'
export type StepState = 'done' | 'missing' | 'not_reached' | 'wrong_order' | 'repeated' | 'reversed' | 'not_started'
export type Severity = 'high' | 'medium' | 'low'
export type IssueCounts = Record<Severity, number>
export type Bi = { en: string; de: string }

export type Issue = {
  rule: string
  severity: Severity
  activity: string | null
  step: string | null
  event_idx: number | null
  ts: string | null
  resource: string | null
  document_number: string | null
  document_type: string | null
  tcode: string | null
  message: Bi
  fix: Bi | null
  feedback?: { id: string; comment: string | null; created_at: string | null }
}

export type StudentEvent = {
  event_idx: number
  activity: string
  ts: string
  resource: string | null
  document_number: string | null
  document_type: string | null
  gap_s?: number | null
  dev?: DevClass | null
  dev_detail?: string | null
}

export type ChecklistItem = { label: string; state: StepState; count: number; limit: number | null; optional: boolean; events: StudentEvent[]; issues: string[] }
export type LaneMark = 'event' | 'ok' | 'allowed' | 'missing' | 'not_reached' | 'expected_here' | DevClass
export type Lane = { kind: 'sync' | 'log' | 'model'; step: string | null; activity: string | null; event_idx: number | null; mark: LaneMark; event: StudentEvent | null }
export type Spread = { n: number; value: number | null; p10?: number; p25?: number; median?: number; p75?: number; p90?: number; rank?: number | null; above?: number | null }
export type StudentCase = { case_id: string; start_ts: string; complete: boolean; status: StudentStatus; issues: IssueCounts }

export type StudentReport =
  | { student: string; status: 'not_started'; cases: []; main_case: null }
  | {
      student: string
      status: Exclude<StudentStatus, 'not_started'>
      main_case: string
      cases: StudentCase[]
      source: 'model' | 'happy_path'
      product: string | null // set when the steps are this product's own, from its bill of materials
      checklist: ChecklistItem[]
      issues: Issue[]
      dismissed?: Issue[]
      issue_counts: IssueCounts
      events: StudentEvent[]
      lanes: Lane[] | null
      compare: { throughput: Spread; events: Spread }
      throughput_s: number | null
      n_events: number
    }

export type SearchHit = { student: string; cases: number; match: 'student' | 'number' | 'document' | 'roster'; document?: string; activity?: string; rank: number }

export type CohortStudent = {
  student: string
  status: StudentStatus
  main_case: string | null
  cases: number
  pct_done: number | null
  issues: IssueCounts
  top_issue: Bi | null
  throughput_s: number | null
  last_activity: string | null
  cells: StepState[]
  stuck: boolean
  idle_days: number | null
}
export type Cohort = {
  steps: { label: string; activity: string; limit: number | null; optional: boolean }[]
  source: 'model' | 'happy_path'
  students: CohortStudent[]
  step_summary: ({ label: string } & Record<Exclude<StepState, 'not_started'>, number>)[]
  status_counts: Partial<Record<StudentStatus, number>>
  stuck_days: number
  stuck: number
}

// ---------- raw SAP tables (M6) ----------

export type L10n = { en: string; de: string }

export type RawTable = { name: string; file: string; rows: number; columns: string[] }

export type TemplateFit = {
  id: string
  name: L10n
  description: L10n
  process: string | null
  user: boolean
  tables: { name: string; required: boolean; label?: string }[]
  activities: string[]
  missing_required: string[]
  missing_optional: string[]
  usable: boolean
  score: number
}

export type RawSet = {
  id: string
  name: string
  created_at: string
  tables: RawTable[]
  datasets?: { id: string; name: string }[]
  templates?: TemplateFit[]
  skipped?: { name: string; reason: string }[]
}

export type PipelineStep = {
  kind: 'case' | 'event' | 'fallback'
  activity?: string
  table?: string
  label?: string
  rows?: number
  cases?: number
  source_rows?: number
  linked?: number
  events?: number
  skipped?: boolean
  dropped_after?: number
  unparsed_time?: number
  assigned?: number
}

export type PipelineCheck = { name: L10n; checked: number; failed: number; examples: Record<string, unknown>[] }

export type PipelinePreview = {
  cases: number
  events: number
  case_rows: number
  cases_without_events: number
  activities: Record<string, number>
  steps: PipelineStep[]
  warnings: string[]
  checks: PipelineCheck[]
  quality: QualityReport
  case_attributes: string[]
  event_attributes: string[]
  sample: Record<string, string | null>[]
  example_case: Record<string, string | null>[]
}
