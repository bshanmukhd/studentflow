import { keepPreviousData, useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { ArrowDown, ArrowUp, Clock, FileText, Search, Users } from 'lucide-react'
import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Card, EmptyState, ErrorBox, Loading, inputCls } from '../components/ui'
import { api, fParam, type Cohort, type CohortStudent, type StudentStatus } from '../lib/api'
import { fmtDate, fmtDuration, fmtPct } from '../lib/format'
import { useI18n } from '../lib/i18n'
import { SEVERITIES, SEV_META, STATES, STATE_META, STATUSES, STATUS_META, StateIcon, toneCell } from '../lib/students'
import { useApp } from '../lib/state'
import { StatusLight, useStudentLink } from './StudentsPage'

type SortKey = 'student' | 'status' | 'pct' | 'issues' | 'throughput' | 'last'
const STATUS_RANK: Record<StudentStatus, number> = { incomplete: 0, complete_issues: 1, not_started: 2, complete: 3 }
const collator = new Intl.Collator(undefined, { numeric: true })
const issueScore = (s: CohortStudent) => s.issues.high * 10000 + s.issues.medium * 100 + s.issues.low

function cmp(a: CohortStudent, b: CohortStudent, k: SortKey): number {
  switch (k) {
    case 'student': return collator.compare(a.student, b.student)
    case 'status': return STATUS_RANK[a.status] - STATUS_RANK[b.status]
    case 'pct': return (a.pct_done ?? -1) - (b.pct_done ?? -1)
    case 'issues': return issueScore(a) - issueScore(b)
    case 'throughput': return (a.throughput_s ?? Infinity) - (b.throughput_s ?? Infinity)
    case 'last': return (a.last_activity ?? '').localeCompare(b.last_activity ?? '')
  }
}

export function CohortPage() {
  const { t, lang } = useI18n()
  const { dataset, filters } = useApp()
  const navigate = useNavigate()
  const link = useStudentLink()
  const [q, setQ] = useState('')
  const [status, setStatus] = useState<StudentStatus | null>(null)
  const [stuckOnly, setStuckOnly] = useState(false)
  const [sort, setSort] = useState<{ k: SortKey; desc: boolean }>({ k: 'status', desc: false })

  const cq = useQuery({
    queryKey: ['cohort', dataset?.id, filters],
    queryFn: () => api.get<Cohort>(`/api/datasets/${dataset!.id}/cohort`, { f: fParam(filters) }),
    enabled: !!dataset,
    placeholderData: keepPreviousData,
  })
  const c = cq.data

  const rows = useMemo(() => {
    if (!c) return []
    const ql = q.trim().toLowerCase()
    const r = c.students.filter((s) => (!status || s.status === status) && (!stuckOnly || s.stuck) && (!ql || s.student.toLowerCase().includes(ql)))
    return r.sort((a, b) => {
      const v = cmp(a, b, sort.k) || issueScore(b) - issueScore(a) || collator.compare(a.student, b.student)
      return sort.desc ? -v : v
    })
  }, [c, q, status, stuckOnly, sort])

  if (cq.isLoading) return <Loading />
  if (cq.error) return <ErrorBox error={cq.error} onRetry={() => cq.refetch()} />
  if (!c) return null
  const active = c.students.filter((s) => s.status !== 'not_started').length

  const Th = ({ k, children, className }: { k: SortKey; children: string; className?: string }) => (
    <th aria-sort={sort.k === k ? (sort.desc ? 'descending' : 'ascending') : 'none'} className={clsx('sticky top-0 z-20 whitespace-nowrap border-b border-line bg-surface px-3 py-2 text-left align-bottom font-medium', className)}>
      <button onClick={() => setSort((s) => ({ k, desc: s.k === k ? !s.desc : k === 'issues' || k === 'last' || k === 'throughput' }))} className="inline-flex items-center gap-1 hover:text-ink" aria-label={t('co.sortBy', { c: children })}>
        {children}
        {sort.k === k && (sort.desc ? <ArrowDown size={13} aria-hidden /> : <ArrowUp size={13} aria-hidden />)}
      </button>
    </th>
  )

  return (
    <div className="mx-auto flex max-w-[1600px] flex-col gap-4">
      <div className="flex flex-wrap items-baseline gap-3">
        <h1 className="text-xl font-semibold">{t('co.title')}</h1>
        <span className="text-muted">{t('co.students', { n: c.students.length })} · {c.source === 'model' ? t('st.fromModel') : t('st.fromHappy')}</span>
        <a
          href={`/api/datasets/${dataset!.id}/cohort.pdf?lang=${lang}${fParam(filters) ? `&f=${encodeURIComponent(fParam(filters)!)}` : ''}`}
          download
          title={t('co.pdfTitle')}
          data-testid="cohort-pdf"
          className="no-print ml-auto inline-flex h-8 items-center gap-1.5 self-center rounded-lg border border-line bg-surface px-2.5 text-[0.9em] font-medium hover:bg-surface-2"
        >
          <FileText size={15} aria-hidden />
          {t('st.pdfFile')}
        </a>
      </div>

      {/* traffic-light counts double as status filter */}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4" role="group" aria-label={t('co.status')}>
        {STATUSES.map((s) => {
          const n = c.status_counts[s] ?? 0
          const { tone, icon: Icon } = STATUS_META[s]
          const on = status === s
          return (
            <button key={s} aria-pressed={on} onClick={() => setStatus(on ? null : s)} data-testid={`count-${s}`}
              className={clsx('rounded-xl border bg-surface px-4 py-3 text-left hover:bg-surface-2', on ? 'border-accent ring-2 ring-accent/30' : 'border-line')}>
              <div className={clsx('flex items-center gap-1.5 text-[0.85em]', toneCell(tone).split(' ')[1])}><Icon size={15} aria-hidden />{t(`status.s.${s}`)}</div>
              <div className="tabular mt-0.5 text-2xl font-semibold">{n}</div>
              <div className="text-[0.85em] text-muted">{c.students.length ? fmtPct(n / c.students.length, lang) : '–'}</div>
            </button>
          )
        })}
      </div>

      <Card bodyClass="p-0">
        <div className="flex flex-wrap items-center gap-3 border-b border-line px-4 py-3">
          <div className="relative">
            <Search size={15} aria-hidden className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('co.filter')} aria-label={t('co.filter')} className={clsx(inputCls, 'w-56 pl-8')} />
          </div>
          {c.stuck > 0 && (
            <label className="inline-flex items-center gap-1.5 text-warn" data-testid="stuck-toggle">
              <input type="checkbox" checked={stuckOnly} onChange={(e) => setStuckOnly(e.target.checked)} />
              <Clock size={15} aria-hidden />{t('co.stuck', { n: c.stuck, d: c.stuck_days })}
            </label>
          )}
          <ul className="ml-auto flex flex-wrap gap-x-3 gap-y-1 text-[0.85em]" aria-label={t('co.legend')}>
            {STATES.map((s) => (
              <li key={s} className="inline-flex items-center gap-1"><span className={clsx('inline-flex h-5 w-5 items-center justify-center rounded', toneCell(STATE_META[s].tone))}><StateIcon s={s} size={13} /></span>{t(`state.${s}`)}</li>
            ))}
          </ul>
        </div>
        {!c.students.some((s) => s.status === 'not_started') && <p className="border-b border-line px-4 py-2 text-[0.85em] text-muted">{t('co.rosterHint')}</p>}
        <div className="max-h-[calc(100vh-17rem)] overflow-auto">
          <table className="w-max min-w-full border-separate border-spacing-0 text-[0.95em]" data-testid="cohort-table">
            <thead className="text-[0.85em] text-muted">
              <tr>
                <Th k="student" className="left-0 z-30 pl-4">{t('co.student')}</Th>
                <Th k="status">{t('co.status')}</Th>
                <Th k="pct">{t('co.pct')}</Th>
                <Th k="issues">{t('co.issues')}</Th>
                <Th k="throughput">{t('co.throughput')}</Th>
                <Th k="last">{t('co.last')}</Th>
                {c.steps.map((s, i) => {
                  const sm = c.step_summary[i]
                  const done = active ? sm.done / active : 0
                  return (
                    <th key={s.label} scope="col" title={s.label} className="sticky top-0 z-20 w-10 border-b border-line bg-surface px-0.5 pb-2 pt-2 align-bottom font-medium">
                      <div className="mx-auto flex h-36 w-8 items-end justify-center">
                        <span className="line-clamp-2 max-h-36 rotate-180 text-left leading-tight [writing-mode:vertical-rl]">{s.label}</span>
                      </div>
                      <div className="tabular mt-1 text-center text-[0.8em]" title={`${t('co.stepDone')}: ${fmtPct(done, lang)}`}>{fmtPct(done, lang)}</div>
                    </th>
                  )
                })}
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr><td colSpan={6 + c.steps.length}><EmptyState icon={<Users size={32} />} title={t('co.empty')} /></td></tr>
              )}
              {rows.map((s) => (
                <tr key={s.student} data-student={s.student} onClick={() => navigate(link(s.student))} className="group cursor-pointer">
                  <th scope="row" className="sticky left-0 z-10 whitespace-nowrap border-b border-line bg-surface py-1.5 pl-4 pr-3 text-left font-medium group-hover:bg-surface-2">
                    <a href={link(s.student)} onClick={(e) => { e.preventDefault(); e.stopPropagation(); navigate(link(s.student)) }} className="text-accent hover:underline" aria-label={t('co.open', { s: s.student })}>
                      {s.student}
                    </a>
                    {s.cases > 1 && <span className="ml-1.5 text-[0.8em] font-normal text-muted" title={t('co.cases')}>×{s.cases}</span>}
                  </th>
                  <td className="border-b border-line px-3 py-1.5 group-hover:bg-surface-2"><StatusLight status={s.status} /></td>
                  <td className="tabular border-b border-line px-3 py-1.5 group-hover:bg-surface-2">
                    <div className="flex items-center gap-2">
                      <div className="h-1.5 w-16 overflow-hidden rounded-full bg-surface-2 ring-1 ring-line" aria-hidden><div className="h-full rounded-full bg-accent" style={{ width: `${(s.pct_done ?? 0) * 100}%` }} /></div>
                      {fmtPct(s.pct_done, lang)}
                    </div>
                  </td>
                  <td className="border-b border-line px-3 py-1.5 group-hover:bg-surface-2" title={s.top_issue ? `${t('co.topIssue')}: ${s.top_issue[lang]}` : undefined}>
                    <span className="sr-only">{t('co.issuesSr', { h: s.issues.high, m: s.issues.medium, l: s.issues.low })}</span>
                    <span className="inline-flex gap-1" aria-hidden>
                      {SEVERITIES.map((sv) => {
                        const n = s.issues[sv]
                        const { tone, icon: Icon } = SEV_META[sv]
                        return n ? <span key={sv} className={clsx('tabular inline-flex items-center gap-0.5 rounded px-1 text-[0.85em] font-medium', toneCell(tone))}><Icon size={11} />{n}</span> : null
                      })}
                      {!issueScore(s) && <span className="text-muted">–</span>}
                    </span>
                  </td>
                  <td className="tabular whitespace-nowrap border-b border-line px-3 py-1.5 group-hover:bg-surface-2">{fmtDuration(s.throughput_s, lang)}</td>
                  <td className="tabular whitespace-nowrap border-b border-line px-3 py-1.5 group-hover:bg-surface-2">{fmtDate(s.last_activity, lang)}{s.stuck && <span className="ml-1.5 inline-flex items-center gap-0.5 text-warn" title={t('co.stuckTitle', { d: c.stuck_days })}><Clock size={13} aria-hidden />{t('co.idle', { n: Math.round(s.idle_days ?? 0) })}</span>}</td>
                  {s.cells.map((st, i) => {
                    const label = t('co.cell', { student: s.student, step: c.steps[i].label, state: t(`state.${st}`) })
                    return (
                      <td key={i} className="border-b border-line px-0.5 py-1 text-center group-hover:bg-surface-2" title={label} data-state={st}>
                        <span className={clsx('mx-auto inline-flex h-6 w-8 items-center justify-center rounded', st === 'done' ? 'bg-ok-soft' : toneCell(STATE_META[st].tone))}>
                          <StateIcon s={st} size={13} />
                          <span className="sr-only">{label}</span>
                        </span>
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  )
}
