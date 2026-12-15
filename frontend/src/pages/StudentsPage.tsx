import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { ArrowLeft, Download, FileSearch, FileText, GraduationCap, Printer, Repeat, Search, ThumbsDown, Undo2, Wrench } from 'lucide-react'
import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Badge, Button, Card, EmptyState, ErrorBox, Loading, inputCls } from '../components/ui'
import { ApiError, api, fParam, type ChecklistItem, type Cohort, type Issue, type Lane, type LaneMark, type SearchHit, type Spread, type StudentEvent, type StudentReport, type StudentStatus } from '../lib/api'
import { DEV_META, DevIcon } from '../lib/deviations'
import { fmtDateTime, fmtDuration, fmtNumber, fmtPct } from '../lib/format'
import { useI18n } from '../lib/i18n'
import { SEV_META, STATE_META, STATUS_META, StateIcon, toneCell } from '../lib/students'
import { useApp } from '../lib/state'

/** Use the student page from anywhere: keeps ds + filters, sets ?student=. */
export function useStudentLink() {
  const [params] = useSearchParams()
  return (student: string) => {
    const p = new URLSearchParams(params)
    p.set('student', student)
    p.delete('attempt')
    p.delete('case')
    return `/students?${p.toString()}`
  }
}

export function StatusLight({ status, large }: { status: StudentStatus; large?: boolean }) {
  const { t } = useI18n()
  const { tone, icon: Icon } = STATUS_META[status]
  return (
    <span data-testid="status" data-status={status} className={clsx('inline-flex items-center gap-1.5 whitespace-nowrap rounded-full font-medium', toneCell(tone), large ? 'px-3 py-1 text-[1em]' : 'px-2 py-0.5 text-[0.85em]')}>
      <Icon size={large ? 16 : 14} aria-hidden />
      {t(`status.s.${status}`)}
    </span>
  )
}

export function TcodeChip({ code }: { code: string }) {
  const { t } = useI18n()
  return (
    <span title={t('st.tcode', { t: code })} className="inline-flex items-center rounded-md border border-line bg-surface-2 px-1.5 py-0.5 font-mono text-[0.85em] font-semibold" data-testid="tcode">
      <span className="sr-only">{t('st.tcode', { t: '' })}</span>
      {code}
    </span>
  )
}

// --------------------------------------------------------------------------- search

function StudentSearch({ onPick, initial }: { onPick: (s: string) => void; initial?: string }) {
  const { t } = useI18n()
  const { dataset } = useApp()
  const [q, setQ] = useState(initial ?? '')
  const [dq, setDq] = useState(q)
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const listId = useId()
  const box = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const h = setTimeout(() => setDq(q.trim()), 150)
    return () => clearTimeout(h)
  }, [q])
  useEffect(() => {
    const onDoc = (e: MouseEvent) => box.current && !box.current.contains(e.target as Node) && setOpen(false)
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [])

  const sq = useQuery({
    queryKey: ['student-search', dataset?.id, dq],
    queryFn: () => api.get<SearchHit[]>(`/api/datasets/${dataset!.id}/students/search`, { q: dq }),
    enabled: !!dataset && dq.length > 0,
    placeholderData: keepPreviousData,
  })
  const hits = dq ? (sq.data ?? []) : []
  useEffect(() => setActive(0), [dq])

  const pick = (s: string) => {
    setQ(s)
    setOpen(false)
    onPick(s)
  }
  const sub = (h: SearchHit) =>
    h.match === 'document' ? t('st.hit.document', { doc: h.document ?? '', act: h.activity ?? '' }) : h.match === 'roster' ? t('st.hit.roster') : h.cases === 1 ? t('st.hit.case1') : t('st.hit.cases', { n: h.cases })

  return (
    <div ref={box} className="relative w-full max-w-xl">
      <Search size={16} aria-hidden className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
      <input
        role="combobox"
        aria-expanded={open && !!dq}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={open && hits[active] ? `${listId}-${active}` : undefined}
        aria-label={t('st.search')}
        placeholder={t('st.search')}
        value={q}
        onChange={(e) => {
          setQ(e.target.value)
          setOpen(true)
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') {
            e.preventDefault()
            setOpen(true)
            setActive((a) => Math.min(a + 1, hits.length - 1))
          } else if (e.key === 'ArrowUp') {
            e.preventDefault()
            setActive((a) => Math.max(a - 1, 0))
          } else if (e.key === 'Enter') {
            e.preventDefault()
            if (hits[active]) pick(hits[active].student)
            else if (q.trim()) pick(q.trim())
          } else if (e.key === 'Escape') setOpen(false)
        }}
        className={clsx(inputCls, 'h-10 w-full pl-9')}
      />
      {open && dq && (
        <ul id={listId} role="listbox" className="absolute z-30 mt-1 max-h-80 w-full overflow-auto rounded-lg border border-line bg-surface p-1 shadow-lg">
          {hits.length === 0 && !sq.isFetching && <li className="px-3 py-2 text-muted">{t('st.noHits', { q: dq })}</li>}
          {hits.map((h, i) => (
            <li
              key={h.student + i}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              onMouseDown={(e) => {
                e.preventDefault()
                pick(h.student)
              }}
              onMouseEnter={() => setActive(i)}
              className={clsx('flex cursor-pointer items-baseline justify-between gap-3 rounded-md px-3 py-1.5', i === active && 'bg-accent-soft')}
            >
              <span className="font-medium">{h.student}</span>
              <span className="truncate text-[0.85em] text-muted">{sub(h)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

// --------------------------------------------------------------------------- page

export function StudentsPage() {
  const { t, lang } = useI18n()
  const { dataset, filters, openCase } = useApp()
  const [params, setParams] = useSearchParams()
  const student = params.get('student')
  const attempt = params.get('attempt')
  const setStudent = (s: string | null, a?: string | null) =>
    setParams((prev) => {
      const p = new URLSearchParams(prev)
      if (s) p.set('student', s)
      else p.delete('student')
      if (a) p.set('attempt', a)
      else p.delete('attempt')
      return p
    })

  const rq = useQuery({
    queryKey: ['student', dataset?.id, student, attempt, filters],
    queryFn: () => api.get<StudentReport>(`/api/datasets/${dataset!.id}/students/${encodeURIComponent(student!)}`, { case: attempt, f: fParam(filters) }),
    enabled: !!dataset && !!student,
    retry: (n, e) => !(e instanceof ApiError && e.status === 404) && n < 2,
  })
  // canonicalise "703" -> "LEARN-703" in the URL
  useEffect(() => {
    if (rq.data && student && rq.data.student !== student) setStudent(rq.data.student, attempt)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rq.data])

  return (
    <div className="mx-auto flex max-w-[1400px] flex-col gap-4">
      <div className="no-print flex flex-wrap items-center gap-3">
        <h1 className="mr-2 text-xl font-semibold">{t('st.title')}</h1>
        <StudentSearch key={student ?? ''} initial={student ?? ''} onPick={(s) => setStudent(s)} />
        <Link to={`/cohort?${(() => { const p = new URLSearchParams(params); p.delete('student'); p.delete('attempt'); return p.toString() })()}`} className="ml-auto inline-flex items-center gap-1.5 text-accent hover:underline">
          <ArrowLeft size={16} aria-hidden />
          {t('st.cohort')}
        </Link>
      </div>
      {!student && <Pick onPick={(s) => setStudent(s)} />}
      {student && rq.isLoading && <Loading />}
      {student && rq.error && (rq.error instanceof ApiError && rq.error.status === 404 ? (
        <Card><EmptyState icon={<FileSearch size={36} />} title={t('st.notFound', { s: student })} body={t('st.searchHint')} /></Card>
      ) : <ErrorBox error={rq.error} onRetry={() => rq.refetch()} />)}
      {rq.data && rq.data.status === 'not_started' && (
        <Card>
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="text-2xl font-semibold">{rq.data.student}</h2>
            <StatusLight status="not_started" large />
          </div>
          <p className="mt-3 text-muted">{t('st.notStarted', { s: rq.data.student })}</p>
        </Card>
      )}
      {rq.data && rq.data.status !== 'not_started' && <Report r={rq.data} lang={lang} onAttempt={(a) => setStudent(rq.data!.student, a)} openCase={openCase} />}
    </div>
  )
}

function Pick({ onPick }: { onPick: (s: string) => void }) {
  const { t } = useI18n()
  const { dataset, filters } = useApp()
  const cq = useQuery({
    queryKey: ['cohort', dataset?.id, filters],
    queryFn: () => api.get<Cohort>(`/api/datasets/${dataset!.id}/cohort`, { f: fParam(filters) }),
    enabled: !!dataset,
  })
  const need = (cq.data?.students ?? [])
    .filter((s) => s.status === 'incomplete' || s.status === 'complete_issues')
    .sort((a, b) => b.issues.high - a.issues.high || b.issues.medium - a.issues.medium || a.student.localeCompare(b.student))
  return (
    <Card>
      <EmptyState icon={<GraduationCap size={36} />} title={t('st.pick')} body={t('st.searchHint')} />
      <div className="mx-auto max-w-3xl pb-4">
        <p className="mb-2 text-center text-muted">{cq.data && (need.length ? t('st.pickBody') : t('st.allFine'))}</p>
        <div className="flex flex-wrap justify-center gap-2">
          {need.slice(0, 24).map((s) => (
            <button key={s.student} onClick={() => onPick(s.student)} className="inline-flex items-center gap-2 rounded-lg border border-line bg-surface px-2.5 py-1.5 hover:border-accent/60 hover:bg-surface-2">
              <span className="font-medium">{s.student}</span>
              <StatusLight status={s.status} />
            </button>
          ))}
        </div>
      </div>
    </Card>
  )
}

// --------------------------------------------------------------------------- report

type Full = Exclude<StudentReport, { status: 'not_started' }>

function Report({ r, lang, onAttempt, openCase }: { r: Full; lang: 'en' | 'de'; onAttempt: (a: string) => void; openCase: (id: string) => void }) {
  const { t } = useI18n()
  const { dataset } = useApp()
  const base = `/api/datasets/${dataset!.id}/students/${encodeURIComponent(r.student)}`
  const qs = `?lang=${lang}&case=${encodeURIComponent(r.main_case)}`
  const csvHref = `${base}/report.csv${qs}`
  const pdfHref = `${base}/report.pdf${qs}`
  return (
    <>
      <div className="print-only text-[0.85em] text-muted">{t('st.printed', { date: fmtDateTime(new Date().toISOString(), lang) })} · {dataset?.name}</div>
      <Card bodyClass="flex flex-wrap items-center gap-x-4 gap-y-3">
        <h2 className="text-2xl font-semibold" data-testid="student-id">{r.student}</h2>
        <StatusLight status={r.status} large />
        <span className="text-muted">
          {t('st.events', { n: r.n_events })} · {t('st.took', { d: fmtDuration(r.throughput_s, lang) })}
        </span>
        {r.cases.length > 1 && (
          <label className="flex items-center gap-2">
            <span className="text-muted">{t('st.case')}</span>
            <select value={r.main_case} onChange={(e) => onAttempt(e.target.value)} className={inputCls}>
              {r.cases.map((c) => (
                <option key={c.case_id} value={c.case_id}>
                  {t('st.caseOpt', { date: fmtDateTime(c.start_ts, lang), case: c.case_id })} · {t(`status.s.${c.status}`)}
                </option>
              ))}
            </select>
          </label>
        )}
        <div className="no-print ml-auto flex flex-wrap gap-2">
          <Button size="sm" onClick={() => openCase(r.main_case)} icon={<FileSearch size={15} aria-hidden />}>{t('st.openCase')}</Button>
          <a href={csvHref} download title={t('st.csvTitle')} className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-line bg-surface px-2.5 text-[0.9em] font-medium hover:bg-surface-2">
            <Download size={15} aria-hidden />
            {t('st.csv')}
          </a>
          <a href={pdfHref} download title={t('st.pdfFileTitle')} data-testid="student-pdf" className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-line bg-surface px-2.5 text-[0.9em] font-medium hover:bg-surface-2">
            <FileText size={15} aria-hidden />
            {t('st.pdfFile')}
          </a>
          <Button size="sm" onClick={() => window.print()} title={t('st.pdfTitle')} icon={<Printer size={15} aria-hidden />}>{t('st.print')}</Button>
        </div>
      </Card>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Diagnosis issues={r.issues} dismissed={r.dismissed ?? []} caseId={r.main_case} student={r.student} lang={lang} />
        <Compare r={r} lang={lang} />
      </div>
      <Checklist items={r.checklist} source={r.source} product={r.product} lang={lang} />
      <Timeline lanes={r.lanes} events={r.events} lang={lang} />
      <Events events={r.events} lang={lang} />
    </>
  )
}

function Diagnosis({ issues, dismissed, caseId, student, lang }: { issues: Issue[]; dismissed: Issue[]; caseId: string; student: string; lang: 'en' | 'de' }) {
  const { t } = useI18n()
  const { dataset } = useApp()
  const qc = useQueryClient()
  const refresh = () => Promise.all(['student', 'cohort', 'diag-rules', 'feedback'].map((k) => qc.invalidateQueries({ queryKey: [k] })))
  const undo = useMutation({ mutationFn: (id: string) => api.del(`/api/datasets/${dataset!.id}/feedback/${id}`), onSuccess: refresh })
  return (
    <Card title={t('st.diag')} className="print-avoid">
      {issues.length === 0 ? (
        <p className="flex items-center gap-2 text-ok"><StateIcon s="done" />{t('st.noIssues')}</p>
      ) : (
        <ol className="flex flex-col gap-3" data-testid="issues">
          {issues.map((i, k) => <IssueCard key={`${i.rule}-${i.step}-${i.document_number}-${k}`} i={i} caseId={caseId} student={student} lang={lang} onDone={refresh} />)}
        </ol>
      )}
      {dismissed.length > 0 && (
        <details className="no-print mt-4" data-testid="dismissed">
          <summary className="cursor-pointer text-[0.9em] text-muted">{t('fb.dismissedN', { n: dismissed.length })}</summary>
          <ul className="mt-2 flex flex-col gap-2">
            {dismissed.map((i) => (
              <li key={i.feedback!.id} className="flex items-start gap-2 rounded-lg border border-dashed border-line p-2.5 text-muted">
                <ThumbsDown size={15} aria-hidden className="mt-0.5 shrink-0" />
                <div className="min-w-0 flex-1">
                  <p className="line-through decoration-1">{i.message[lang]}</p>
                  <p className="text-[0.85em]">
                    {t('fb.markedWrong')}{i.feedback!.created_at && ` · ${fmtDateTime(i.feedback!.created_at, lang)}`}
                    {i.feedback!.comment && <> · „{i.feedback!.comment}“</>}
                  </p>
                </div>
                <Button size="sm" variant="ghost" icon={<Undo2 size={15} aria-hidden />} disabled={undo.isPending} onClick={() => undo.mutate(i.feedback!.id)}>{t('fb.undo')}</Button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </Card>
  )
}

function IssueCard({ i, caseId, student, lang, onDone }: { i: Issue; caseId: string; student: string; lang: 'en' | 'de'; onDone: () => unknown }) {
  const { t } = useI18n()
  const { dataset } = useApp()
  const [open, setOpen] = useState(false)
  const [comment, setComment] = useState('')
  const cid = useId()
  const mark = useMutation({
    mutationFn: () => api.post(`/api/datasets/${dataset!.id}/feedback`, {
      case_id: caseId, rule: i.rule, step: i.step, document_number: i.document_number, message: i.message.en, student, comment,
    }),
    onSuccess: async () => { setOpen(false); setComment(''); await onDone() },
  })
  const { tone, icon: Icon } = SEV_META[i.severity]
  return (
    <li data-rule={i.rule} className="rounded-lg border border-line p-3">
      <div className="flex items-start gap-2.5">
        <Badge tone={tone} icon={false} className="mt-0.5"><Icon size={13} aria-hidden />{t(`sev.${i.severity}`)}</Badge>
        <div className="min-w-0 flex-1">
          <p className="font-medium" data-testid="issue-message">{i.message[lang]}</p>
          {(i.document_number || i.ts) && (
            <p className="mt-0.5 text-[0.85em] text-muted">
              {i.document_number && <>{t('st.doc')} <span className="tabular font-mono">{i.document_number}</span></>}
              {i.document_number && i.ts && ' · '}
              {i.ts && fmtDateTime(i.ts, lang)}
              {i.resource && ` · ${i.resource}`}
            </p>
          )}
          {(i.fix || i.tcode) && (
            <p className="mt-2 flex flex-wrap items-center gap-2">
              <Wrench size={14} aria-hidden className="text-muted" />
              <span className="text-muted">{t('st.fix')}:</span>
              {i.fix && <span>{i.fix[lang]}</span>}
              {i.tcode && <TcodeChip code={i.tcode} />}
            </p>
          )}
          {open && (
            <div className="no-print mt-3 flex flex-col gap-2 rounded-md bg-surface-2 p-2.5">
              <label htmlFor={cid} className="text-[0.9em]">{t('fb.why')}</label>
              <textarea id={cid} rows={2} className={clsx(inputCls, 'h-auto py-1.5')} value={comment} onChange={(e) => setComment(e.target.value)} placeholder={t('fb.whyPh')} />
              <div className="flex gap-2">
                <Button size="sm" variant="primary" icon={<ThumbsDown size={15} aria-hidden />} disabled={mark.isPending} onClick={() => mark.mutate()}>{t('fb.confirm')}</Button>
                <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>{t('g.cancel')}</Button>
              </div>
              {mark.error && <ErrorBox error={mark.error} />}
            </div>
          )}
        </div>
        {!open && (
          <Button size="sm" variant="ghost" className="no-print shrink-0" icon={<ThumbsDown size={15} aria-hidden />} title={t('fb.wrongTitle')} onClick={() => setOpen(true)}>
            {t('fb.wrong')}
          </Button>
        )}
      </div>
    </li>
  )
}

function Checklist({ items, source, product, lang }: { items: ChecklistItem[]; source: string; product: string | null; lang: 'en' | 'de' }) {
  const { t } = useI18n()
  return (
    <Card title={<>{t('st.checklist')} <span className="font-normal text-muted">· {product ? t('st.fromOwn', { p: product }) : source === 'model' ? t('st.fromModel') : t('st.fromHappy')}</span></>} bodyClass="p-0" className="print-avoid">
      <div className="overflow-x-auto">
        <table className="w-full" data-testid="checklist">
          <thead className="text-left text-[0.85em] text-muted">
            <tr className="border-b border-line">
              <th className="w-44 px-4 py-2 font-medium">{t('f.status')}</th>
              <th className="px-3 py-2 font-medium">{t('st.step')}</th>
              <th className="px-3 py-2 font-medium">{t('st.count')}</th>
              <th className="px-3 py-2 font-medium">{t('st.when')}</th>
              <th className="px-3 py-2 font-medium">{t('st.user')}</th>
              <th className="px-3 py-2 font-medium">{t('st.doc')}</th>
            </tr>
          </thead>
          <tbody>
            {items.map((c) => {
              const first = c.events[0]
              const docs = [...new Set(c.events.map((e) => e.document_number).filter(Boolean))] as string[]
              const users = [...new Set(c.events.map((e) => e.resource).filter(Boolean))] as string[]
              return (
                <tr key={c.label} data-step={c.label} data-state={c.state} className={clsx('border-b border-line last:border-0', c.state !== 'done' && toneCell(STATE_META[c.state].tone).split(' ')[0])}>
                  <td className="px-4 py-2">
                    <span className="inline-flex items-center gap-1.5 font-medium">
                      <StateIcon s={c.state} />
                      <span className={toneCell(STATE_META[c.state].tone).split(' ')[1]}>{t(`state.${c.state}`)}</span>
                    </span>
                  </td>
                  <td className="px-3 py-2">
                    {c.label}
                    {c.optional && <span className="ml-1.5 text-[0.85em] text-muted">({t('st.optional')})</span>}
                  </td>
                  <td className="tabular px-3 py-2">{c.limit !== null && c.count > 0 ? t('st.countOf', { n: c.count, lim: c.limit }) : t('st.countN', { n: c.count })}</td>
                  <td className="tabular whitespace-nowrap px-3 py-2">{first ? fmtDateTime(first.ts, lang) : '–'}</td>
                  <td className="whitespace-nowrap px-3 py-2">{users.join(', ') || '–'}</td>
                  <td className="tabular px-3 py-2 font-mono text-[0.9em]">
                    {docs.slice(0, 3).join(', ') || '–'}
                    {docs.length > 3 && <span className="text-muted"> +{docs.length - 3}</span>}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </Card>
  )
}

// --------------------------------------------------------------------------- swimlane

const MARK_TONE: Record<LaneMark, 'ok' | 'warn' | 'bad' | 'none' | 'info'> = {
  event: 'info', ok: 'ok', allowed: 'info', missing: 'bad', not_reached: 'none', expected_here: 'warn', wrong_order: 'warn', extra: 'warn', reversal: 'bad',
}

function MarkIcon({ m }: { m: LaneMark }) {
  if (m === 'event') return null
  if (m === 'wrong_order' || m === 'extra' || m === 'reversal' || m === 'missing') return <DevIcon c={m} size={14} />
  if (m === 'ok') return <StateIcon s="done" size={14} />
  if (m === 'not_reached') return <StateIcon s="not_reached" size={14} />
  if (m === 'expected_here') return <DevIcon c="wrong_order" size={14} />
  return <Repeat size={14} aria-hidden className="shrink-0 text-muted" />
}

function LaneCell({ title, sub, m, dashed }: { title: string; sub?: ReactNode; m: LaneMark; dashed?: boolean }) {
  const { t } = useI18n()
  return (
    <div className={clsx('flex h-full flex-col gap-0.5 rounded-md border px-2 py-1.5 text-[0.85em]', toneCell(MARK_TONE[m]).split(' ')[0], dashed ? 'border-dashed border-current/40' : 'border-line', m !== 'ok' && m !== 'allowed' && m !== 'event' && 'ring-1 ring-inset ring-current/20', toneCell(MARK_TONE[m]).split(' ')[1])}>
      {m !== 'event' && <span className="flex items-center gap-1 font-medium"><MarkIcon m={m} /><span className="sr-only">{t(`st.mark.${m}`)}: </span></span>}
      <span className="line-clamp-2 text-ink" title={title}>{title}</span>
      {sub && <span className="tabular text-muted">{sub}</span>}
    </div>
  )
}

function Timeline({ lanes, events, lang }: { lanes: Lane[] | null; events: StudentEvent[]; lang: 'en' | 'de' }) {
  const { t } = useI18n()
  const cols: Lane[] = lanes ?? events.map((e) => ({ kind: 'log', step: null, activity: e.activity, event_idx: e.event_idx, mark: 'event' as LaneMark, event: e }))
  const used = lanes ? [...new Set(cols.map((c) => c.mark))] : []
  const scroller = useRef<HTMLDivElement>(null)
  // bring the first deviation into view
  useEffect(() => {
    const el = scroller.current?.querySelector<HTMLElement>('[data-dev="1"]')
    if (el && scroller.current) scroller.current.scrollLeft = Math.max(0, el.offsetLeft - 140)
  }, [lanes])
  const time = (e: StudentEvent | null) => (e ? new Date(e.ts.replace(' ', 'T')).toLocaleString(lang === 'de' ? 'de-DE' : 'en-GB', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) : null)
  return (
    <Card title={t('st.timeline')} className="no-print">
      <p className="mb-3 text-[0.85em] text-muted">{lanes ? t('st.laneHint') : t('st.noLanes')}</p>
      <div ref={scroller} className="relative overflow-x-auto pb-2">
        <div className="grid gap-x-1.5 gap-y-1.5" style={{ gridTemplateColumns: `5.5rem repeat(${cols.length}, minmax(7.5rem, 1fr))` }} data-testid="lanes">
          {lanes && (
            <>
              <div className="sticky left-0 z-10 flex items-center bg-surface pr-2 font-medium text-muted">{t('st.laneTarget')}</div>
              {cols.map((c, i) => (
                <div key={`t${i}`} data-mark={c.kind !== 'log' ? c.mark : undefined}>
                  {c.kind !== 'log' && c.step ? <LaneCell title={c.step} m={c.kind === 'sync' ? 'ok' : c.mark} dashed={c.kind === 'model'} /> : <div className="h-full rounded-md border border-dashed border-line/60" aria-hidden />}
                </div>
              ))}
            </>
          )}
          <div className="sticky left-0 z-10 flex items-center bg-surface pr-2 font-medium text-muted">{t('st.laneActual')}</div>
          {cols.map((c, i) => (
            <div key={`a${i}`} data-mark={c.kind !== 'model' ? c.mark : undefined} data-dev={c.mark !== 'ok' && c.mark !== 'allowed' && c.mark !== 'event' ? '1' : undefined}>
              {c.kind !== 'model' && c.event ? (
                <LaneCell title={c.event.activity} m={c.mark} sub={<>{time(c.event)}{c.event.document_number && <><br /><span className="font-mono">{c.event.document_number}</span></>}</>} />
              ) : (
                <div className="flex h-full min-h-14 items-center justify-center rounded-md border border-dashed border-line/60 text-muted" aria-hidden>–</div>
              )}
            </div>
          ))}
        </div>
      </div>
      <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-[0.85em]" aria-label={t('co.legend')}>
        {used.map((m) => (
          <li key={m} className="inline-flex items-center gap-1.5"><MarkIcon m={m} />{t(`st.mark.${m}`)}</li>
        ))}
      </ul>
    </Card>
  )
}

// --------------------------------------------------------------------------- cohort comparison

function SpreadBar({ label, s, fmt, testid }: { label: string; s: Spread; fmt: (v: number | null | undefined) => string; testid: string }) {
  const { t, lang } = useI18n()
  if (!s.n || s.median === undefined || s.value === null) return (
    <div><div className="font-medium">{label}</div><p className="text-muted">{t('st.cmp.none')}</p></div>
  )
  const lo = Math.min(s.p10!, s.value), hi = Math.max(s.p90!, s.value)
  const pad = (hi - lo) * 0.06 || 1
  const x = (v: number) => `${((v - (lo - pad)) / (hi - lo + 2 * pad)) * 100}%`
  const w = (a: number, b: number) => `${((b - a) / (hi - lo + 2 * pad)) * 100}%`
  const above = s.value > s.p90!, below = s.value < s.p10!
  return (
    <div data-testid={testid}>
      <div className="flex items-baseline justify-between gap-2">
        <span className="font-medium">{label}</span>
        <span className="tabular text-lg font-semibold">{fmt(s.value)}</span>
      </div>
      <div className="relative my-2 h-7" aria-hidden>
        <div className="absolute top-1/2 h-1.5 min-w-1.5 -translate-y-1/2 rounded-full bg-surface-2 ring-1 ring-line" style={{ left: x(s.p10!), width: w(s.p10!, s.p90!) }} />
        <div className="absolute top-1/2 h-3.5 min-w-1.5 -translate-y-1/2 rounded bg-accent-soft ring-1 ring-accent/30" style={{ left: x(s.p25!), width: w(s.p25!, s.p75!) }} />
        <div className="absolute top-1/2 h-5 w-0.5 -translate-x-1/2 -translate-y-1/2 bg-muted" style={{ left: x(s.median) }} />
        <div className={clsx('absolute top-1/2 h-4 w-4 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-surface', above || below ? 'bg-warn' : 'bg-accent')} style={{ left: x(s.value) }} />
      </div>
      <p className="tabular text-[0.85em] text-muted">
        {t('st.cmp.median', { m: fmt(s.median) })} · P10 {fmt(s.p10)} · P90 {fmt(s.p90)}
        {s.rank != null && s.value > s.median && <> · <span className={clsx(above && 'font-medium text-warn')}>{t('st.cmp.rank', { p: fmtPct(s.rank, lang) })}</span></>}
        {s.above != null && s.value < s.median && <> · <span className={clsx(below && 'font-medium text-warn')}>{t('st.cmp.rankLow', { p: fmtPct(s.above, lang) })}</span></>}
      </p>
    </div>
  )
}

function Compare({ r, lang }: { r: Full; lang: 'en' | 'de' }) {
  const { t } = useI18n()
  return (
    <Card title={t('st.compare')} className="print-avoid">
      <div className="flex flex-col gap-5">
        <SpreadBar label={t('st.cmp.throughput')} s={r.compare.throughput} fmt={(v) => fmtDuration(v, lang)} testid="cmp-throughput" />
        <SpreadBar label={t('st.cmp.events')} s={r.compare.events} fmt={(v) => fmtNumber(v, lang)} testid="cmp-events" />
        <p className="text-[0.8em] text-muted">{t('st.compareHint')}</p>
      </div>
    </Card>
  )
}

function Events({ events, lang }: { events: StudentEvent[]; lang: 'en' | 'de' }) {
  const { t } = useI18n()
  const rows = events
  return (
    <Card title={t('st.eventsTitle')} bodyClass="p-0">
      <div className="overflow-x-auto">
        <table className="w-full text-[0.95em]">
          <thead className="text-left text-[0.85em] text-muted">
            <tr className="border-b border-line">
              <th className="px-4 py-2 font-medium">{t('st.when')}</th>
              <th className="px-3 py-2 font-medium">{t('st.activity')}</th>
              <th className="px-3 py-2 font-medium">{t('st.user')}</th>
              <th className="px-3 py-2 font-medium">{t('st.doc')}</th>
              <th className="px-3 py-2 text-right font-medium">{t('st.gap')}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((e) => (
              <tr key={e.event_idx} className="border-b border-line last:border-0">
                <td className="tabular whitespace-nowrap px-4 py-1.5">{fmtDateTime(e.ts, lang)}</td>
                <td className="px-3 py-1.5">
                  <span className="inline-flex items-center gap-1.5">
                    {e.dev && <DevIcon c={e.dev} size={14} />}
                    {e.activity}
                    {e.dev && <span className={clsx('text-[0.85em]', DEV_META[e.dev].cls)}>({t(`st.mark.${e.dev}`)})</span>}
                  </span>
                </td>
                <td className="px-3 py-1.5">{e.resource ?? '–'}</td>
                <td className="tabular px-3 py-1.5 font-mono text-[0.9em]">{e.document_number ?? '–'}</td>
                <td className="tabular px-3 py-1.5 text-right text-muted">{e.gap_s != null ? fmtDuration(e.gap_s, lang) : ''}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  )
}
