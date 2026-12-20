import { useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { AlertTriangle, ArrowLeft } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { OrderMap } from '../components/OrderMap'
import { Bom, RunPanels, type Selection } from '../components/RunPanels'
import { Card, EmptyState, ErrorBox, Loading, inputCls } from '../components/ui'
import { api } from '../lib/api'
import { CELL, RUNS, Progress, StatusPill, fmtTs, useCourseSource, useCt, useStepLabel, type RunId, type StudentDetail } from '../lib/course'
import { useI18n } from '../lib/i18n'

export function CourseStudentPage() {
  const { user = '' } = useParams()
  const [sp, setSp] = useSearchParams()
  const ct = useCt()
  const { lang } = useI18n()
  const stepLabel = useStepLabel()
  const cs = useCourseSource()
  const run = (sp.get('run') as RunId) || 'tutorial'
  const [attemptNo, setAttemptNo] = useState<number | null>(null)
  const [sel, setSel] = useState<Selection>(null)
  const [material, setMaterial] = useState<string | null>(null)
  const timeline = useRef<HTMLOListElement>(null)
  useEffect(() => { // bring the highlighted event into the timeline's own view, without moving the page
    const li = timeline.current?.querySelector<HTMLElement>('[aria-current]')
    if (li) timeline.current!.parentElement!.scrollTop = li.offsetTop - 80
  }, [sel])
  const q = useQuery({
    queryKey: ['course-student', cs.source, user],
    queryFn: () => api.get<StudentDetail>(`/api/course/student/${encodeURIComponent(user)}`, { source: cs.source }),
    enabled: !!cs.source,
  })
  if (q.isLoading || cs.sources.isLoading) return <Loading />
  if (q.error) return <ErrorBox error={q.error} />
  if (!q.data) return <EmptyState title={ct('noStudent')} />
  const d = q.data
  const r = d.runs[run]
  const att = r.attempts.find((a) => a.number === attemptNo) ?? r.attempts[0]
  const isHit = (e: { ref?: string; kind: string; document: string }) => !!sel?.event && (e.ref === sel.event || e.document === sel.event)
  const runName = ct(`run.${run}`)

  let empty: string | null = null
  if (r.summary.status === 'unconfirmed') empty = ct('emptyUnconfirmed', { run: runName })
  else if (!r.attempts.length) {
    const prefix = `${r.master.prefix ?? ''}*`
    empty = ct(r.master.materials.length ? 'emptyMaster' : 'emptyNotStarted', { run: runName, prefix, m: r.master.materials.length, b: r.master.boms })
  }

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <Link to={`/course/group/${d.group}`} className="inline-flex items-center gap-1 text-muted hover:text-ink"><ArrowLeft size={16} aria-hidden />{d.group.toUpperCase()}</Link>
        <h1 className="text-[1.4em] font-semibold">{d.student}</h1>
        {d.label && <span className="text-muted">{d.label}</span>}
      </div>
      <div role="tablist" className="flex gap-1 border-b border-line">
        {RUNS.map((x) => (
          <button key={x} role="tab" aria-selected={run === x} onClick={() => { setSp({ run: x }); setAttemptNo(null); setSel(null); setMaterial(null) }}
            className={clsx('-mb-px flex items-center gap-2 border-b-2 px-4 py-2', run === x ? 'border-accent font-medium text-accent' : 'border-transparent text-muted hover:text-ink')}>
            {ct(`run.${x}`)} <StatusPill s={d.runs[x].summary.status} />
          </button>
        ))}
      </div>

      {empty ? (
        <Card>
          <p>{empty}</p>
          {r.master.materials.length > 0 && <MasterList materials={r.master.materials} />}
        </Card>
      ) : att && (
        <>
          <div className="flex flex-wrap items-center gap-3 rounded-xl border border-line bg-surface p-3">
            <StatusPill s={att.status} />
            <Progress done={att.done} total={att.total} />
            <span className="text-muted">{ct('stepsOf', { done: att.done, total: att.total })}</span>
            {att.next && <span>· {ct('col.next')}: <strong>{stepLabel(d.steps, att.next)}</strong></span>}
            <label className="ml-auto flex items-center gap-2">
              <span className="sr-only">{ct('col.attempts')}</span>
              <select className={inputCls} value={att.number} onChange={(e) => { setAttemptNo(Number(e.target.value)); setSel(null); setMaterial(null) }}>
                {r.attempts.map((a) => (
                  <option key={a.number} value={a.number}>{ct('attempt', { n: a.number, so: a.sales_order })}{a.current ? ` (${ct('current')})` : ''}</option>
                ))}
              </select>
            </label>
          </div>

          {att.issues.length > 0 && (
            <Card title={ct('issues')}>
              <ul className="grid gap-2 md:grid-cols-2">
                {att.issues.map((i, k) => (
                  <li key={k} className="flex gap-2 rounded-lg border border-warn/40 bg-warn-soft p-3">
                    <AlertTriangle size={18} className="mt-0.5 shrink-0 text-warn" aria-hidden />
                    <div>
                      <div className="font-medium">{ct(`i.${i.kind}`)} · {stepLabel(d.steps, i.step)}</div>
                      <div className="text-[0.92em]">{ct(`it.${i.kind}`, { step: stepLabel(d.steps, i.step), before: stepLabel(d.steps, i.before), n: i.n ?? '', material: i.material ?? '', msid: i.msid ?? '', user: i.user ?? '' })}</div>
                      <div className="mt-1 text-[0.9em] text-muted">{ct('fixWith')} <code className="rounded bg-surface px-1">{i.tcode}</code> · <Link to="/selfcheck" className="text-accent hover:underline">KB</Link></div>
                    </div>
                  </li>
                ))}
              </ul>
            </Card>
          )}

          <div className="grid items-start gap-4 lg:grid-cols-[3fr_2fr]">
            <div className="min-w-0"><OrderMap key={`${run}:${att.number}`} att={att} steps={d.steps} dataset={d.dataset} missing={d.missing_tables} material={material} sel={sel} onSelect={setSel} /></div>
            <div className="min-w-0"><Bom att={att} material={material} setMaterial={setMaterial} sel={sel} /></div>
          </div>

          <div className="grid gap-4 lg:grid-cols-[3fr_2fr]">
            <div className="flex min-w-0 flex-col gap-4">
              <Card title={ct('checklist')} bodyClass="p-0">
                <ol>
                  {att.steps.map((s) => {
                    const st = d.steps.find((x) => x.id === s.id)!
                    return (
                      <li key={s.id} aria-current={sel?.step === s.id || undefined} className={clsx('flex items-start gap-3 border-b border-line px-4 py-2 last:border-0', sel?.step === s.id && 'bg-accent-soft')}>
                        <span className={clsx('mt-0.5 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded font-semibold', CELL[s.state].cls)} aria-label={s.state}>{CELL[s.state].glyph}</span>
                        <div className="min-w-0 flex-1">
                          <div className="font-medium">{st.label[lang]} <span className="font-normal text-muted">· {st.tcode}</span></div>
                          {s.docs.length > 0 && <div className="truncate text-[0.85em] text-muted" title={s.docs.join(', ')}>{ct('docs')}: {s.docs.join(', ')}</div>}
                        </div>
                        <span className="shrink-0 text-[0.85em] text-muted">{fmtTs(s.first, lang)}</span>
                      </li>
                    )
                  })}
                </ol>
              </Card>
              <Card title={ct('timeline')} bodyClass="max-h-96 overflow-auto p-0">
                <ol ref={timeline} className="relative text-[0.88em]">
                  {att.timeline.map((e, k) => (
                    <li key={k} aria-current={isHit(e) || undefined} className={clsx('flex gap-3 border-b border-line px-4 py-1.5 last:border-0', isHit(e) && 'bg-accent-soft')}>
                      <span className="w-28 shrink-0 text-muted">{fmtTs(e.ts, lang)}</span>
                      <span className="min-w-0 flex-1 truncate"><span className="font-medium">{e.kind}</span> {e.document}{e.material ? ` · ${e.material}` : ''}</span>
                    </li>
                  ))}
                </ol>
              </Card>
            </div>
            <div className="flex min-w-0 flex-col gap-4">
              <RunPanels key={`${run}:${att.number}`} att={att} missing={d.missing_tables} sel={sel} onSelect={setSel} material={material} setMaterial={setMaterial} />
            </div>
          </div>
        </>
      )}
    </div>
  )
}

function MasterList({ materials }: { materials: StudentDetail['runs']['tutorial']['master']['materials'] }) {
  return (
    <ul className="mt-3 text-[0.92em]">
      {materials.map((m) => (
        <li key={m.material} className="py-0.5">
          <span className="font-mono">{m.material}</span>
          <span className="text-muted">{m.text ? ` · ${m.text}` : ''}{m.beskz ? ` · ${m.beskz === 'E' ? 'E' : 'F'}` : ''}{m.components.length ? ` → ${m.components.join(', ')}` : ''}</span>
        </li>
      ))}
    </ul>
  )
}
