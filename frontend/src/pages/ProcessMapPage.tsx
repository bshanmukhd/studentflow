import { keepPreviousData, useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { Filter, Map as MapIcon, Repeat, Table2, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { ProcessGraph, type MapMode, type Selection } from '../components/ProcessGraph'
import { Button, Card, EmptyState, ErrorBox, Loading, Stat } from '../components/ui'
import { api, fParam, type Dfg } from '../lib/api'
import { durationRamp, selectEdges, happyPairs } from '../lib/dfgLayout'
import { fmtDuration, fmtNumber } from '../lib/format'
import { useI18n } from '../lib/i18n'
import { useApp, type Filters } from '../lib/state'
import { useDark } from '../lib/useDark'
import { CaseTable } from './DataPage'

function useDebounced<T>(v: T, ms = 200): T {
  const [d, setD] = useState(v)
  useEffect(() => {
    const id = setTimeout(() => setD(v), ms)
    return () => clearTimeout(id)
  }, [v, ms])
  return d
}

function Slider({ id, label, value, onChange }: { id: string; label: string; value: number; onChange: (v: number) => void }) {
  return (
    <div className="flex items-center gap-2">
      <label htmlFor={id} className="text-muted">{label}</label>
      <input id={id} type="range" min={5} max={100} step={5} value={value} onChange={(e) => onChange(Number(e.target.value))} className="w-28 accent-[var(--accent)]" />
      <output htmlFor={id} className="tabular w-12 whitespace-nowrap text-right font-medium">{value} %</output>
    </div>
  )
}

export function ProcessMapPage() {
  const { t, lang } = useI18n()
  const dark = useDark()
  const { dataset, filters, setFilters } = useApp()
  const [mode, setMode] = useState<MapMode>(() => (localStorage.getItem('sf-map-mode') as MapMode) || 'frequency')
  const [actPct, setActPct] = useState(100)
  const [pathPct, setPathPct] = useState(80)
  const [happyOn, setHappyOn] = useState(false)
  const [table, setTable] = useState(false)
  const [sel, setSel] = useState<Selection>(null)
  const dAct = useDebounced(actPct)

  useEffect(() => localStorage.setItem('sf-map-mode', mode), [mode])
  useEffect(() => setSel(null), [filters, dataset?.id])

  const q = useQuery({
    queryKey: ['dfg', dataset?.id, filters, dAct],
    queryFn: () => api.get<Dfg>(`/api/datasets/${dataset!.id}/dfg`, { f: fParam(filters), act_pct: dAct / 100 }),
    enabled: !!dataset,
    placeholderData: keepPreviousData,
  })
  const dfg = q.data

  const shownEdges = useMemo(() => (dfg ? selectEdges(dfg.edges, pathPct / 100, happyPairs(dfg.happy_path)) : []), [dfg, pathPct])
  const realEdges = (dfg?.edges ?? []).filter((e) => e.source !== '__start__' && e.target !== '__end__')
  const shownReal = shownEdges.filter((e) => e.source !== '__start__' && e.target !== '__end__')
  const durations = shownReal.map((e) => e.median_s).filter((x): x is number => x !== null)

  const selFilter: Filters | null = sel
    ? sel.kind === 'node'
      ? { has: [sel.id] }
      : { edge: [sel.source, sel.target] }
    : null
  const selTitle = sel ? (sel.kind === 'node' ? t('map.selNode', { a: sel.id }) : t('map.selEdge', { s: sel.source, t: sel.target })) : ''
  const selEdge = sel?.kind === 'edge' ? dfg?.edges.find((e) => e.source === sel.source && e.target === sel.target) : undefined
  const selNode = sel?.kind === 'node' ? dfg?.nodes.find((n) => n.id === sel.id) : undefined

  if (!dataset) return null

  return (
    <div className="flex h-full flex-col gap-3">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
        <h1 className="mr-2 text-xl font-semibold">{t('map.title')}</h1>
        <div role="radiogroup" aria-label={t('map.mode')} className="inline-flex rounded-lg border border-line bg-surface p-0.5">
          {(['frequency', 'performance'] as const).map((m) => (
            <button key={m} role="radio" aria-checked={mode === m} onClick={() => setMode(m)}
              className={clsx('h-8 rounded-md px-3', mode === m ? 'bg-accent text-accent-fg' : 'text-muted hover:text-ink')}>
              {t(`map.${m}`)}
            </button>
          ))}
        </div>
        <Slider id="act-pct" label={t('map.activities')} value={actPct} onChange={setActPct} />
        <Slider id="path-pct" label={t('map.paths')} value={pathPct} onChange={setPathPct} />
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={happyOn} onChange={(e) => setHappyOn(e.target.checked)} className="accent-[var(--accent)]" />
          {t('map.happy')}
        </label>
        <Button size="sm" className="ml-auto" onClick={() => setTable(!table)} icon={table ? <MapIcon size={15} /> : <Table2 size={15} />}>
          {table ? t('map.graph') : t('map.table')}
        </Button>
      </div>

      {q.error && <ErrorBox error={q.error} onRetry={() => q.refetch()} />}
      {q.isLoading && <Loading />}
      {dfg && dfg.nodes.length === 0 && (
        <Card><EmptyState title={t('map.empty')} /></Card>
      )}

      {dfg && dfg.nodes.length > 0 && (
        <div className="flex h-[calc(100vh-12rem)] min-h-[480px] gap-3">
          <div className="relative flex min-w-0 flex-1 flex-col overflow-hidden rounded-xl border border-line bg-surface">
            {table ? (
              <EdgeTable dfg={dfg} onSelect={setSel} />
            ) : (
              <div className="min-h-0 flex-1" aria-label={t('map.title')} role="figure">
                <ProcessGraph dfg={dfg} mode={mode} pathPct={pathPct / 100} happyOn={happyOn} selection={sel} onSelect={setSel} />
              </div>
            )}
            {/* legend */}
            <div className="flex flex-wrap items-center gap-x-5 gap-y-1 border-t border-line px-3 py-2 text-[0.85em] text-muted">
              <span className="tabular">
                {t('map.shown', {
                  a: dfg.nodes.length, at: dfg.activities.length,
                  p: shownReal.length, pt: realEdges.length,
                })}
              </span>
              <span className="inline-flex items-center gap-2">
                <svg width="46" height="12" aria-hidden><line x1="2" y1="3" x2="44" y2="3" stroke="currentColor" strokeWidth="1.25" /><line x1="2" y1="9" x2="44" y2="9" stroke="currentColor" strokeWidth="5" /></svg>
                {t('map.legendWidth')}
              </span>
              <span className="inline-flex items-center gap-2">
                {t('map.legendColor')}:
                <span className="tabular">{t('map.fast')} {durations.length ? fmtDuration(Math.min(...durations), lang) : ''}</span>
                <span className="inline-flex overflow-hidden rounded-sm" aria-hidden>
                  {durationRamp(dark).map((c) => <span key={c} className="h-2.5 w-4" style={{ background: c }} />)}
                </span>
                <span className="tabular">{durations.length ? fmtDuration(Math.max(...durations), lang) : ''} {t('map.slow')}</span>
              </span>
              <span className="inline-flex items-center gap-1"><Repeat size={12} aria-hidden /> {t('map.legendLoop')}</span>
              {happyOn && <span className="text-accent">{t('map.legendHappy')}</span>}
              {!sel && <span className="ml-auto">{t('map.clickHint')}</span>}
            </div>
            {happyOn && dfg.happy_path.length > 0 && (
              <div className="border-t border-line px-3 py-2 text-[0.9em]" data-testid="happy-path">
                <span className="mr-2 font-medium text-accent">{t('map.happyPath')}:</span>{' '}
                {dfg.happy_path.join(' → ')}
              </div>
            )}
          </div>

          {sel && selFilter && (
            <aside className="flex w-[30rem] max-w-[45%] shrink-0 flex-col gap-3 overflow-auto" aria-label={selTitle}>
              <Card
                title={<span className="break-words">{selTitle}</span>}
                actions={
                  <button onClick={() => setSel(null)} aria-label={t('g.close')} className="rounded p-1 hover:bg-surface-2"><X size={16} aria-hidden /></button>
                }
              >
                <div className="grid grid-cols-2 gap-3">
                  {selNode && <Stat label={t('map.count')} value={fmtNumber(selNode.events, lang)} />}
                  {selNode && <Stat label={t('map.cases')} value={fmtNumber(selNode.cases, lang)} />}
                  {selEdge && <Stat label={t('map.count')} value={fmtNumber(selEdge.count, lang)} sub={`${fmtNumber(selEdge.cases, lang)} ${t('map.cases')}`} />}
                  {selEdge && <Stat label={t('map.median')} value={fmtDuration(selEdge.median_s, lang)} sub={`${t('map.mean')}: ${fmtDuration(selEdge.mean_s, lang)}`} />}
                </div>
                <Button className="mt-3" size="sm" icon={<Filter size={14} />} onClick={() => setFilters((f) => ({ ...f, ...(sel.kind === 'node' ? { has: Array.from(new Set([...(f.has ?? []), sel.id])) } : { edge: [sel.source, sel.target] as [string, string] }) }))}>
                  {t('map.apply')}
                </Button>
              </Card>
              <CaseTable ds={dataset} extra={selFilter} title={t('data.cases')} size={15} />
            </aside>
          )}
        </div>
      )}
    </div>
  )
}

/** Accessible alternative to the graph: every path as a sortable row, keyboard-clickable. */
function EdgeTable({ dfg, onSelect }: { dfg: Dfg; onSelect: (s: Selection) => void }) {
  const { t, lang } = useI18n()
  const rows = dfg.edges.filter((e) => e.source !== '__start__' && e.target !== '__end__')
  const happy = happyPairs(dfg.happy_path)
  return (
    <div className="flex-1 overflow-auto">
      <table className="w-full text-left">
        <thead className="sticky top-0 bg-surface-2 text-muted">
          <tr>
            <th scope="col" className="px-3 py-2 font-medium">{t('map.from')}</th>
            <th scope="col" className="px-3 py-2 font-medium">{t('map.to')}</th>
            <th scope="col" className="px-3 py-2 text-right font-medium">{t('map.count')}</th>
            <th scope="col" className="px-3 py-2 text-right font-medium">{t('map.cases')}</th>
            <th scope="col" className="px-3 py-2 text-right font-medium">{t('map.median')}</th>
            <th scope="col" className="px-3 py-2 text-right font-medium">{t('map.mean')}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((e) => (
            <tr key={`${e.source}>${e.target}`} tabIndex={0} className="cursor-pointer border-t border-line hover:bg-surface-2"
              onClick={() => onSelect({ kind: 'edge', source: e.source, target: e.target })}
              onKeyDown={(ev) => (ev.key === 'Enter' || ev.key === ' ') && (ev.preventDefault(), onSelect({ kind: 'edge', source: e.source, target: e.target }))}>
              <td className="px-3 py-1.5">{e.source}</td>
              <td className="px-3 py-1.5">
                {e.target}
                {happy.has(`${e.source}\u0000${e.target}`) && <span className="ml-2 text-[0.85em] text-accent">· {t('map.happyPath')}</span>}
                {e.source === e.target && <Repeat size={12} className="ml-1 inline text-muted" aria-label={t('map.legendLoop')} />}
              </td>
              <td className="tabular px-3 py-1.5 text-right">{fmtNumber(e.count, lang)}</td>
              <td className="tabular px-3 py-1.5 text-right">{fmtNumber(e.cases, lang)}</td>
              <td className="tabular px-3 py-1.5 text-right">{fmtDuration(e.median_s, lang)}</td>
              <td className="tabular px-3 py-1.5 text-right">{fmtDuration(e.mean_s, lang)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
