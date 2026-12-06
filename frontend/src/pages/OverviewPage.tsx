import { keepPreviousData, useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { AlertTriangle, ChevronRight, Microscope } from 'lucide-react'
import { useMemo, useState, type ReactNode } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { CaseListDrawer, type CaseList } from '../components/CaseListDrawer'
import { Chart, axisStyle, useChartTheme } from '../components/Chart'
import { Card, ErrorBox, Loading } from '../components/ui'
import { api, fParam, type Overview } from '../lib/api'
import { fmtDate, fmtDuration, fmtNumber, fmtPct } from '../lib/format'
import { useI18n } from '../lib/i18n'
import { localized } from '../lib/kpi'
import { useApp, type Filters } from '../lib/state'

function Tile({ label, value, sub, onClick }: { label: string; value: ReactNode; sub?: ReactNode; onClick?: () => void }) {
  const body = (
    <>
      <div className="text-[0.85em] text-muted">{label}</div>
      <div className="tabular mt-0.5 truncate text-2xl font-semibold">{value}</div>
      {sub && <div className="mt-0.5 truncate text-[0.85em] text-muted">{sub}</div>}
    </>
  )
  const cls = 'min-w-0 rounded-xl border border-line bg-surface px-4 py-3 text-left'
  return onClick ? (
    <button onClick={onClick} className={clsx(cls, 'hover:border-accent/60 hover:bg-surface-2')}>{body}</button>
  ) : (
    <div className={cls}>{body}</div>
  )
}

/** Inclusive date range for a "YYYY-MM" month key. */
function monthRange(k: string): Pick<Filters, 'from' | 'to'> {
  const [y, m] = k.split('-').map(Number)
  const last = new Date(Date.UTC(y, m, 0)).getUTCDate()
  return { from: `${k}-01`, to: `${k}-${String(last).padStart(2, '0')}` }
}

export function OverviewPage() {
  const { t, lang } = useI18n()
  const th = useChartTheme()
  const { dataset, filters, setFilters } = useApp()
  const loc = useLocation()
  const [period, setPeriod] = useState<'month' | 'semester'>('month')
  const [list, setList] = useState<CaseList>(null)
  const [asTable, setAsTable] = useState(false)

  const q = useQuery({
    queryKey: ['overview', dataset?.id, filters],
    queryFn: () => api.get<Overview>(`/api/datasets/${dataset!.id}/overview`, { f: fParam(filters) }),
    enabled: !!dataset,
    placeholderData: keepPreviousData,
  })
  const o = q.data
  const trend = o?.trend[period] ?? []

  const option = useMemo(
    () => ({
      grid: { left: 8, right: 16, top: 16, bottom: 8, containLabel: true },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: th.line, opacity: 0.35 } } },
      xAxis: { type: 'category', data: trend.map((p) => p.key), ...axisStyle(th), splitLine: { show: false } },
      yAxis: { type: 'value', minInterval: 1, ...axisStyle(th), axisLine: { show: false } },
      series: [
        {
          name: t('ov.cases'),
          type: 'bar',
          data: trend.map((p) => p.cases),
          barMaxWidth: 28,
          itemStyle: { color: th.accent, borderRadius: [4, 4, 0, 0] },
          emphasis: { itemStyle: { opacity: 0.85 } },
        },
      ],
    }),
    [trend, th, t],
  )

  if (!dataset) return null
  const tl = o?.tiles
  const issueMax = Math.max(...(o?.top_issues.map((i) => i.cases) ?? [1]), 1)

  function openPeriod(key: string) {
    const f: Filters = period === 'month' ? monthRange(key) : { semesters: [key] }
    setList({ title: t('ov.casesIn', { k: key }), filter: f })
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-baseline gap-3">
        <h1 className="text-xl font-semibold">{t('ov.title')}</h1>
        {tl?.first && <span className="text-muted">{t('ov.span', { a: fmtDate(tl.first, lang), b: fmtDate(tl.last, lang) })}</span>}
      </div>
      {q.error && <ErrorBox error={q.error} onRetry={() => q.refetch()} />}
      {q.isLoading && <Loading />}
      {tl && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-7">
          <Tile label={t('ov.cases')} value={fmtNumber(tl.cases, lang)} onClick={() => setList({ title: t('ov.cases'), filter: {} })} />
          <Tile label={t('ov.students')} value={fmtNumber(tl.students, lang)} />
          <Tile label={t('ov.events')} value={fmtNumber(tl.events, lang)} sub={`${tl.activities} ${t('q.activities')}`} />
          <Tile label={t('ov.medianTpt')} value={fmtDuration(tl.median_throughput_s, lang)} />
          <Tile label={t('ov.meanTpt')} value={fmtDuration(tl.mean_throughput_s, lang)} />
          <Tile
            label={t('ov.completion')}
            value={fmtPct(tl.completion_rate, lang)}
            sub={t('ov.ofCases', { n: fmtNumber(Math.round((tl.completion_rate ?? 0) * tl.cases), lang), total: fmtNumber(tl.cases, lang) })}
            onClick={() => setList({ title: t('f.status.incomplete'), filter: { status: 'incomplete' } })}
          />
          <Tile
            label={t('ov.conformance')}
            value={tl.conformance_rate === null ? '–' : fmtPct(tl.conformance_rate, lang)}
            sub={tl.conformance_rate === null ? t('ov.conformanceLater') : undefined}
            onClick={tl.conformance_rate === null ? undefined : () => setList({ title: t('cf.devCases'), filter: { conformance: 'deviating' } })}
          />
        </div>
      )}

      {o && (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-[3fr_2fr]">
          <Card
            title={t('ov.trend', { p: t(period === 'month' ? 'ov.monthWord' : 'ov.semesterWord') })}
            actions={
              <>
                <div role="radiogroup" aria-label={t('ov.trend', { p: '' })} className="inline-flex rounded-lg border border-line p-0.5">
                  {(['month', 'semester'] as const).map((p) => (
                    <button key={p} role="radio" aria-checked={period === p} onClick={() => setPeriod(p)}
                      className={clsx('h-7 rounded-md px-2.5 text-[0.9em]', period === p ? 'bg-accent text-accent-fg' : 'text-muted hover:text-ink')}>
                      {t(`ov.${p}`)}
                    </button>
                  ))}
                </div>
                <button onClick={() => setAsTable(!asTable)} className="text-[0.9em] text-accent hover:underline">
                  {asTable ? t('ov.chartView') : t('ov.tableView')}
                </button>
              </>
            }
          >
            {asTable ? (
              <table className="w-full text-left">
                <thead className="text-muted">
                  <tr><th scope="col" className="py-1 font-medium">{t(`ov.${period}`)}</th><th scope="col" className="py-1 text-right font-medium">{t('ov.cases')}</th><th scope="col" className="py-1 text-right font-medium">{t('ov.students')}</th></tr>
                </thead>
                <tbody>
                  {trend.map((p) => (
                    <tr key={p.key} className="cursor-pointer border-t border-line hover:bg-surface-2" tabIndex={0} onClick={() => openPeriod(p.key)} onKeyDown={(e) => e.key === 'Enter' && openPeriod(p.key)}>
                      <td className="py-1">{p.key}</td><td className="tabular py-1 text-right">{p.cases}</td><td className="tabular py-1 text-right">{p.students}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <Chart option={option} height={280} ariaLabel={t('ov.trend', { p: t(period === 'month' ? 'ov.monthWord' : 'ov.semesterWord') })} onClick={(p) => openPeriod(p.name)} />
            )}
          </Card>

          <Card title={<span className="inline-flex items-center gap-2"><AlertTriangle size={16} className="text-warn" aria-hidden />{t('ov.issues')}</span>}>
            <p className="mb-2 text-[0.9em] text-muted">{t('ov.issuesHint')}</p>
            {o.top_issues.length === 0 ? (
              <p className="py-6 text-center text-muted">{t('ov.noIssues')}</p>
            ) : (
              <ul className="flex flex-col">
                {o.top_issues.map((i) => {
                  const name = localized(i.name, lang)
                  const active = filters.conds?.some((c) => c.label === name)
                  return (
                    <li key={i.id} className="flex items-center gap-1">
                      <button
                        onClick={() => setFilters((f) => ({ ...f, conds: active ? (f.conds ?? []).filter((c) => c.label !== name) : [...(f.conds ?? []), { label: name, cond: i.cond }] }))}
                        aria-pressed={active}
                        aria-label={t('ov.issueRow', { name, n: i.cases, p: fmtPct(i.share, lang, 1) })}
                        className={clsx('grid min-w-0 flex-1 grid-cols-[1fr_auto_auto] items-center gap-3 rounded-lg px-2 py-2 text-left hover:bg-surface-2', active && 'bg-accent-soft')}
                      >
                        <span className="min-w-0">
                          <span className="block truncate font-medium">{name}</span>
                          <span className="mt-1 block h-1.5 rounded-full bg-surface-2" aria-hidden>
                            <span className="block h-1.5 rounded-full bg-warn" style={{ width: `${(i.cases / issueMax) * 100}%` }} />
                          </span>
                        </span>
                        <span className="tabular text-right">
                          <span className="font-semibold">{fmtNumber(i.cases, lang)}</span>
                          <span className="ml-1 text-[0.85em] text-muted">({fmtPct(i.share, lang)})</span>
                        </span>
                        <ChevronRight size={16} className="text-muted" aria-hidden />
                      </button>
                      <Link
                        to={`/rootcause?${new URLSearchParams([...new URLSearchParams(loc.search).entries()].filter(([k]) => k !== 'case').concat([['issue', `kpi:${i.id}`]])).toString()}`}
                        className="rounded-lg p-2 text-muted hover:bg-surface-2 hover:text-accent"
                        aria-label={`${t('ov.why')}: ${name}`}
                        title={t('ov.why')}
                      >
                        <Microscope size={16} aria-hidden />
                      </Link>
                    </li>
                  )
                })}
              </ul>
            )}
          </Card>
        </div>
      )}
      <CaseListDrawer list={list} onClose={() => setList(null)} />
    </div>
  )
}
