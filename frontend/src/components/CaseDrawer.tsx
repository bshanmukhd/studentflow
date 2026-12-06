import { useQuery } from '@tanstack/react-query'
import { Filter, X } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { api, type CaseConformance, type CaseRow, type EventRow } from '../lib/api'
import { DevIcon, describeDev } from '../lib/deviations'
import { fmtDateTime, fmtDuration, labelOf } from '../lib/format'
import { useI18n } from '../lib/i18n'
import { useApp } from '../lib/state'
import { StatusBadge } from './StatusBadge'
import { Badge, Button, ErrorBox, Loading } from './ui'

const HIDDEN = new Set(['case_id', 'variant', 'start_ts', 'end_ts', 'n_events', 'duration_s', 'is_complete', 'sf_instructor', 'sf_student', 'sf_semester', 'n_activities', 'last_activity', 'variant_id'])

/** Case detail: slides in from the right whenever ?case=<id> is in the URL. */
export function CaseDrawer() {
  const { t, lang } = useI18n()
  const { dataset, caseId, openCase, setFilters } = useApp()
  const closeRef = useRef<HTMLButtonElement>(null)
  const q = useQuery({
    queryKey: ['case', dataset?.id, caseId],
    queryFn: () => api.get<{ case: CaseRow; events: EventRow[]; conformance: CaseConformance }>(`/api/datasets/${dataset!.id}/cases/${encodeURIComponent(caseId!)}`),
    enabled: !!dataset && !!caseId,
  })
  useEffect(() => {
    if (!caseId) return
    closeRef.current?.focus()
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && openCase(null)
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [caseId, openCase])
  if (!caseId || !dataset) return null

  const c = q.data?.case
  const events = q.data?.events ?? []
  const conf = q.data?.conformance ?? null
  const devAt = new Map((conf?.deviations ?? []).filter((d) => d.event_idx !== null).map((d) => [d.event_idx as number, d]))
  const eventAttrs = dataset.meta.event_attributes ?? []

  return (
    <>
      <div className="fixed inset-0 z-40 bg-black/20" onClick={() => openCase(null)} aria-hidden />
      <aside role="dialog" aria-modal="true" aria-label={t('case.title', { id: caseId })} className="fixed inset-y-0 right-0 z-50 flex w-[min(56rem,92vw)] flex-col border-l border-line bg-surface shadow-2xl">
        <header className="flex items-center gap-3 border-b border-line px-5 py-3">
          <h2 className="font-mono text-lg font-semibold">{t('case.title', { id: caseId })}</h2>
          {c && <StatusBadge complete={c.is_complete} instructor={c.sf_instructor} />}
          <div className="ml-auto flex items-center gap-2">
            <Button size="sm" icon={<Filter size={14} />} onClick={() => { setFilters((f) => ({ ...f, cases: [caseId] })); openCase(null) }}>
              {t('case.filterTo')}
            </Button>
            <button ref={closeRef} onClick={() => openCase(null)} className="rounded-lg p-1.5 hover:bg-surface-2" aria-label={t('g.close')}>
              <X size={18} aria-hidden />
            </button>
          </div>
        </header>
        <div className="flex-1 overflow-auto p-5">
          {q.isLoading && <Loading />}
          {q.error && <ErrorBox error={q.error} onRetry={() => q.refetch()} />}
          {c && (
            <div className="flex flex-col gap-5">
              <dl className="grid grid-cols-2 gap-x-6 gap-y-2 sm:grid-cols-4">
                <Item k={t('col.student')} v={c.sf_student} />
                <Item k={t('col.semester')} v={c.sf_semester} />
                <Item k={t('col.start')} v={fmtDateTime(c.start_ts, lang)} />
                <Item k={t('col.duration')} v={fmtDuration(c.duration_s, lang)} />
              </dl>
              <section>
                <h3 className="mb-2 font-semibold">{t('case.attributes')}</h3>
                <dl className="grid grid-cols-2 gap-x-6 gap-y-1.5 sm:grid-cols-3">
                  {Object.entries(c)
                    .filter(([k]) => !HIDDEN.has(k))
                    .map(([k, v]) => (
                      <Item key={k} k={labelOf(k)} v={v === null ? '–' : String(v)} />
                    ))}
                </dl>
              </section>
              {conf && (
                <section aria-label={t('cf.case')}>
                  <h3 className="mb-2 flex items-center gap-2 font-semibold">
                    {t('cf.case')}
                    {conf.n_dev === 0 ? <Badge tone="ok">{t('cf.caseFit')}</Badge> : <Badge tone="warn">{t('cf.caseDevs', { n: conf.n_dev, f: conf.fitness.toLocaleString(lang, { maximumFractionDigits: 2 }) })}</Badge>}
                  </h3>
                  {conf.deviations.length > 0 && (
                    <ul className="flex flex-col gap-1 rounded-lg border border-line p-2">
                      {conf.deviations.map((d) => (
                        <li key={d.seq} className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 px-1 py-0.5">
                          <span className="inline-flex items-center gap-1.5 self-center"><DevIcon c={d.class} size={15} /><span className="font-medium">{t(`cf.class.${d.class}`)}</span></span>
                          <span className="font-medium">{d.activity}</span>
                          <span className="text-muted">{describeDev(d, t)}</span>
                          {d.document_number && <span className="font-mono text-[0.9em]">{d.document_type ? `${d.document_type} ` : ''}{d.document_number}</span>}
                          {d.ts && <span className="tabular text-[0.9em] text-muted">{fmtDateTime(d.ts, lang)}</span>}
                        </li>
                      ))}
                    </ul>
                  )}
                </section>
              )}
              <section>
                <h3 className="mb-2 font-semibold">{t('case.events', { n: events.length })}</h3>
                <div className="overflow-auto rounded-lg border border-line">
                  <table className="w-full text-left">
                    <thead className="bg-surface-2 text-muted">
                      <tr>
                        <th scope="col" className="px-3 py-2 font-medium">#</th>
                        <th scope="col" className="px-3 py-2 font-medium">{t('col.activity')}</th>
                        <th scope="col" className="px-3 py-2 font-medium">{t('col.timestamp')}</th>
                        <th scope="col" className="px-3 py-2 font-medium">{t('col.since')}</th>
                        <th scope="col" className="px-3 py-2 font-medium">{t('col.user')}</th>
                        <th scope="col" className="px-3 py-2 font-medium">{t('col.document')}</th>
                        <th scope="col" className="px-3 py-2 font-medium">{t('col.docType')}</th>
                        {eventAttrs.map((a) => (
                          <th key={a} scope="col" className="px-3 py-2 font-medium">{labelOf(a)}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {events.map((e, i) => {
                        const prev = events[i - 1]
                        const gap = prev ? (new Date(e.ts.replace(' ', 'T')).getTime() - new Date(prev.ts.replace(' ', 'T')).getTime()) / 1000 : null
                        return (
                          <tr key={e.eid} className="border-t border-line">
                            <td className="tabular px-3 py-1.5 text-muted">{i + 1}</td>
                            <td className="px-3 py-1.5 font-medium">
                              <span className="inline-flex items-center gap-1.5">
                                {e.activity}
                                {devAt.has(e.event_idx) && (
                                  <span title={`${t(`cf.class.${devAt.get(e.event_idx)!.class}`)}: ${describeDev(devAt.get(e.event_idx)!, t)}`} className="inline-flex">
                                    <DevIcon c={devAt.get(e.event_idx)!.class} size={14} />
                                    <span className="sr-only">{t(`cf.class.${devAt.get(e.event_idx)!.class}`)}</span>
                                  </span>
                                )}
                              </span>
                            </td>
                            <td className="tabular whitespace-nowrap px-3 py-1.5">{fmtDateTime(e.ts, lang)}</td>
                            <td className="tabular whitespace-nowrap px-3 py-1.5 text-muted">{gap === null ? '' : fmtDuration(gap, lang)}</td>
                            <td className="whitespace-nowrap px-3 py-1.5">{e.resource ?? '–'}</td>
                            <td className="px-3 py-1.5 font-mono">{e.document_number ?? '–'}</td>
                            <td className="px-3 py-1.5 text-muted">{e.document_type ?? ''}</td>
                            {eventAttrs.map((a) => (
                              <td key={a} className="px-3 py-1.5">{e[a] === null || e[a] === undefined ? '' : String(e[a])}</td>
                            ))}
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              </section>
            </div>
          )}
        </div>
      </aside>
    </>
  )
}

function Item({ k, v }: { k: string; v: string | null | undefined }) {
  return (
    <div className="min-w-0">
      <dt className="text-[0.85em] text-muted">{k}</dt>
      <dd className="truncate" title={v ?? undefined}>{v ?? '–'}</dd>
    </div>
  )
}
