import clsx from 'clsx'
import { ArrowDownUp, ArrowLeft, Download } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Card, EmptyState, ErrorBox, Loading, inputCls } from '../components/ui'
import {
  CELL, RUNS, STATUSES, Progress, StatusPill, fmtTs, useCourseSource, useCt, useOverview, useStepLabel,
  type CStatus, type CellState, type PanelId, type RunId, type RunStatus, type StudentRow,
} from '../lib/course'
import { useI18n } from '../lib/i18n'

type Quick = '' | 'notStartedProject' | 'stuck' | 'issues'
type SortKey = 'student' | 'tutorial' | 'project' | 'issues' | 'last' | 'attempts'
const ORDER: CStatus[] = ['stuck', 'in_progress', 'master_data', 'not_started', 'complete_issues', 'complete', 'unconfirmed']

const PANELS: PanelId[] = ['movements', 'operations']
const panelCell = ([done, total]: [number | null, number | null]): CellState => (!done || !total ? 'not_reached' : done < total ? 'partial' : 'done')

export function CourseGroupPage() {
  const { gid } = useParams()
  const ct = useCt()
  const { lang } = useI18n()
  const stepLabel = useStepLabel()
  const cs = useCourseSource()
  const ov = useOverview(cs.source)
  const [q, setQ] = useState('')
  const [quick, setQuick] = useState<Quick>('')
  const [status, setStatus] = useState<{ run: RunId; s: CStatus } | null>(null)
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: 'student', desc: false })
  const [heatRun, setHeatRun] = useState<RunId>('tutorial')
  const [extra, setExtra] = useState(false)
  const g = ov.data?.groups.find((x) => x.id === gid)

  const rows = useMemo(() => {
    if (!g) return []
    const needle = q.trim().toUpperCase()
    const r = g.students.filter((s) => {
      if (needle && !s.student.includes(needle) && !(s.label ?? '').toUpperCase().includes(needle)) return false
      if (quick === 'notStartedProject' && !['not_started', 'master_data'].includes(s.runs.project.status)) return false
      if (quick === 'stuck' && !RUNS.some((run) => s.runs[run].status === 'stuck')) return false
      if (quick === 'issues' && !RUNS.some((run) => s.runs[run].status === 'complete_issues')) return false
      if (status && s.runs[status.run].status !== status.s) return false
      return true
    })
    const key = (s: StudentRow): string | number => {
      switch (sort.key) {
        case 'tutorial':
        case 'project':
          return ORDER.indexOf(s.runs[sort.key].status) * 100 - (s.runs[sort.key].done ?? 0)
        case 'issues':
          return (s.runs.tutorial.issues ?? 0) + (s.runs.project.issues ?? 0)
        case 'last':
          return [s.runs.tutorial.last_activity, s.runs.project.last_activity].filter(Boolean).sort().at(-1) ?? ''
        case 'attempts':
          return (s.runs.tutorial.attempts ?? 0) + (s.runs.project.attempts ?? 0)
        default:
          return s.student
      }
    }
    return [...r].sort((a, b) => {
      const x = key(a), y = key(b)
      return (x < y ? -1 : x > y ? 1 : 0) * (sort.desc ? -1 : 1)
    })
  }, [g, q, quick, status, sort])

  if (ov.isLoading || cs.sources.isLoading) return <Loading />
  if (ov.error) return <ErrorBox error={ov.error} onRetry={() => ov.refetch()} />
  if (!g || !ov.data) return <EmptyState title={ct('noRows')} />
  const steps = ov.data.steps

  const csv = () => {
    const head = ['student', 'label', 'on_roster', ...RUNS.flatMap((r) => [`${r}_status`, `${r}_steps_done`, `${r}_steps_total`, `${r}_next_step`, `${r}_issues`, `${r}_attempts`, `${r}_last_activity`])]
    const esc = (v: unknown) => (v === null || v === undefined ? '' : /[",\n]/.test(String(v)) ? `"${String(v).replaceAll('"', '""')}"` : String(v))
    const lines = rows.map((s) => [s.student, s.label, s.on_roster, ...RUNS.flatMap((r) => {
      const x = s.runs[r]
      return [x.status, x.done, x.total, x.next ? stepLabel(steps, x.next) : '', x.issues, x.attempts, x.last_activity]
    })].map(esc).join(','))
    const url = URL.createObjectURL(new Blob([[head.join(','), ...lines].join('\n')], { type: 'text/csv' }))
    const a = Object.assign(document.createElement('a'), { href: url, download: `${g.id}_students.csv` })
    a.click()
    URL.revokeObjectURL(url)
  }

  const th = (key: SortKey, label: string) => (
    <th scope="col" aria-sort={sort.key === key ? (sort.desc ? 'descending' : 'ascending') : 'none'} className="px-3 py-2 text-left font-medium">
      <button className="inline-flex items-center gap-1 hover:text-ink" onClick={() => setSort({ key, desc: sort.key === key ? !sort.desc : false })}>
        {label}<ArrowDownUp size={12} aria-hidden className={clsx(sort.key !== key && 'opacity-30')} />
      </button>
    </th>
  )
  const runCell = (x: RunStatus) => (
    <div className="flex flex-col gap-1">
      <StatusPill s={x.status} className="self-start" />
      {x.total ? <Progress done={x.done ?? 0} total={x.total} /> : x.status === 'master_data' ? <span className="text-[0.85em] text-muted">{x.materials} mat. · {x.boms} BOM</span> : null}
    </div>
  )

  return (
    <div className="mx-auto flex max-w-7xl flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <Link to="/course" className="inline-flex items-center gap-1 text-muted hover:text-ink"><ArrowLeft size={16} aria-hidden />{ct('back')}</Link>
        <h1 className="text-[1.4em] font-semibold">{g.name}</h1>
        <span className="text-muted">{ct('students', { n: g.students.length })}</span>
      </div>

      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-line bg-surface p-3">
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={ct('search')} aria-label={ct('search')} className={clsx(inputCls, 'w-48')} />
        <select className={inputCls} aria-label={ct('statusFilter')} value={status ? `${status.run}:${status.s}` : ''}
          onChange={(e) => { const [run, s] = e.target.value.split(':'); setStatus(e.target.value ? { run: run as RunId, s: s as CStatus } : null) }}>
          <option value="">{ct('anyStatus')}</option>
          {RUNS.map((r) => (
            <optgroup key={r} label={ct(`run.${r}`)}>
              {STATUSES.map((s) => <option key={s} value={`${r}:${s}`}>{ct(`run.${r}`)}: {ct(`s.${s}`)}</option>)}
            </optgroup>
          ))}
        </select>
        {(['', 'notStartedProject', 'stuck', 'issues'] as Quick[]).map((k) => (
          <button key={k || 'all'} aria-pressed={quick === k} onClick={() => setQuick(k)}
            className={clsx('h-8 rounded-full border px-3 text-[0.9em]', quick === k ? 'border-accent bg-accent-soft font-medium text-accent' : 'border-line text-muted hover:text-ink')}>
            {ct(k ? `qf.${k}` : 'qf.clear')}
          </button>
        ))}
        <button onClick={csv} className="ml-auto inline-flex h-8 items-center gap-1.5 rounded-lg border border-line bg-surface px-2.5 text-[0.9em] font-medium hover:bg-surface-2">
          <Download size={14} aria-hidden />{ct('csv')}
        </button>
      </div>

      <Card bodyClass="p-0 overflow-x-auto">
        <table className="w-full text-[0.95em]">
          <thead className="border-b border-line text-muted">
            <tr>
              {th('student', ct('col.student'))}
              {th('tutorial', ct('run.tutorial'))}
              {th('project', ct('run.project'))}
              {th('issues', ct('col.issues'))}
              <th scope="col" className="px-3 py-2 text-left font-medium">{ct('col.next')}</th>
              {th('last', ct('lastActivity'))}
              {th('attempts', ct('col.attempts'))}
            </tr>
          </thead>
          <tbody>
            {rows.map((s) => {
              const cur = ['in_progress', 'stuck'].includes(s.runs.project.status) ? s.runs.project : s.runs.tutorial
              const next = cur.next ? stepLabel(steps, cur.next) : (s.runs.project.next ? stepLabel(steps, s.runs.project.next) : '')
              const last = [s.runs.tutorial.last_activity, s.runs.project.last_activity].filter(Boolean).sort().at(-1)
              return (
                <tr key={s.student} className="border-b border-line last:border-0 hover:bg-surface-2/50">
                  <td className="px-3 py-2">
                    <Link to={`/course/student/${encodeURIComponent(s.student)}`} className="font-medium text-accent hover:underline">{s.student}</Link>
                    {s.label && <div className="text-[0.85em] text-muted">{s.label}</div>}
                    {s.on_roster === false && <div className="text-[0.8em] text-muted">{ct('notOnRoster')}</div>}
                  </td>
                  <td className="px-3 py-2">{runCell(s.runs.tutorial)}</td>
                  <td className="px-3 py-2">{runCell(s.runs.project)}</td>
                  <td className="px-3 py-2 tabular-nums">{(s.runs.tutorial.issues ?? 0) + (s.runs.project.issues ?? 0) || '–'}</td>
                  <td className="px-3 py-2">{next || '–'}</td>
                  <td className="px-3 py-2 whitespace-nowrap">{fmtTs(last, lang)}</td>
                  <td className="px-3 py-2 tabular-nums">{RUNS.map((r) => s.runs[r].attempts ?? 0).join(' / ')}</td>
                </tr>
              )
            })}
            {!rows.length && <tr><td colSpan={7} className="px-3 py-6 text-center text-muted">{ct('noRows')}</td></tr>}
          </tbody>
        </table>
      </Card>

      <Card
        title={ct('heatmap')}
        actions={
          <>
            <label className="flex items-center gap-1.5 text-[0.9em] text-muted"><input type="checkbox" checked={extra} onChange={(e) => setExtra(e.target.checked)} />{ct('p.heat')}</label>
            <div role="radiogroup" className="inline-flex rounded-lg border border-line p-0.5">
              {RUNS.map((r) => (
                <button key={r} role="radio" aria-checked={heatRun === r} onClick={() => setHeatRun(r)}
                  className={clsx('h-7 rounded-md px-3 text-[0.9em]', heatRun === r ? 'bg-accent-soft font-medium text-accent' : 'text-muted')}>
                  {ct(`run.${r}`)}
                </button>
              ))}
            </div>
          </>
        }
      >
        <p className="mb-3 text-[0.9em] text-muted">{ct('heatmapHint')}</p>
        {!g.runs[heatRun].confirmed ? <p className="text-muted">{ct('unconfirmed')}</p> : (
          <div className="overflow-x-auto">
            <table className="border-separate border-spacing-[2px] text-[0.85em]">
              <thead>
                <tr>
                  <th />
                  {steps.map((st) => (
                    <th key={st.id} scope="col" title={st.label[lang]} className="h-24 w-10 align-bottom font-normal text-muted">
                      <span className="inline-block w-6 origin-bottom-left translate-x-6 -rotate-50 whitespace-nowrap text-left">{st.short[lang]}</span>
                    </th>
                  ))}
                  {extra && PANELS.map((p) => <th key={p} scope="col" className="w-24 px-1 align-bottom font-normal text-muted">{ct(`p.heat.${p}`)}</th>)}
                </tr>
              </thead>
              <tbody>
                {rows.map((s) => {
                  const x = s.runs[heatRun]
                  return (
                    <tr key={s.student}>
                      <th scope="row" className="pr-2 text-left font-medium whitespace-nowrap">
                        <Link to={`/course/student/${encodeURIComponent(s.student)}?run=${heatRun}`} className="hover:text-accent">{s.student}</Link>
                      </th>
                      {x.cells ? x.cells.map((c, i) => (
                        <td key={i} title={`${s.student} · ${steps[i].label[lang]}: ${c}`} className={clsx('h-7 w-9 rounded text-center font-semibold', CELL[c].cls)}>{CELL[c].glyph}</td>
                      )) : (
                        <td colSpan={steps.length} className="px-2 text-muted"><StatusPill s={x.status} /></td>
                      )}
                      {extra && x.panels && PANELS.map((p) => {
                        const c = panelCell(x.panels![p]), [done, total] = x.panels![p]
                        return <td key={p} className={clsx('h-7 rounded text-center font-semibold tabular-nums', CELL[c].cls)}>{CELL[c].glyph} {total === null ? '' : `${done}/${total}`}</td>
                      })}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  )
}
