import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type { ColumnDef, SortingState } from '@tanstack/react-table'
import clsx from 'clsx'
import { Database, FlaskConical, Plug, RefreshCw, Search, Table2, Trash2, Upload } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { DataTable } from '../components/DataTable'
import { QualityReportView } from '../components/QualityReport'
import { StatusBadge } from '../components/StatusBadge'
import { Badge, Button, Card, EmptyState, ErrorBox, Field, Loading, inputCls } from '../components/ui'
import { api, fParam, type CaseRow, type Dataset, type EventRow, type Page, type Settings } from '../lib/api'
import { fmtDate, fmtDateTime, fmtDuration, fmtNumber, labelOf } from '../lib/format'
import { useI18n } from '../lib/i18n'
import { mergeFilters, useApp, type Filters } from '../lib/state'

type Sample = { key: string; name: string; process: string; available: boolean }

export function SampleButtons() {
  const { t } = useI18n()
  const qc = useQueryClient()
  const { setDatasetId } = useApp()
  const samples = useQuery({ queryKey: ['samples'], queryFn: () => api.get<Sample[]>('/api/samples') })
  const load = useMutation({
    mutationFn: (key: string) => api.post<{ dataset_id: string }>(`/api/samples/${key}`),
    onSuccess: async (r) => {
      await qc.invalidateQueries({ queryKey: ['datasets'] })
      setDatasetId(r.dataset_id)
    },
  })
  return (
    <>
      {(samples.data ?? []).map((s) => (
        <Button key={s.key} icon={<FlaskConical size={16} />} disabled={load.isPending} onClick={() => load.mutate(s.key)}>
          {t('empty.sample', { name: s.process })}
        </Button>
      ))}
      {load.error && <ErrorBox error={load.error} />}
    </>
  )
}

export function NoData() {
  const { t } = useI18n()
  return (
    <Card>
      <EmptyState icon={<Database size={40} />} title={t('empty.title')} body={t('empty.body')}>
        <Link to="/data/upload">
          <Button variant="primary" icon={<Upload size={16} />}>{t('empty.upload')}</Button>
        </Link>
        <Link to="/data/sap">
          <Button icon={<Table2 size={16} />}>{t('raw.open')}</Button>
        </Link>
        <Link to="/data/live">
          <Button icon={<Plug size={16} />}>{t('live.title')}</Button>
        </Link>
        <SampleButtons />
      </EmptyState>
    </Card>
  )
}

export function DataPage() {
  const { t, lang } = useI18n()
  const { datasets, datasetsLoading, dataset, setDatasetId } = useApp()
  const qc = useQueryClient()
  const [tab, setTab] = useState<'cases' | 'events' | 'quality' | 'settings'>('cases')
  const del = useMutation({
    mutationFn: (id: string) => api.del(`/api/datasets/${id}`),
    onSuccess: async (_r, id) => {
      if (dataset?.id === id) setDatasetId(null)
      await qc.invalidateQueries({ queryKey: ['datasets'] })
    },
  })

  if (datasetsLoading) return <Loading />
  if (!datasets.length) return <NoData />

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="mr-auto text-xl font-semibold">{t('data.title')}</h1>
        <SampleButtons />
        <Link to="/data/live">
          <Button icon={<Plug size={16} />}>{t('live.title')}</Button>
        </Link>
        <Link to="/data/sap">
          <Button icon={<Table2 size={16} />}>{t('raw.open')}</Button>
        </Link>
        <Link to="/data/upload">
          <Button variant="primary" icon={<Upload size={16} />}>{t('data.upload')}</Button>
        </Link>
      </div>

      <Card title={t('data.datasets')} bodyClass="p-0">
        <ul className="divide-y divide-line">
          {datasets.map((d) => (
            <li key={d.id} className={clsx('flex flex-wrap items-center gap-3 px-4 py-2.5', d.id === dataset?.id && 'bg-accent-soft/50')}>
              <button onClick={() => setDatasetId(d.id)} className="min-w-0 flex-1 text-left" aria-current={d.id === dataset?.id}>
                <div className="truncate font-medium">{d.name}</div>
                <div className="text-[0.85em] text-muted">
                  {t(`data.source.${d.source}`)}
                  {d.process ? ` · ${d.process}` : ''} · {fmtNumber(d.cases, lang)} {t('data.cases')} · {fmtNumber(d.events, lang)} {t('data.events')} · {fmtDate(d.created_at, lang)}
                </div>
              </button>
              {d.id === dataset?.id && <Badge tone="accent">{t('data.active')}</Badge>}
              <Button
                size="sm"
                variant="ghost"
                aria-label={`${t('g.delete')} ${d.name}`}
                icon={<Trash2 size={15} />}
                onClick={() => window.confirm(t('data.confirmDelete', { name: d.name })) && del.mutate(d.id)}
              />
            </li>
          ))}
        </ul>
      </Card>

      {dataset?.meta.pipeline && <PipelineOrigin ds={dataset} />}

      {dataset && (
        <>
          <div role="tablist" className="flex gap-1 border-b border-line">
            {(['cases', 'events', 'quality', 'settings'] as const).map((k) => (
              <button
                key={k}
                role="tab"
                aria-selected={tab === k}
                onClick={() => setTab(k)}
                className={clsx('-mb-px border-b-2 px-3 py-2', tab === k ? 'border-accent font-medium text-ink' : 'border-transparent text-muted hover:text-ink')}
              >
                {t(k === 'quality' ? 'data.quality' : `data.${k}`)}
              </button>
            ))}
          </div>
          <div role="tabpanel">
            {tab === 'cases' && <CaseTable ds={dataset} />}
            {tab === 'events' && <EventTable ds={dataset} />}
            {tab === 'quality' && (
              <Card>{dataset.meta.quality ? <QualityReportView q={dataset.meta.quality} /> : <p className="text-muted">–</p>}</Card>
            )}
            {tab === 'settings' && <SettingsForm ds={dataset} />}
          </div>
        </>
      )}
    </div>
  )
}

function SearchBox({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const { t } = useI18n()
  return (
    <div className="relative">
      <Search size={15} className="pointer-events-none absolute left-2.5 top-2.5 text-muted" aria-hidden />
      <input value={value} onChange={(e) => onChange(e.target.value)} placeholder={t('f.search')} aria-label={t('f.search')} className={clsx(inputCls, 'w-72 pl-8')} />
    </div>
  )
}

function useDebounced<T>(v: T, ms = 250): T {
  const [d, setD] = useState(v)
  useEffect(() => {
    const id = setTimeout(() => setD(v), ms)
    return () => clearTimeout(id)
  }, [v, ms])
  return d
}

export function CaseTable({ ds, extra, title, size = 50 }: { ds: Dataset; extra?: Filters; title?: string; size?: number }) {
  const { t, lang } = useI18n()
  const app = useApp()
  const { openCase } = app
  const filters = useMemo(() => (extra ? mergeFilters(app.filters, extra) : app.filters), [app.filters, extra])
  const [page, setPage] = useState(0)
  const [sorting, setSorting] = useState<SortingState>([{ id: 'start_ts', desc: false }])
  const [q, setQ] = useState('')
  const dq = useDebounced(q)
  useEffect(() => setPage(0), [filters, dq, ds.id])

  const res = useQuery({
    queryKey: ['cases', ds.id, filters, page, sorting, dq],
    queryFn: () =>
      api.get<Page<CaseRow> & { attributes: string[] }>(`/api/datasets/${ds.id}/cases`, {
        f: fParam(filters), page, size, sort: sorting[0]?.id, desc: sorting[0]?.desc, q: dq,
      }),
    placeholderData: keepPreviousData,
  })

  const hasConf = !!(res.data as { conformance?: boolean } | undefined)?.conformance
  const extraCols = useMemo(
    () => (ds.meta.case_attributes ?? []).filter((a) => !['student', 'semester', 'instructor_case'].includes(a)).slice(0, 6),
    [ds.meta.case_attributes],
  )
  const columns = useMemo<ColumnDef<CaseRow, unknown>[]>(
    () => [
      { id: 'case_id', accessorKey: 'case_id', header: t('col.case_id'), cell: (c) => <span className="font-mono">{String(c.getValue())}</span> },
      { id: 'sf_student', accessorKey: 'sf_student', header: t('col.student') },
      { id: 'sf_semester', accessorKey: 'sf_semester', header: t('col.semester') },
      { id: 'is_complete', accessorKey: 'is_complete', header: t('col.status'), cell: (c) => <StatusBadge complete={c.row.original.is_complete} instructor={c.row.original.sf_instructor} /> },
      { id: 'start_ts', accessorKey: 'start_ts', header: t('col.start'), cell: (c) => <span className="tabular">{fmtDateTime(c.getValue() as string, lang)}</span> },
      { id: 'duration_s', accessorKey: 'duration_s', header: t('col.duration'), cell: (c) => <span className="tabular">{fmtDuration(c.getValue() as number, lang)}</span> },
      { id: 'n_events', accessorKey: 'n_events', header: t('col.events'), cell: (c) => <span className="tabular">{String(c.getValue())}</span> },
      { id: 'variant_id', accessorKey: 'variant_id', header: t('col.variant'), cell: (c) => <span className="tabular">#{String(c.getValue())}</span> },
      { id: 'last_activity', accessorKey: 'last_activity', header: t('col.last') },
      ...(hasConf
        ? [{
            id: 'n_dev', accessorKey: 'n_dev', header: t('cf.col.conf'),
            cell: (c: { row: { original: CaseRow } }) => {
              const n = c.row.original.n_dev as number | null
              if (n === null || n === undefined) return '–'
              return n === 0 ? <Badge tone="ok">{t('cf.fits')}</Badge> : <Badge tone="warn">{t('cf.nDev', { n })}</Badge>
            },
          } as ColumnDef<CaseRow, unknown>]
        : []),
      ...extraCols.map((a) => ({ id: a, accessorKey: a, header: labelOf(a), cell: (c: { getValue: () => unknown }) => { const v = c.getValue(); return v === null || v === undefined ? '–' : String(v) } }) as ColumnDef<CaseRow, unknown>),
    ],
    [t, lang, extraCols, hasConf],
  )

  return (
    <Card title={title ?? t('data.cases')} actions={<SearchBox value={q} onChange={setQ} />}>
      {res.error ? (
        <ErrorBox error={res.error} onRetry={() => res.refetch()} />
      ) : (
        <DataTable
          columns={columns}
          rows={res.data?.rows ?? []}
          total={res.data?.total ?? 0}
          page={page}
          size={size}
          onPage={setPage}
          sorting={sorting}
          onSort={(s) => { setSorting(s); setPage(0) }}
          onRowClick={(r) => openCase(r.case_id)}
          rowLabel={(r) => `${t('col.case_id')} ${r.case_id}`}
          loading={res.isLoading}
        />
      )}
    </Card>
  )
}

function EventTable({ ds }: { ds: Dataset }) {
  const { t, lang } = useI18n()
  const { filters, openCase } = useApp()
  const [page, setPage] = useState(0)
  const [q, setQ] = useState('')
  const dq = useDebounced(q)
  useEffect(() => setPage(0), [filters, dq, ds.id])
  const res = useQuery({
    queryKey: ['events', ds.id, filters, page, dq],
    queryFn: () => api.get<Page<EventRow>>(`/api/datasets/${ds.id}/events`, { f: fParam(filters), page, size: 100, q: dq }),
    placeholderData: keepPreviousData,
  })
  const columns = useMemo<ColumnDef<EventRow, unknown>[]>(
    () => [
      { accessorKey: 'ts', header: t('col.timestamp'), cell: (c) => <span className="tabular">{fmtDateTime(c.getValue() as string, lang)}</span> },
      { accessorKey: 'case_id', header: t('col.case_id'), cell: (c) => <span className="font-mono">{String(c.getValue())}</span> },
      { accessorKey: 'activity', header: t('col.activity'), cell: (c) => <span className="font-medium">{String(c.getValue())}</span> },
      { accessorKey: 'resource', header: t('col.user'), cell: (c) => (c.getValue() as string) ?? '–' },
      { accessorKey: 'document_number', header: t('col.document'), cell: (c) => <span className="font-mono">{(c.getValue() as string) ?? '–'}</span> },
      { accessorKey: 'document_type', header: t('col.docType'), cell: (c) => (c.getValue() as string) ?? '' },
    ],
    [t, lang],
  )
  return (
    <Card title={t('data.events')} actions={<SearchBox value={q} onChange={setQ} />}>
      {res.error ? (
        <ErrorBox error={res.error} onRetry={() => res.refetch()} />
      ) : (
        <DataTable dense columns={columns} rows={res.data?.rows ?? []} total={res.data?.total ?? 0} page={page} size={100} onPage={setPage} onRowClick={(r) => openCase(r.case_id)} loading={res.isLoading} />
      )}
    </Card>
  )
}

function SettingsForm({ ds }: { ds: Dataset }) {
  const { t } = useI18n()
  const qc = useQueryClient()
  const { options } = useApp()
  const [s, setS] = useState<Settings>(ds.settings)
  const [name, setName] = useState(ds.name)
  const [users, setUsers] = useState(ds.settings.instructor_users.join(', '))
  const [rosterTxt, setRoster] = useState((ds.settings.roster ?? []).join(', '))
  useEffect(() => {
    setRoster((ds.settings.roster ?? []).join(', '))
    setS(ds.settings)
    setName(ds.name)
    setUsers(ds.settings.instructor_users.join(', '))
  }, [ds])
  const save = useMutation({
    mutationFn: () =>
      api.patch<Dataset>(`/api/datasets/${ds.id}`, {
        name,
        settings: { ...s, instructor_users: users.split(',').map((u) => u.trim()).filter(Boolean), roster: rosterTxt.split(/[,;\n]/).map((u) => u.trim()).filter(Boolean) },
      }),
    onSuccess: () => qc.invalidateQueries(),
  })
  const caseAttrs = ds.meta.case_attributes ?? []
  const attrChoices = ['resource', ...caseAttrs, ...(ds.meta.event_attributes ?? [])]
  const acts = options?.activities ?? []
  const toggle = (list: string[], v: string) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v])

  return (
    <Card title={t('set.title')}>
      <div className="grid max-w-4xl grid-cols-1 gap-5 md:grid-cols-2">
        <Field label={t('set.name')}>
          <input value={name} onChange={(e) => setName(e.target.value)} className={inputCls} />
        </Field>
        <Field label={t('set.process')}>
          <input value={s.process ?? ''} onChange={(e) => setS({ ...s, process: e.target.value || null })} className={inputCls} />
        </Field>
        <Field label={t('set.student')}>
          <select value={s.student_attr} onChange={(e) => setS({ ...s, student_attr: e.target.value })} className={inputCls}>
            {attrChoices.map((a) => (
              <option key={a} value={a}>{labelOf(a)}</option>
            ))}
          </select>
        </Field>
        <Field label={t('set.semester')}>
          <select value={s.semester_attr ?? ''} onChange={(e) => setS({ ...s, semester_attr: e.target.value || null })} className={inputCls}>
            <option value="">{t('set.semesterAuto')}</option>
            {caseAttrs.map((a) => (
              <option key={a} value={a}>{labelOf(a)}</option>
            ))}
          </select>
        </Field>
        <fieldset className="md:col-span-2">
          <legend className="mb-1 text-[0.9em] font-medium">{t('set.end')}</legend>
          <div className="flex flex-wrap gap-1.5">
            {acts.map((a) => (
              <button key={a} aria-pressed={s.end_activities.includes(a)} onClick={() => setS({ ...s, end_activities: toggle(s.end_activities, a) })}
                className={clsx('rounded-full border px-2.5 py-1 text-[0.9em]', s.end_activities.includes(a) ? 'border-accent bg-accent-soft font-medium' : 'border-line text-muted')}>
                {a}
              </button>
            ))}
          </div>
        </fieldset>
        <fieldset className="md:col-span-2">
          <legend className="mb-1 text-[0.9em] font-medium">{t('set.required')}</legend>
          <div className="flex flex-wrap gap-1.5">
            {acts.map((a) => (
              <button key={a} aria-pressed={s.required_activities.includes(a)} onClick={() => setS({ ...s, required_activities: toggle(s.required_activities, a) })}
                className={clsx('rounded-full border px-2.5 py-1 text-[0.9em]', s.required_activities.includes(a) ? 'border-accent bg-accent-soft font-medium' : 'border-line text-muted')}>
                {a}
              </button>
            ))}
          </div>
        </fieldset>
        <Field label={t('set.reversal')} hint={t('set.reversalHint')}>
          <input value={s.reversal_pattern ?? ''} placeholder="revers|cancel|storno|stornier" onChange={(e) => setS({ ...s, reversal_pattern: e.target.value || null })} className={clsx(inputCls, 'font-mono')} />
        </Field>
        <Field label={t('set.stuckDays')} hint={t('set.stuckDaysHint')}>
          <input type="number" min={1} value={s.stuck_days ?? 7} onChange={(e) => setS({ ...s, stuck_days: Number(e.target.value) || 7 })} className={clsx(inputCls, 'w-24')} />
        </Field>
        <Field label={t('set.roster')} hint={t('set.rosterHint')}>
          <input value={rosterTxt} onChange={(e) => setRoster(e.target.value)} placeholder="LEARN-701..750" className={clsx(inputCls, 'font-mono')} />
        </Field>
        <Field label={t('set.instructorUsers')} hint={t('set.usersHint')}>
          <input value={users} onChange={(e) => setUsers(e.target.value)} className={inputCls} />
        </Field>
        <Field label={t('set.instructorAttr')}>
          <select value={s.instructor_attr ?? ''} onChange={(e) => setS({ ...s, instructor_attr: e.target.value || null })} className={inputCls}>
            <option value="">{t('g.none')}</option>
            {caseAttrs.map((a) => (
              <option key={a} value={a}>{labelOf(a)}</option>
            ))}
          </select>
        </Field>
        <label className="flex items-center gap-2 md:col-span-2">
          <input type="checkbox" checked={s.exclude_instructor} onChange={(e) => setS({ ...s, exclude_instructor: e.target.checked })} className="accent-[var(--accent)]" />
          {t('set.excludeInstructor')}
        </label>
      </div>
      <div className="mt-5 flex items-center gap-3">
        <Button variant="primary" onClick={() => save.mutate()} disabled={save.isPending}>{t('g.save')}</Button>
        {save.isSuccess && <Badge tone="ok">{t('g.saved')}</Badge>}
        {save.error && <ErrorBox error={save.error} />}
      </div>
    </Card>
  )
}

function PipelineOrigin({ ds }: { ds: Dataset }) {
  const { t, lang } = useI18n()
  const qc = useQueryClient()
  const p = ds.meta.pipeline!
  const rb = useMutation({
    mutationFn: () => api.post<{ events: number }>(`/api/datasets/${ds.id}/rebuild`),
    onSuccess: () => qc.invalidateQueries(),
  })
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-lg border border-line bg-surface px-4 py-2.5">
      <Table2 size={18} className="text-accent" aria-hidden />
      <span className="flex-1">{t('data.builtWith', { t: p.template })}{p.template_version && <span className="ml-1 font-mono text-muted" title="template version">@{p.template_version}</span>}</span>
      {rb.data && <Badge tone="ok">{t('raw.rebuilt', { n: fmtNumber(rb.data.events, lang) })}</Badge>}
      <Link to={`/data/sap?raw=${p.raw_id}`} className="text-accent hover:underline">{t('raw.tables')}</Link>
      <Button size="sm" icon={<RefreshCw size={15} />} disabled={rb.isPending} onClick={() => rb.mutate()}>{t('data.rebuildFrom')}</Button>
      {rb.error && <ErrorBox error={rb.error} />}
    </div>
  )
}
