import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { Eye, FileCode2, FlaskConical, Hammer, Pencil, Plus, RefreshCw, Table2, Trash2, Upload } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { QualityReportView } from '../components/QualityReport'
import { Badge, Button, Card, ErrorBox, Field, Loading, Spinner, Stat, inputCls } from '../components/ui'
import { api, type PipelinePreview, type PipelineStep, type RawSet, type TemplateFit } from '../lib/api'
import { fmtDate, fmtNumber } from '../lib/format'
import { hasKey, useI18n } from '../lib/i18n'
import { useApp } from '../lib/state'

const RAW_SAMPLES = [
  { key: 'p2p', label: 'P2P' },
  { key: 'mto', label: 'MTO' },
  { key: 'o2c', label: 'O2C' },
  { key: 'mts', label: 'MTS' },
]

/** Raw SAP tables → process template → preview → event log. */
export function RawTablesPage() {
  const { t, lang } = useI18n()
  const [params, setParams] = useSearchParams()
  const rid = params.get('raw')
  const qc = useQueryClient()
  const sets = useQuery({ queryKey: ['rawsets'], queryFn: () => api.get<RawSet[]>('/api/rawsets') })
  const select = (id: string | null) =>
    setParams((p) => {
      const n = new URLSearchParams(p)
      if (id) n.set('raw', id)
      else n.delete('raw')
      return n
    })
  const created = async (rs: RawSet) => {
    qc.setQueryData(['rawset', rs.id], rs)
    await qc.invalidateQueries({ queryKey: ['rawsets'] })
    select(rs.id)
  }
  const sample = useMutation({ mutationFn: (key: string) => api.post<RawSet>(`/api/rawsets/sample/${key}`), onSuccess: created })

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="text-xl font-semibold">{t('raw.title')}</h1>
        <p className="mt-1 max-w-3xl text-muted">{t('raw.intro')}</p>
      </div>
      <div className="grid gap-4 lg:grid-cols-[17rem_minmax(0,1fr)]">
        <div className="flex flex-col gap-4">
          <Card title={t('raw.sets')} bodyClass="p-2">
            {sets.isLoading && <Loading />}
            {sets.data?.length === 0 && <p className="p-2 text-muted">{t('raw.noSets')}</p>}
            <ul className="flex flex-col gap-0.5">
              {sets.data?.map((s) => (
                <li key={s.id}>
                  <button
                    onClick={() => select(s.id)}
                    aria-current={s.id === rid}
                    className={clsx('w-full rounded-lg px-2.5 py-2 text-left', s.id === rid ? 'bg-accent-soft' : 'hover:bg-surface-2')}
                  >
                    <div className="truncate font-medium">{s.name}</div>
                    <div className="text-[0.85em] text-muted">
                      {t('raw.tableCount', { n: s.tables.length })} · {fmtDate(s.created_at, lang)}
                    </div>
                  </button>
                </li>
              ))}
            </ul>
            <Button size="sm" variant="ghost" className="mt-1 w-full justify-start" icon={<Plus size={15} />} onClick={() => select(null)}>
              {t('raw.newSet')}
            </Button>
          </Card>
          <Card bodyClass="flex flex-col gap-2">
            {RAW_SAMPLES.map((s) => (
              <Button key={s.key} icon={<FlaskConical size={16} />} disabled={sample.isPending} onClick={() => sample.mutate(s.key)} className="justify-start">
                {t('raw.sample', { name: s.label })}
              </Button>
            ))}
            <p className="text-[0.85em] text-muted">{t('raw.sampleNote')}</p>
            {sample.isPending && <Spinner label={t('raw.reading')} />}
            {sample.error && <ErrorBox error={sample.error} />}
          </Card>
        </div>
        <div className="min-w-0">{rid ? <SetDetail key={rid} rid={rid} onDeleted={() => select(null)} /> : <Dropzone onDone={created} />}</div>
      </div>
    </div>
  )
}

function Dropzone({ rid, onDone, compact }: { rid?: string; onDone: (rs: RawSet) => void; compact?: boolean }) {
  const { t } = useI18n()
  const [drag, setDrag] = useState(false)
  const ref = useRef<HTMLInputElement>(null)
  const up = useMutation({
    mutationFn: (files: FileList) => {
      const fd = new FormData()
      Array.from(files).forEach((f) => fd.append('files', f))
      return api.post<RawSet>(rid ? `/api/rawsets/${rid}/files` : '/api/rawsets', fd)
    },
    onSuccess: onDone,
  })
  const input = (
    <input ref={ref} type="file" multiple accept=".xlsx,.xls,.xlsm,.csv,.txt,.tsv,.zip" className="sr-only" aria-label={compact ? t('raw.addFiles') : t('raw.drop')} tabIndex={-1}
      onChange={(e) => e.target.files?.length && up.mutate(e.target.files)} />
  )
  if (compact)
    return (
      <>
        <Button size="sm" icon={<Upload size={15} />} disabled={up.isPending} onClick={() => ref.current?.click()}>{t('raw.addFiles')}</Button>
        {input}
        {up.isPending && <Spinner label={t('raw.reading')} />}
        {up.error && <ErrorBox error={up.error} />}
      </>
    )
  return (
    <Card>
      <div
        onDragOver={(e) => { e.preventDefault(); setDrag(true) }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => { e.preventDefault(); setDrag(false); if (e.dataTransfer.files.length) up.mutate(e.dataTransfer.files) }}
        className={clsx('flex flex-col items-center gap-3 rounded-xl border-2 border-dashed px-6 py-14 text-center', drag ? 'border-accent bg-accent-soft' : 'border-line')}
      >
        <Table2 size={32} className="text-muted" aria-hidden />
        <button className="font-medium text-accent underline-offset-2 hover:underline" onClick={() => ref.current?.click()}>{t('raw.drop')}</button>
        <p className="max-w-xl text-muted">{t('raw.dropHint')}</p>
        {input}
        {up.isPending && <Spinner label={t('raw.reading')} />}
        {up.error && <ErrorBox error={up.error} />}
      </div>
    </Card>
  )
}

function SetDetail({ rid, onDeleted }: { rid: string; onDeleted: () => void }) {
  const { t, lang } = useI18n()
  const qc = useQueryClient()
  const rs = useQuery({ queryKey: ['rawset', rid], queryFn: () => api.get<RawSet>(`/api/rawsets/${rid}`) })
  const [shown, setShown] = useState<string | null>(null)
  const [tpl, setTpl] = useState<string | null>(null)
  const update = (r: RawSet) => {
    qc.setQueryData(['rawset', rid], r)
    qc.invalidateQueries({ queryKey: ['rawsets'] })
    qc.removeQueries({ queryKey: ['raw-preview', rid] })
  }
  const patch = useMutation({ mutationFn: (body: object) => api.patch<RawSet>(`/api/rawsets/${rid}`, body), onSuccess: update })
  const del = useMutation({
    mutationFn: () => api.del(`/api/rawsets/${rid}`),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ['rawsets'] })
      onDeleted()
    },
  })
  const fits = rs.data?.templates ?? []
  useEffect(() => {
    if (fits.length && (!tpl || !fits.some((f) => f.id === tpl))) setTpl((fits.find((f) => f.usable) ?? fits[0]).id)
  }, [fits, tpl])

  if (rs.isLoading) return <Loading />
  if (rs.error) return <ErrorBox error={rs.error} onRetry={() => rs.refetch()} />
  const s = rs.data!

  return (
    <div className="flex flex-col gap-4">
      <Card
        title={<span>{s.name} <span className="font-normal text-muted">· {t('raw.tableCount', { n: s.tables.length })}</span></span>}
        actions={
          <>
            <Dropzone rid={rid} onDone={update} compact />
            <Button size="sm" variant="ghost" icon={<Pencil size={15} />} aria-label={t('raw.renameSet')} title={t('raw.renameSet')}
              onClick={() => { const n = window.prompt(t('raw.renameSet'), s.name); if (n?.trim()) patch.mutate({ name: n.trim() }) }} />
            <Button size="sm" variant="ghost" icon={<Trash2 size={15} />} aria-label={t('raw.deleteSet')} title={t('raw.deleteSet')}
              onClick={() => window.confirm(t('raw.confirmDeleteSet', { name: s.name })) && del.mutate()} />
          </>
        }
        bodyClass="p-0"
      >
        {s.skipped?.map((k) => <p key={k.name} className="border-b border-line px-4 py-2 text-[0.9em] text-muted">{t('raw.skipped', { f: k.name, r: k.reason })}</p>)}
        {patch.error && <div className="p-3"><ErrorBox error={patch.error} /></div>}
        <div className="max-h-80 overflow-auto">
          <table className="w-full text-left text-[0.92em]">
            <thead className="sticky top-0 bg-surface-2 text-muted">
              <tr>
                <th scope="col" className="px-4 py-2 font-medium">{t('raw.table')}</th>
                <th scope="col" className="px-2 py-2 font-medium">{t('raw.file')}</th>
                <th scope="col" className="px-2 py-2 text-right font-medium">{t('raw.rows')}</th>
                <th scope="col" className="px-2 py-2 text-right font-medium">{t('raw.columns')}</th>
                <th scope="col" className="w-28 px-2 py-2"><span className="sr-only">{t('g.edit')}</span></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {s.tables.map((tb) => (
                <tr key={tb.name} className={clsx(shown === tb.name && 'bg-accent-soft/50')}>
                  <td className="px-4 py-1.5 font-mono font-semibold">{tb.name}</td>
                  <td className="max-w-64 truncate px-2 py-1.5 text-muted" title={tb.file}>{tb.file}</td>
                  <td className="tabular px-2 py-1.5 text-right">{fmtNumber(tb.rows, lang)}</td>
                  <td className="tabular px-2 py-1.5 text-right">{fmtNumber(tb.columns.length, lang)}</td>
                  <td className="whitespace-nowrap px-2 py-1 text-right">
                    <Button size="sm" variant="ghost" icon={<Eye size={15} />} aria-label={t('raw.show', { t: tb.name })} title={t('raw.show', { t: tb.name })} aria-pressed={shown === tb.name}
                      onClick={() => setShown(shown === tb.name ? null : tb.name)} />
                    <Button size="sm" variant="ghost" icon={<Pencil size={15} />} aria-label={t('raw.rename', { t: tb.name })} title={t('raw.rename', { t: tb.name })}
                      onClick={() => { const n = window.prompt(t('raw.renamePrompt', { t: tb.name }), tb.name); if (n?.trim() && n.trim() !== tb.name) patch.mutate({ rename: { [tb.name]: n.trim() } }) }} />
                    <Button size="sm" variant="ghost" icon={<Trash2 size={15} />} aria-label={t('raw.remove', { t: tb.name })} title={t('raw.remove', { t: tb.name })}
                      onClick={() => window.confirm(t('raw.confirmRemove', { t: tb.name })) && patch.mutate({ remove: [tb.name] })} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {shown && <TableRows rid={rid} table={shown} />}

      <TemplatePicker fits={fits} value={tpl} onChange={setTpl} rid={rid} />

      {tpl && fits.find((f) => f.id === tpl)?.usable && <PreviewBuild rid={rid} tpl={fits.find((f) => f.id === tpl)!} setName={s.name} />}

      {!!s.datasets?.length && <BuiltDatasets datasets={s.datasets} />}
    </div>
  )
}

function TableRows({ rid, table }: { rid: string; table: string }) {
  const { t } = useI18n()
  const q = useQuery({
    queryKey: ['raw-table', rid, table],
    queryFn: () => api.get<{ columns: string[]; rows: Record<string, string | null>[] }>(`/api/rawsets/${rid}/tables/${encodeURIComponent(table)}`, { limit: 50 }),
  })
  return (
    <Card title={t('raw.rowsOf', { n: q.data?.rows.length ?? 50, t: table })} bodyClass="p-0">
      {q.isLoading && <Loading />}
      {q.error && <div className="p-3"><ErrorBox error={q.error} /></div>}
      {q.data && <RowsTable columns={q.data.columns} rows={q.data.rows} mono />}
    </Card>
  )
}

function RowsTable({ columns, rows, mono, labels }: { columns: string[]; rows: Record<string, unknown>[]; mono?: boolean; labels?: boolean }) {
  const { t } = useI18n()
  const head = (c: string) => (labels && hasKey(`col.${c}`) ? t(`col.${c}`) : c)
  return (
    <div className="max-h-80 overflow-auto">
      <table className={clsx('w-full text-left text-[0.88em]', mono && 'font-mono')}>
        <thead className="sticky top-0 bg-surface-2 text-muted">
          <tr>{columns.map((c) => <th key={c} scope="col" className="whitespace-nowrap px-2.5 py-1.5 font-medium">{head(c)}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-line">
          {rows.map((r, i) => (
            <tr key={i}>
              {columns.map((c) => <td key={c} className="whitespace-nowrap px-2.5 py-1">{r[c] == null || r[c] === '' ? <span className="text-muted">·</span> : String(r[c])}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function TemplatePicker({ fits, value, onChange, rid }: { fits: TemplateFit[]; value: string | null; onChange: (id: string) => void; rid: string }) {
  const { t, lang } = useI18n()
  const qc = useQueryClient()
  const [yaml, setYaml] = useState(false)
  const ref = useRef<HTMLInputElement>(null)
  const src = useQuery({
    queryKey: ['template-src', value],
    queryFn: () => fetch(`/api/pipelines/templates/${value}/source`).then((r) => r.text()),
    enabled: yaml && !!value,
  })
  const refresh = () => qc.invalidateQueries({ queryKey: ['rawset', rid] })
  const upload = useMutation({
    mutationFn: async (f: File) => api.post<{ id: string }>('/api/pipelines/templates', { text: await f.text() }),
    onSuccess: async (r) => { await refresh(); onChange(r.id) },
  })
  const del = useMutation({ mutationFn: (id: string) => api.del(`/api/pipelines/templates/${id}`), onSuccess: refresh })

  return (
    <Card
      title={t('raw.templates')}
      actions={
        <>
          <Button size="sm" icon={<FileCode2 size={15} />} aria-expanded={yaml} onClick={() => setYaml(!yaml)}>{t(yaml ? 'raw.hideYaml' : 'raw.viewYaml')}</Button>
          <Button size="sm" icon={<Upload size={15} />} onClick={() => ref.current?.click()}>{t('raw.uploadTemplate')}</Button>
          <input ref={ref} type="file" accept=".yaml,.yml" className="sr-only" aria-label={t('raw.uploadTemplate')} onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = '' }} />
        </>
      }
    >
      <div role="radiogroup" aria-label={t('raw.templates')} className="grid gap-2 md:grid-cols-2">
        {fits.map((f) => (
          <label key={f.id} className={clsx('flex cursor-pointer gap-3 rounded-lg border p-3', f.id === value ? 'border-accent bg-accent-soft/40' : 'border-line hover:bg-surface-2')}>
            <input type="radio" name="tpl" className="mt-1 accent-[var(--accent)]" checked={f.id === value} onChange={() => onChange(f.id)} />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{f.name[lang]}</span>
                {f.user && <Badge tone="accent" icon={false}>{t('raw.userTemplate')}</Badge>}
                {f.user && (
                  <button className="ml-auto text-muted hover:text-bad" aria-label={t('raw.deleteTemplate', { t: f.name[lang] })} title={t('raw.deleteTemplate', { t: f.name[lang] })}
                    onClick={(e) => { e.preventDefault(); if (window.confirm(t('raw.confirmDeleteTemplate', { t: f.name[lang] }))) del.mutate(f.id) }}>
                    <Trash2 size={15} aria-hidden />
                  </button>
                )}
              </div>
              <p className="mt-0.5 text-[0.88em] text-muted">{f.description[lang]}</p>
              <div className="mt-2 flex flex-col gap-1 text-[0.88em]">
                {f.usable ? <Badge tone="ok" className="self-start">{t('raw.fits')}</Badge> : <Badge tone="bad" className="self-start">{t('raw.missingReq', { t: f.missing_required.join(', ') })}</Badge>}
                {f.usable && f.missing_optional.length > 0 && <span className="text-muted">{t('raw.missingOpt', { t: f.missing_optional.join(', ') })}</span>}
              </div>
            </div>
          </label>
        ))}
      </div>
      <p className="mt-3 text-[0.88em] text-muted">{t('raw.templateHelp')}</p>
      {upload.error && <div className="mt-2"><ErrorBox error={upload.error} /></div>}
      {del.error && <div className="mt-2"><ErrorBox error={del.error} /></div>}
      {yaml && (
        <pre className="mt-3 max-h-96 overflow-auto rounded-lg border border-line bg-surface-2 p-3 text-[0.82em] leading-relaxed">
          {src.isLoading ? t('g.loading') : src.data}
        </pre>
      )}
    </Card>
  )
}

function stepNote(s: PipelineStep, t: (k: string, v?: Record<string, string | number>) => string, lang: 'en' | 'de'): ReactNode {
  if (s.skipped) return <Badge tone="none">{t('raw.step.skipped')}</Badge>
  if (s.dropped_after) return <span className="text-muted">{t('raw.step.dropped', { n: fmtNumber(s.dropped_after, lang) })}</span>
  if (s.events === 0) return <Badge tone="warn">0</Badge>
  return null
}

function PreviewBuild({ rid, tpl, setName }: { rid: string; tpl: TemplateFit; setName: string }) {
  const { t, lang } = useI18n()
  const qc = useQueryClient()
  const nav = useNavigate()
  const { setDatasetId } = useApp()
  const [name, setName_] = useState(`${setName} (${tpl.process ?? tpl.id})`)
  useEffect(() => setName_(`${setName} (${tpl.process ?? tpl.id})`), [setName, tpl.id, tpl.process])
  const prev = useQuery({
    queryKey: ['raw-preview', rid, tpl.id],
    queryFn: () => api.post<PipelinePreview>(`/api/rawsets/${rid}/preview`, { template: tpl.id }),
    retry: false,
    staleTime: Infinity,
  })
  const build = useMutation({
    mutationFn: () => api.post<{ dataset_id: string }>(`/api/rawsets/${rid}/build`, { template: tpl.id, name }),
    onSuccess: async (r) => {
      await qc.invalidateQueries({ queryKey: ['datasets'] })
      await qc.invalidateQueries({ queryKey: ['rawset', rid] })
      setDatasetId(r.dataset_id)
      nav(`/?ds=${r.dataset_id}`)
    },
  })
  if (prev.isLoading) return <Card title={t('raw.preview')}><Spinner label={t('raw.building')} /></Card>
  if (prev.error) return <Card title={t('raw.preview')}><ErrorBox error={prev.error} onRetry={() => prev.refetch()} /><p className="mt-2 text-[0.85em] text-muted">{t('raw.engineNote')}</p></Card>
  const p = prev.data!
  const events = p.steps.filter((s) => s.kind === 'event')
  const caseStep = p.steps.find((s) => s.kind === 'case')
  const fallbacks = p.steps.filter((s) => s.kind === 'fallback')
  const failedChecks = p.checks.filter((c) => c.failed > 0)
  const exampleId = p.example_case[0]?.case_id
  const evCols = ['case_id', 'activity', 'timestamp', 'user', 'document_number', 'document_type']

  return (
    <>
      <Card title={t('raw.preview')} actions={<Button size="sm" variant="ghost" icon={<RefreshCw size={15} />} onClick={() => prev.refetch()} disabled={prev.isFetching}>{t('g.retry')}</Button>}>
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          <Stat label={t('q.cases')} value={fmtNumber(p.cases, lang)} />
          <Stat label={t('q.events')} value={fmtNumber(p.events, lang)} />
          <Stat label={t('q.activities')} value={fmtNumber(Object.keys(p.activities).length, lang)} />
          <Stat label={t('raw.noEvents')} value={fmtNumber(p.cases_without_events, lang)} sub={`${t('raw.caseRows')}: ${fmtNumber(p.case_rows, lang)}`} />
        </div>

        {(p.warnings.length > 0 || fallbacks.length > 0) && (
          <div className="mt-4 flex flex-col gap-1.5">
            <h3 className="font-semibold">{t(p.warnings.length ? 'raw.warnings' : 'raw.notes')}</h3>
            {p.warnings.map((w) => <div key={w} className="flex items-start gap-2"><Badge tone="warn" className="mt-0.5">{t('q.sev.warning')}</Badge><span>{w}</span></div>)}
            {fallbacks.map((f) => (
              <div key={f.label} className="flex items-start gap-2">
                <Badge tone="info" className="mt-0.5">{t('q.sev.info')}</Badge>
                <span>{t('raw.step.fallback', { label: f.label ?? '', a: fmtNumber(f.assigned, lang), n: fmtNumber(f.rows, lang) })}</span>
              </div>
            ))}
            {p.warnings.length > 0 && <p className="text-[0.85em] text-muted">{t('raw.engineNote')}</p>}
          </div>
        )}

        {p.checks.length > 0 && (
          <div className="mt-4 flex flex-col gap-1.5">
            <h3 className="font-semibold">{t('raw.checks')}</h3>
            {p.checks.map((c) => (
              <div key={c.name.en} className="flex flex-wrap items-start gap-2">
                <Badge tone={c.failed ? 'warn' : 'ok'} className="mt-0.5">{c.failed ? t('raw.checkResult', { f: c.failed, n: c.checked }) : t('raw.checkOk', { n: c.checked })}</Badge>
                <span>{c.name[lang]}</span>
              </div>
            ))}
            {failedChecks.map((c) => c.examples.length > 0 && (
              <div key={'x' + c.name.en} className="rounded-lg border border-line"><RowsTable columns={Object.keys(c.examples[0])} rows={c.examples} mono /></div>
            ))}
          </div>
        )}
      </Card>

      <Card title={t('raw.steps')} bodyClass="p-0">
        <table className="w-full text-left text-[0.92em]">
          <thead className="bg-surface-2 text-muted">
            <tr>
              <th scope="col" className="px-4 py-2 font-medium">{t('raw.step.activity')}</th>
              <th scope="col" className="px-2 py-2 font-medium">{t('raw.table')}</th>
              <th scope="col" className="px-2 py-2 text-right font-medium">{t('raw.step.source')}</th>
              <th scope="col" className="px-2 py-2 text-right font-medium">{t('raw.step.linked')}</th>
              <th scope="col" className="px-2 py-2 text-right font-medium">{t('raw.step.events')}</th>
              <th scope="col" className="px-4 py-2 font-medium">{t('raw.step.note')}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {caseStep && (
              <tr className="bg-surface-2/50">
                <td className="px-4 py-1.5 font-medium">{t('raw.step.case', { t: caseStep.table ?? '' })}</td>
                <td className="px-2 py-1.5 font-mono">{caseStep.table}</td>
                <td className="tabular px-2 py-1.5 text-right">{fmtNumber(caseStep.rows, lang)}</td>
                <td className="px-2 py-1.5" />
                <td className="tabular px-2 py-1.5 text-right">{fmtNumber(caseStep.cases, lang)} {t('data.cases')}</td>
                <td />
              </tr>
            )}
            {events.map((s, i) => (
              <tr key={i}>
                <td className="px-4 py-1.5">{s.activity}</td>
                <td className="px-2 py-1.5 font-mono">{s.table}</td>
                <td className="tabular px-2 py-1.5 text-right">{s.skipped ? '–' : fmtNumber(s.source_rows, lang)}</td>
                <td className="tabular px-2 py-1.5 text-right">{s.skipped ? '–' : fmtNumber(s.linked, lang)}</td>
                <td className="tabular px-2 py-1.5 text-right font-medium">{fmtNumber(s.events, lang)}</td>
                <td className="px-4 py-1.5">{stepNote(s, t, lang)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      {exampleId && (
        <Card title={t('raw.exampleCase', { c: exampleId })} bodyClass="p-0">
          <RowsTable columns={evCols.filter((c) => c !== 'case_id')} rows={p.example_case} labels />
        </Card>
      )}

      <Card title={t('data.quality')}><QualityReportView q={p.quality} /></Card>

      <Card title={t('raw.sampleEvents')} bodyClass="p-0">
        <RowsTable columns={[...evCols, ...p.case_attributes.slice(0, 4)]} rows={p.sample.slice(0, 50)} labels />
      </Card>

      <Card>
        <div className="flex flex-wrap items-end gap-3">
          <Field label={t('raw.name')}>
            <input className={clsx(inputCls, 'w-96 max-w-full')} value={name} onChange={(e) => setName_(e.target.value)} />
          </Field>
          <Button variant="primary" icon={<Hammer size={16} />} disabled={build.isPending || !name.trim() || !p.quality.importable} onClick={() => build.mutate()}>
            {t('raw.build')}
          </Button>
          {build.isPending && <Spinner label={t('raw.building')} />}
        </div>
        {build.error && <div className="mt-2"><ErrorBox error={build.error} /></div>}
      </Card>
    </>
  )
}

function BuiltDatasets({ datasets }: { datasets: { id: string; name: string }[] }) {
  const { t, lang } = useI18n()
  const qc = useQueryClient()
  const [done, setDone] = useState<Record<string, number>>({})
  const rb = useMutation({
    mutationFn: (id: string) => api.post<{ dataset_id: string; events: number }>(`/api/datasets/${id}/rebuild`),
    onSuccess: async (r) => {
      setDone((d) => ({ ...d, [r.dataset_id]: r.events }))
      await qc.invalidateQueries()
    },
  })
  return (
    <Card title={t('raw.builtFrom')}>
      <ul className="flex flex-col gap-2">
        {datasets.map((d) => (
          <li key={d.id} className="flex flex-wrap items-center gap-3">
            <span className="flex-1 font-medium">{d.name}</span>
            {done[d.id] !== undefined && <Badge tone="ok">{t('raw.rebuilt', { n: fmtNumber(done[d.id], lang) })}</Badge>}
            <Button size="sm" icon={<RefreshCw size={15} />} disabled={rb.isPending} onClick={() => rb.mutate(d.id)}>{t('raw.rebuild')}</Button>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-[0.88em] text-muted">{t('raw.rebuildHint')}</p>
      {rb.error && <div className="mt-2"><ErrorBox error={rb.error} /></div>}
    </Card>
  )
}
