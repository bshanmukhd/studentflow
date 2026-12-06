import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { Plus, Trash2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { CaseListDrawer, type CaseList } from '../components/CaseListDrawer'
import { Chart, axisStyle, useChartTheme } from '../components/Chart'
import { KpiBuilder } from '../components/KpiBuilder'
import { Badge, Button, Card, ErrorBox, Loading } from '../components/ui'
import { api, fParam, type Breakdown, type Kpi, type KpiDef } from '../lib/api'
import { fmtNumber, labelOf } from '../lib/format'
import { useI18n } from '../lib/i18n'
import { fmtKpi, kpiCaseConds, localized } from '../lib/kpi'
import { useApp, type Filters } from '../lib/state'

type KpisResp = { kpis: Kpi[]; breakdown_attributes: string[] }

function strip(k: Kpi): KpiDef {
  // send only the definition, not computed values
  const { value: _v, numerator: _n, n: _c, error: _e, ...d } = k
  void _v; void _n; void _c; void _e
  return d
}

export function KpiPage() {
  const { t, lang } = useI18n()
  const qc = useQueryClient()
  const { dataset, filters } = useApp()
  const [selId, setSelId] = useState<string | null>(null)
  const [building, setBuilding] = useState(false)
  const [list, setList] = useState<CaseList>(null)

  const q = useQuery({
    queryKey: ['kpis', dataset?.id, filters],
    queryFn: () => api.get<KpisResp>(`/api/datasets/${dataset!.id}/kpis`, { f: fParam(filters) }),
    enabled: !!dataset,
    placeholderData: keepPreviousData,
  })
  const kpis = useMemo(() => q.data?.kpis ?? [], [q.data])
  const sel = kpis.find((k) => k.id === selId) ?? kpis[0]
  const del = useMutation({
    mutationFn: (id: string) => api.del(`/api/datasets/${dataset!.id}/kpis/${id}`),
    onSuccess: () => { setSelId(null); qc.invalidateQueries({ queryKey: ['kpis'] }); qc.invalidateQueries({ queryKey: ['overview'] }) },
  })

  if (!dataset) return null
  const groups: [string, Kpi[]][] = [
    [t('kpi.library'), kpis.filter((k) => k.source === 'library')],
    [t('kpi.mine'), kpis.filter((k) => k.source === 'custom')],
  ]

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center gap-3">
        <h1 className="mr-auto text-xl font-semibold">{t('kpi.title')}</h1>
        <Button variant="primary" icon={<Plus size={16} />} onClick={() => setBuilding(true)}>{t('kpi.new')}</Button>
      </div>
      {q.error && <ErrorBox error={q.error} onRetry={() => q.refetch()} />}
      {q.isLoading && <Loading />}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[20rem_1fr]">
        <nav aria-label={t('kpi.title')} className="flex flex-col gap-4">
          {groups.map(([label, items]) => (
            <Card key={label} title={label} bodyClass="p-1.5">
              {items.length === 0 && <p className="p-2 text-[0.9em] text-muted">{t('kpi.none')}</p>}
              <ul>
                {items.map((k) => (
                  <li key={k.id}>
                    <button
                      onClick={() => { setSelId(k.id); setBuilding(false) }}
                      aria-current={!building && sel?.id === k.id}
                      className={clsx('flex w-full items-baseline justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left hover:bg-surface-2', !building && sel?.id === k.id && 'bg-accent-soft')}
                    >
                      <span className="min-w-0 truncate">{localized(k.name, lang)}</span>
                      <span className="tabular shrink-0 font-medium">{k.error ? '!' : fmtKpi(k, k.value, lang)}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </Card>
          ))}
        </nav>
        <div className="min-w-0">
          {building ? (
            <KpiBuilder
              onCancel={() => setBuilding(false)}
              onSaved={async (id) => {
                await qc.invalidateQueries({ queryKey: ['kpis'] })
                qc.invalidateQueries({ queryKey: ['overview'] })
                setSelId(id)
                setBuilding(false)
              }}
            />
          ) : (
            sel && <KpiDetail k={sel} attrs={q.data?.breakdown_attributes ?? []} filters={filters} onList={setList}
              onDelete={() => window.confirm(t('kpi.confirmDelete', { name: localized(sel.name, lang) })) && del.mutate(sel.id)} />
          )}
        </div>
      </div>
      <CaseListDrawer list={list} onClose={() => setList(null)} />
    </div>
  )
}

function attrLabel(a: string, t: (k: string) => string) {
  const key = `kpi.attr.${a}`
  const v = t(key)
  return v === key ? labelOf(a) : v
}

function KpiDetail({ k, attrs, filters, onList, onDelete }: { k: Kpi; attrs: string[]; filters: Filters; onList: (l: CaseList) => void; onDelete: () => void }) {
  const { t, lang } = useI18n()
  const th = useChartTheme()
  const { dataset } = useApp()
  const [by, setBy] = useState('sf_semester')
  const [period, setPeriod] = useState<'month' | 'semester'>('month')
  const [asTable, setAsTable] = useState(false)
  const def = strip(k)
  const f = JSON.parse(fParam(filters) ?? '{}')
  const byOk = attrs.includes(by) ? by : attrs[0]
  const name = localized(k.name, lang)
  const baseConds = kpiCaseConds(k, lang)

  const bq = useQuery({
    queryKey: ['kpi-breakdown', dataset?.id, k.id, def, byOk, filters],
    queryFn: () => api.post<Breakdown>(`/api/datasets/${dataset!.id}/kpis/breakdown`, { kpi: def, by: byOk, f, limit: 25 }),
    enabled: !!dataset && !!byOk,
    placeholderData: keepPreviousData,
  })
  const tq = useQuery({
    queryKey: ['kpi-series', dataset?.id, k.id, def, period, filters],
    queryFn: () => api.post<{ points: Breakdown['groups'] }>(`/api/datasets/${dataset!.id}/kpis/timeseries`, { kpi: def, period, f }),
    enabled: !!dataset,
    placeholderData: keepPreviousData,
  })

  const groupFilter = (key: string | null, attr: string): Filters => {
    if (key === null) return {}
    if (attr === 'month') {
      const [y, m] = key.split('-').map(Number)
      const last = new Date(Date.UTC(y, m, 0)).getUTCDate()
      return { from: `${key}-01`, to: `${key}-${String(last).padStart(2, '0')}` }
    }
    if (attr === 'sf_semester') return { semesters: [key] }
    if (attr === 'sf_student') return { students: [key] }
    if (attr === 'variant_id') return { variants: [Number(key)] }
    return { conds: [{ label: `${attrLabel(attr, t)} = ${key}`, cond: attr === 'last_activity' ? { last_is: key } : { attr_in: { attr, values: [key] } } }] }
  }
  const openGroup = (key: string | null, attr: string) => {
    const gf = groupFilter(key, attr)
    onList({ title: t('kpi.groupCases', { kpi: name, group: `${attrLabel(attr, t)} ${key ?? '–'}` }), filter: { ...gf, conds: [...(gf.conds ?? []), ...baseConds] } })
  }

  const groups = bq.data?.groups ?? []
  const isShare = k.type === 'share'
  const fmtAxis = (v: number) => (isShare ? `${Math.round(v * 100)} %` : k.type === 'duration' ? fmtKpi(k, v, lang) : String(v))

  const barOption = useMemo(() => {
    const rows = [...groups].reverse() // ECharts draws the first category at the bottom
    return {
      grid: { left: 8, right: 24, top: 8, bottom: 8, containLabel: true },
      tooltip: {
        trigger: 'item',
        formatter: (p: { dataIndex: number }) => {
          const g = rows[p.dataIndex]
          return `<b>${g.key ?? '–'}</b><br/>${fmtKpi(k, g.value, lang)}<br/>${isShare ? t('kpi.basis', { num: g.numerator, n: g.n }) : t('kpi.basisDur', { n: g.n })}`
        },
      },
      xAxis: { type: 'value', ...axisStyle(th), axisLabel: { ...axisStyle(th).axisLabel, formatter: fmtAxis } },
      yAxis: { type: 'category', data: rows.map((g) => g.key ?? '–'), ...axisStyle(th), axisLabel: { ...axisStyle(th).axisLabel, width: 160, overflow: 'truncate' } },
      series: [{ type: 'bar', data: rows.map((g) => g.value), barMaxWidth: 16, itemStyle: { color: th.accent, borderRadius: [0, 4, 4, 0] } }],
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [groups, th, lang, k.type])

  const points = tq.data?.points ?? []
  const lineOption = useMemo(
    () => ({
      grid: { left: 8, right: 16, top: 16, bottom: 8, containLabel: true },
      tooltip: {
        trigger: 'axis',
        formatter: (ps: { dataIndex: number }[]) => {
          const g = points[ps[0].dataIndex]
          return `<b>${g.key}</b><br/>${fmtKpi(k, g.value, lang)}<br/>${isShare ? t('kpi.basis', { num: g.numerator, n: g.n }) : t('kpi.basisDur', { n: g.n })}`
        },
      },
      xAxis: { type: 'category', data: points.map((p) => p.key), ...axisStyle(th), splitLine: { show: false } },
      yAxis: { type: 'value', ...axisStyle(th), axisLine: { show: false }, axisLabel: { ...axisStyle(th).axisLabel, formatter: fmtAxis } },
      series: [{ type: 'line', data: points.map((p) => p.value), lineStyle: { width: 2, color: th.accent }, itemStyle: { color: th.accent }, symbol: 'circle', symbolSize: 8, connectNulls: false }],
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [points, th, lang, k.type],
  )
  const rowH = Math.max(160, groups.length * 26 + 24)

  return (
    <div className="flex flex-col gap-4">
      <Card
        title={name}
        actions={
          <>
            {k.better && <Badge tone="info" icon={false}>{t(`kpi.better.${k.better}`)}</Badge>}
            {k.source === 'custom' && <Button size="sm" variant="danger" icon={<Trash2 size={14} />} onClick={onDelete}>{t('kpi.delete')}</Button>}
          </>
        }
      >
        {k.description && <p className="mb-3 text-muted">{localized(k.description, lang)}</p>}
        {k.error ? (
          <ErrorBox error={t('kpi.error', { e: k.error })} />
        ) : (
          <div className="flex flex-wrap items-baseline gap-4">
            <span className="tabular text-4xl font-semibold" data-testid="kpi-value">{fmtKpi(k, k.value, lang)}</span>
            <button className="text-accent hover:underline" onClick={() => onList({ title: name, filter: { conds: baseConds } })}>
              {isShare ? t('kpi.basis', { num: fmtNumber(k.numerator, lang), n: fmtNumber(k.n, lang) }) : t('kpi.basisDur', { n: fmtNumber(k.n, lang) })}
            </button>
          </div>
        )}
      </Card>

      <Card
        title={
          <span className="flex items-center gap-2">
            {t('kpi.breakdown')}
            <select aria-label={t('kpi.breakdown')} value={byOk} onChange={(e) => setBy(e.target.value)} className="h-8 rounded-lg border border-line bg-surface px-2 font-normal">
              {attrs.map((a) => <option key={a} value={a}>{attrLabel(a, t)}</option>)}
            </select>
          </span>
        }
        actions={<button onClick={() => setAsTable(!asTable)} className="text-[0.9em] text-accent hover:underline">{asTable ? t('ov.chartView') : t('ov.tableView')}</button>}
      >
        {bq.error && <ErrorBox error={bq.error} />}
        {asTable ? (
          <table className="w-full text-left">
            <thead className="text-muted">
              <tr>
                <th scope="col" className="py-1 font-medium">{t('kpi.group')}</th>
                <th scope="col" className="py-1 text-right font-medium">{t('kpi.value')}</th>
                <th scope="col" className="py-1 text-right font-medium">{t('kpi.cases')}</th>
              </tr>
            </thead>
            <tbody>
              {groups.map((g) => (
                <tr key={String(g.key)} tabIndex={0} className="cursor-pointer border-t border-line hover:bg-surface-2" onClick={() => openGroup(g.key, byOk)} onKeyDown={(e) => e.key === 'Enter' && openGroup(g.key, byOk)}>
                  <td className="py-1">{g.key ?? '–'}</td>
                  <td className="tabular py-1 text-right">{fmtKpi(k, g.value, lang)}</td>
                  <td className="tabular py-1 text-right text-muted">{isShare ? `${g.numerator} / ${g.n}` : g.n}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          groups.length > 0 && <Chart option={barOption} height={rowH} ariaLabel={`${name} – ${t('kpi.breakdown')} ${attrLabel(byOk, t)}`} onClick={(p) => openGroup([...groups].reverse()[p.dataIndex].key, byOk)} />
        )}
        {bq.data && bq.data.total_groups > groups.length && (
          <p className="mt-2 text-[0.85em] text-muted">{t('kpi.showing', { n: groups.length, total: bq.data.total_groups })}</p>
        )}
      </Card>

      <Card
        title={t('kpi.overTime')}
        actions={
          <div role="radiogroup" aria-label={t('kpi.overTime')} className="inline-flex rounded-lg border border-line p-0.5">
            {(['month', 'semester'] as const).map((p) => (
              <button key={p} role="radio" aria-checked={period === p} onClick={() => setPeriod(p)}
                className={clsx('h-7 rounded-md px-2.5 text-[0.9em]', period === p ? 'bg-accent text-accent-fg' : 'text-muted hover:text-ink')}>
                {t(`ov.${p}`)}
              </button>
            ))}
          </div>
        }
      >
        {points.length > 0 && <Chart option={lineOption} height={240} ariaLabel={`${name} – ${t('kpi.overTime')}`} onClick={(p) => openGroup(points[p.dataIndex].key, period === 'month' ? 'month' : 'sf_semester')} />}
      </Card>
    </div>
  )
}
