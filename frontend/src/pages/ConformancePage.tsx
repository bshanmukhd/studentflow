import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { Download, FileUp, GitBranch, Pencil, Trash2, Wand2 } from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { CaseListDrawer, type CaseList } from '../components/CaseListDrawer'
import { Chart, axisStyle, useChartTheme } from '../components/Chart'
import { ModelEditor, draftFrom, type Draft } from '../components/ModelEditor'
import { ModelGraph, type StepStat } from '../components/ModelGraph'
import { Badge, Button, Card, EmptyState, ErrorBox, Loading, inputCls } from '../components/ui'
import { api, fParam, type Conformance, type DevClass, type TargetModel } from '../lib/api'
import { DEV_CLASSES, DevIcon, describeDev } from '../lib/deviations'
import { fmtNumber, fmtPct } from '../lib/format'
import { useI18n } from '../lib/i18n'
import { useApp, type Filters } from '../lib/state'
import { CaseTable } from './DataPage'

function Tile({ label, value, sub, icon, onClick, testid }: { label: ReactNode; value: ReactNode; sub?: ReactNode; icon?: ReactNode; onClick?: () => void; testid?: string }) {
  const body = (
    <>
      <div className="flex items-center gap-1.5 text-[0.85em] text-muted">{icon}{label}</div>
      <div className="tabular mt-0.5 truncate text-2xl font-semibold" data-testid={testid}>{value}</div>
      {sub && <div className="mt-0.5 truncate text-[0.85em] text-muted">{sub}</div>}
    </>
  )
  const cls = 'min-w-0 rounded-xl border border-line bg-surface px-4 py-3 text-left'
  return onClick ? <button onClick={onClick} className={clsx(cls, 'hover:border-accent/60 hover:bg-surface-2')}>{body}</button> : <div className={cls}>{body}</div>
}

const bucketLabel = (b: number) => (b === 10 ? '100 %' : `${b * 10}–${b * 10 + 10} %`)

export function ConformancePage() {
  const { t, lang } = useI18n()
  const th = useChartTheme()
  const { dataset, options, filters, setFilters } = useApp()
  const qc = useQueryClient()
  const fileRef = useRef<HTMLInputElement>(null)
  const [editing, setEditing] = useState<Draft | null>(null)
  const [list, setList] = useState<CaseList>(null)
  const [histTable, setHistTable] = useState(false)
  const [allRows, setAllRows] = useState(false)

  const products = options?.attributes?.product ?? []
  const product = filters.attrs?.product?.length === 1 ? filters.attrs.product[0] : undefined
  const mq = useQuery({
    queryKey: ['model', dataset?.id, product],
    queryFn: () => api.get<{ model: TargetModel | null }>(`/api/datasets/${dataset!.id}/model`, { product }),
    enabled: !!dataset,
    placeholderData: keepPreviousData,
  })
  const m = mq.data?.model
  const rq = useQuery({
    queryKey: ['conformance', dataset?.id, filters],
    queryFn: () => api.get<Conformance>(`/api/datasets/${dataset!.id}/conformance`, { f: fParam(filters) }),
    enabled: !!dataset && !!m,
    placeholderData: keepPreviousData,
  })
  const r = rq.data?.available ? rq.data : null

  const refresh = async () => {
    await qc.invalidateQueries({ queryKey: ['model'] })
    for (const k of ['conformance', 'overview', 'options', 'cases', 'case', 'summary']) qc.invalidateQueries({ queryKey: [k] })
  }
  const upload = useMutation({
    mutationFn: (file: File) => {
      const fd = new FormData()
      fd.append('file', file)
      return api.post(`/api/datasets/${dataset!.id}/model/bpmn`, fd)
    },
    onSuccess: () => { setEditing(null); refresh() },
  })
  const del = useMutation({ mutationFn: () => api.del(`/api/datasets/${dataset!.id}/model`), onSuccess: refresh })
  const patch = useMutation({ mutationFn: (body: object) => api.patch(`/api/datasets/${dataset!.id}/model`, body), onSuccess: refresh })
  const suggest = useMutation({
    mutationFn: () => api.get<{ steps: { activity: string; optional: boolean }[]; limits: Record<string, number> }>(`/api/datasets/${dataset!.id}/model/suggest`),
  })

  const stats = useMemo<Record<string, StepStat>>(() => Object.fromEntries((r?.steps ?? []).map((s) => [s.label, { done: s.done, missing: s.missing }])), [r])

  if (!dataset) return null
  const devList = (title: string, cond: object) => setList({ title, filter: { conds: [{ label: title, cond }] } as Filters })
  const classTitle = (c: DevClass, step?: string) => (step ? t('cf.condLabel', { cls: t(`cf.class.${c}`), step }) : t(`cf.class.${c}`))

  const fileInput = (
    <input ref={fileRef} type="file" accept=".bpmn,.xml" className="sr-only" aria-label={t('cf.uploadBpmn')} data-testid="bpmn-input"
      onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = '' }} />
  )

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold">{t('cf.title')}</h1>
        {fileInput}
        {m && m.own_products.length > 0 && !editing && (
          <label className="flex items-center gap-2">
            <span className="text-muted">{t('cf.product')}</span>
            <select value={product ?? ''} className={clsx(inputCls, 'h-8')} data-testid="cf-product"
              onChange={(e) => setFilters((f) => ({ ...f, attrs: { ...f.attrs, product: e.target.value ? [e.target.value] : [] } }))}>
              <option value="">{t('cf.allProducts')}</option>
              {products.map((p) => <option key={p} value={p}>{p}</option>)}
            </select>
          </label>
        )}
      </div>
      {m && m.own_products.length > 0 && !editing && <p className="text-[0.9em] text-muted">{m.product ? t('cf.ownHint', { p: m.product }) : t('cf.allHint')}</p>}
      {mq.error && <ErrorBox error={mq.error} onRetry={() => mq.refetch()} />}
      {upload.error && <ErrorBox error={upload.error} />}
      {upload.isPending && <Loading label={t('cf.uploading')} />}
      {mq.isLoading && <Loading />}

      {editing ? (
        <ModelEditor initial={editing} onDone={() => setEditing(null)} />
      ) : mq.isSuccess && !m ? (
        <Card>
          <EmptyState icon={<GitBranch size={36} />} title={t('cf.noModel')} body={t('cf.noModelBody')}>
            <Button variant="primary" icon={<FileUp size={16} />} onClick={() => fileRef.current?.click()}>{t('cf.uploadBpmn')}</Button>
            <Button icon={<Wand2 size={16} />} disabled={suggest.isPending}
              onClick={() => suggest.mutate(undefined, { onSuccess: (s) => setEditing({ name: `${dataset.process ?? ''} target`.trim(), steps: s.steps.map((x) => ({ ...x, limit: String(s.limits[x.activity] ?? 1) })) }) })}>
              {t('cf.build')}
            </Button>
          </EmptyState>
        </Card>
      ) : null}

      {m && !editing && (
        <>
          <Card
            title={<span>{m.product ? `${t('cf.ownSteps')}: ${m.product}` : `${t('cf.model')}: ${m.name}`}</span>}
            actions={m.product ? undefined :
              <>
                <span className="hidden text-[0.9em] text-muted lg:inline">{m.kind === 'bpmn' ? t('cf.kind.bpmn', { f: m.filename ?? '' }) : t('cf.kind.sequence')}</span>
                <Button size="sm" icon={<Pencil size={14} />} onClick={() => setEditing(draftFrom(m))}>{t('cf.editSteps')}</Button>
                <Button size="sm" icon={<FileUp size={14} />} onClick={() => fileRef.current?.click()}>{t('cf.replaceBpmn')}</Button>
                <a href={`/api/datasets/${dataset.id}/model.bpmn`} download className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-line bg-surface px-2.5 text-[0.9em] font-medium hover:bg-surface-2">
                  <Download size={14} aria-hidden />{t('cf.download')}
                </a>
                <Button size="sm" variant="danger" icon={<Trash2 size={14} />} aria-label={t('cf.delete')} onClick={() => window.confirm(t('cf.confirmDelete')) && del.mutate()} />
              </>
            }
            bodyClass="p-3"
          >
            <ModelGraph nodes={m.graph.nodes} flows={m.graph.flows} stats={stats} onTask={(label) => devList(label, { deviation: { activity: label } })} />
            <p className="mt-2 text-[0.85em] text-muted">{t('cf.graphLegend')}</p>
            {!m.product && m.tasks.some((x) => !x.log_activity) && (
              <div className="mt-2"><Badge tone="bad">{t('cf.unmatchedTasks', { list: m.tasks.filter((x) => !x.log_activity).map((x) => x.label).join(', ') })}</Badge></div>
            )}
            {!m.product && (m.unmatched_log.length > 0 || m.ignore.length > 0) && (
              <div className="mt-3 rounded-lg border border-line bg-surface-2 p-3">
                <div className="font-medium">{t('cf.unmatchedLog')}</div>
                <p className="text-[0.9em] text-muted">{t('cf.unmatchedLogHint')}</p>
                <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
                  {m.unmatched_log.map((u) => {
                    const ignored = m.ignore.includes(u.activity)
                    return (
                      <label key={u.activity} className="flex items-center gap-1.5">
                        <input type="checkbox" checked={!ignored} disabled={patch.isPending} className="accent-[var(--accent)]"
                          onChange={() => patch.mutate({ ignore: ignored ? m.ignore.filter((a) => a !== u.activity) : [...m.ignore, u.activity] })} />
                        {u.activity} <span className="tabular text-muted">({fmtNumber(u.events, lang)})</span>
                      </label>
                    )
                  })}
                </div>
              </div>
            )}
          </Card>

          {rq.error && <ErrorBox error={rq.error} onRetry={() => rq.refetch()} />}
          {r && (
            <>
              <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
                <Tile label={t('cf.rate')} testid="cf-rate" value={fmtPct(r.summary.rate, lang)}
                  sub={t('cf.rateSub', { n: fmtNumber(r.summary.fit, lang), total: fmtNumber(r.summary.cases, lang) })}
                  onClick={() => setList({ title: t('cf.devCases'), filter: { conformance: 'deviating' } })} />
                <Tile label={t('cf.fitness')} value={r.summary.mean_fitness === null ? '–' : r.summary.mean_fitness.toLocaleString(lang, { maximumFractionDigits: 2, minimumFractionDigits: 2 })} sub={t('cf.fitnessSub')} />
                {DEV_CLASSES.map((c) => (
                  <Tile key={c} icon={<DevIcon c={c} size={14} />} label={t(`cf.class.${c}`)} value={fmtNumber(r.by_class[c], lang)}
                    sub={fmtPct(r.summary.cases ? r.by_class[c] / r.summary.cases : null, lang)}
                    onClick={r.by_class[c] ? () => devList(classTitle(c), { deviation: { class: c } }) : undefined} />
                ))}
              </div>

              <Card title={t('cf.deviations')} bodyClass="p-0">
                {r.table.length === 0 ? (
                  <p className="p-6 text-center text-muted">{t('cf.noDeviations')}</p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left">
                      <thead className="sticky top-0 bg-surface-2 text-muted">
                        <tr>
                          <th scope="col" className="px-4 py-2 font-medium">{t('cf.col.type')}</th>
                          <th scope="col" className="px-3 py-2 font-medium">{t('cf.col.step')}</th>
                          <th scope="col" className="px-3 py-2 font-medium">{t('cf.col.what')}</th>
                          <th scope="col" className="px-3 py-2 text-right font-medium">{t('cf.col.cases')}</th>
                          <th scope="col" className="px-4 py-2 text-right font-medium">{t('cf.col.occ')}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(allRows ? r.table : r.table.slice(0, 10)).map((d) => {
                          const title = classTitle(d.class, d.activity)
                          const open = () => devList(title, { deviation: { class: d.class, activity: d.activity, ...(d.detail ? { detail: d.detail } : {}) } })
                          return (
                            <tr key={`${d.class}|${d.activity}|${d.detail}`} tabIndex={0} onClick={open} onKeyDown={(e) => e.key === 'Enter' && open()}
                              className="cursor-pointer border-t border-line hover:bg-surface-2" aria-label={`${title}: ${d.cases}`}>
                              <td className="whitespace-nowrap px-4 py-2"><span className="inline-flex items-center gap-1.5"><DevIcon c={d.class} />{t(`cf.class.${d.class}`)}</span></td>
                              <td className="px-3 py-2 font-medium">{d.activity}</td>
                              <td className="px-3 py-2 text-muted">{describeDev({ ...d, n: null }, t)}</td>
                              <td className="tabular whitespace-nowrap px-3 py-2 text-right">
                                <span className="inline-flex items-center gap-2">
                                  <span className="hidden h-1.5 w-20 rounded-full bg-surface-2 sm:block" aria-hidden>
                                    <span className="block h-1.5 rounded-full bg-accent" style={{ width: `${Math.max(3, d.share * 100)}%` }} />
                                  </span>
                                  <span className="font-semibold">{fmtNumber(d.cases, lang)}</span>
                                  <span className="w-12 text-[0.85em] text-muted">{fmtPct(d.share, lang)}</span>
                                </span>
                              </td>
                              <td className="tabular px-4 py-2 text-right text-muted">{fmtNumber(d.occurrences, lang)}</td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                    {r.table.length > 10 && (
                      <div className="border-t border-line px-4 py-2">
                        <button onClick={() => setAllRows(!allRows)} className="text-[0.9em] text-accent hover:underline">
                          {allRows ? t('cf.showLess') : t('cf.showAll', { n: r.table.length })}
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </Card>

              <div className="grid grid-cols-1 gap-4 xl:grid-cols-[3fr_2fr]">
                <StepsCard m={m} steps={r.steps} onSave={(limits) => patch.mutate({ limits })} saving={patch.isPending} error={patch.error}
                  onStep={(label, c) => devList(classTitle(c, label), { deviation: { class: c, activity: label } })} />
                <Card title={t('cf.fitDist')} actions={<button onClick={() => setHistTable(!histTable)} className="text-[0.9em] text-accent hover:underline">{histTable ? t('ov.chartView') : t('ov.tableView')}</button>}>
                  {histTable ? (
                    <table className="w-full text-left">
                      <thead className="text-muted"><tr><th scope="col" className="py-1 font-medium">{t('cf.fitBucket')}</th><th scope="col" className="py-1 text-right font-medium">{t('cf.col.cases')}</th></tr></thead>
                      <tbody>{r.fitness_hist.map((b) => <tr key={b.bucket} className="border-t border-line"><td className="py-1">{bucketLabel(b.bucket)}</td><td className="tabular py-1 text-right">{b.cases}</td></tr>)}</tbody>
                    </table>
                  ) : (
                    <Chart
                      height={240}
                      ariaLabel={t('cf.fitDist')}
                      option={{
                        grid: { left: 8, right: 12, top: 12, bottom: 8, containLabel: true },
                        tooltip: { trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: th.line, opacity: 0.35 } } },
                        xAxis: { type: 'category', data: r.fitness_hist.map((b) => bucketLabel(b.bucket)), ...axisStyle(th), axisLabel: { ...axisStyle(th).axisLabel, interval: 1, hideOverlap: true } },
                        yAxis: { type: 'value', minInterval: 1, ...axisStyle(th), axisLine: { show: false } },
                        series: [{ name: t('cf.col.cases'), type: 'bar', data: r.fitness_hist.map((b) => b.cases), barMaxWidth: 26, itemStyle: { color: th.accent, borderRadius: [4, 4, 0, 0] } }],
                      }}
                    />
                  )}
                </Card>
              </div>

              <CaseTable ds={dataset} extra={{ conformance: 'deviating' }} title={t('cf.devCases')} size={25} />
            </>
          )}
        </>
      )}
      <CaseListDrawer list={list} onClose={() => setList(null)} />
    </div>
  )
}

function StepsCard({ m, steps, onSave, saving, error, onStep }: {
  m: TargetModel
  steps: { label: string; done: number; missing: number; wrong_order: number; extra: number }[]
  onSave: (limits: Record<string, number | null>) => void
  saving: boolean
  error: unknown
  onStep: (label: string, c: DevClass) => void
}) {
  const { t, lang } = useI18n()
  const { dataset } = useApp()
  const initial = useMemo(() => Object.fromEntries(m.tasks.map((x) => [x.label, x.limit === null ? '' : String(x.limit)])), [m])
  const [lim, setLim] = useState<Record<string, string>>(initial)
  useEffect(() => setLim(initial), [initial])
  const dirty = m.tasks.some((x) => (lim[x.label] ?? '') !== initial[x.label])
  const byLabel = Object.fromEntries(steps.map((s) => [s.label, s]))
  const suggest = useMutation({
    mutationFn: () => api.get<{ limits: Record<string, number> }>(`/api/datasets/${dataset!.id}/model/suggest`),
    onSuccess: (s) => setLim((cur) => ({ ...cur, ...Object.fromEntries(Object.entries(s.limits).filter(([k]) => k in cur).map(([k, v]) => [k, String(v)])) })),
  })
  const count = (label: string, c: DevClass, n: number) =>
    n ? <button onClick={() => onStep(label, c)} className="inline-flex items-center gap-1 hover:underline" aria-label={`${t(`cf.class.${c}`)}: ${n}`}><DevIcon c={c} size={13} />{fmtNumber(n, lang)}</button> : <span className="text-muted">–</span>

  return (
    <Card title={t('cf.steps')} actions={m.product ? undefined : <Button size="sm" icon={<Wand2 size={14} />} onClick={() => suggest.mutate()} disabled={suggest.isPending}>{t('cf.suggestLimits')}</Button>} bodyClass="p-0">
      {!m.product && <p className="px-4 pt-3 text-[0.9em] text-muted">{t('cf.stepsHint')}</p>}
      <div className="overflow-auto">
        <table className="w-full text-left">
          <thead className="text-muted">
            <tr>
              <th scope="col" className="px-4 py-2 font-medium">{t('cf.col.step')}</th>
              <th scope="col" className="px-2 py-2 text-right font-medium">{t('cf.col.done')}</th>
              <th scope="col" className="px-2 py-2 font-medium"><span className="sr-only">{t('cf.class.missing')}</span><DevIcon c="missing" size={14} /></th>
              <th scope="col" className="px-2 py-2 font-medium"><span className="sr-only">{t('cf.class.wrong_order')}</span><DevIcon c="wrong_order" size={14} /></th>
              <th scope="col" className="px-2 py-2 font-medium"><span className="sr-only">{t('cf.class.extra')}</span><DevIcon c="extra" size={14} /></th>
              <th scope="col" className="px-4 py-2 font-medium">{t('cf.col.allowed')}</th>
            </tr>
          </thead>
          <tbody>
            {m.tasks.map((x, i) => {
              const s = byLabel[x.label]
              return (
                <tr key={x.label} className="border-t border-line">
                  <td className="px-4 py-1.5">
                    <span className="tabular mr-2 text-muted">{i + 1}</span>
                    <span className="font-medium">{x.label}</span>
                    {x.optional && <span className="ml-2 text-[0.85em] text-muted">{t('cf.optional')}</span>}
                    {x.loop && <span className="ml-2 text-[0.85em] text-muted">↻ {t('cf.loop')}</span>}
                  </td>
                  <td className="tabular px-2 py-1.5 text-right">{fmtNumber(s?.done ?? 0, lang)}</td>
                  <td className="tabular px-2 py-1.5">{count(x.label, 'missing', s?.missing ?? 0)}</td>
                  <td className="tabular px-2 py-1.5">{count(x.label, 'wrong_order', s?.wrong_order ?? 0)}</td>
                  <td className="tabular px-2 py-1.5">{count(x.label, 'extra', s?.extra ?? 0)}</td>
                  <td className="px-4 py-1.5">
                    <input type="number" min={1} placeholder="∞" disabled={!!m.product} aria-label={`${t('cf.col.allowed')}: ${x.label}`} title={t('cf.unlimited')}
                      value={lim[x.label] ?? ''} onChange={(e) => setLim({ ...lim, [x.label]: e.target.value })} className={clsx(inputCls, 'h-8 w-16')} />
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <div className={clsx('flex items-center gap-3 border-t border-line px-4 py-3', m.product && 'hidden')}>
        <Button size="sm" variant="primary" disabled={!dirty || saving}
          onClick={() => onSave(Object.fromEntries(m.tasks.map((x) => [x.label, (lim[x.label] ?? '').trim() === '' ? null : Math.max(1, Number(lim[x.label]) || 1)])))}>
          {saving ? t('cf.uploading') : t('cf.saveLimits')}
        </Button>
        {!!error && <ErrorBox error={error} />}
      </div>
    </Card>
  )
}
