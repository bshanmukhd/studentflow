import { useMutation, useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { AlertTriangle, CheckCircle2, ClipboardCopy, Info, MessageCircleQuestion, RefreshCw, Send, XCircle } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Button, Card, inputCls, Loading } from '../components/ui'
import { ApiError, api, type StepState } from '../lib/api'
import { fmtAsOf, fmtDateTime } from '../lib/format'
import { useI18n, type Lang } from '../lib/i18n'
import { StateIcon } from '../lib/students'

type Bi = { en: string; de: string }
type Config = { enabled: false } | { enabled: true; mode: 'demo' | 'real'; exercises: { id: string; name: Bi }[]; contact: Bi }
type Guide = {
  tcode: string; tcode_name: string; prerequisites: string | null; order_hint: string | null; steps: string[]
  enter: { field: string; value: string }[]; then: string | null; check: string; common_mistakes: string[]; needs_review: boolean
}
type IssueCard = { key: string; rule: string; severity: 'high' | 'medium' | 'low'; step: string | null; message: Bi; fallback_fix: Bi | null; tcode: string | null; guide: Record<Lang, Guide> | null }
type Result = {
  student: string; exercise: { id: string; name: Bi }; status: 'complete' | 'complete_issues' | 'incomplete' | 'not_started'
  last_activity: string | null; data_updated: string | null; data_client: string | null; missing: number; token: string
  steps: { label: string; state: StepState; optional: boolean; events: { ts: string; document_number: string | null; document_type: string | null }[] }[]
  issues: IssueCard[]
}
type Answer =
  | { kind: 'entry'; tcode: string; tcode_name: string; enter: { field: string; value: string }[]; then: string | null; check: string; common_mistake: string | null; needs_review: boolean }
  | { kind: 'error'; tcode: string | null; message: Bi | null; cause: string; fix: string; needs_review: boolean }
  | { kind: 'none'; contact: Bi }
type Msg = { from: 'me' | 'bot'; text?: string; answer?: Answer }

/** Student self-check: own diagnosis only, fix guides with the student's own documents, and a rule-based help bot. */
export function CheckPage() {
  const { t, lang, setLang } = useI18n()
  const cfg = useQuery({ queryKey: ['check-config'], queryFn: () => api.get<Config>('/api/check/config') })
  const [exercise, setExercise] = useState('')
  const [sid, setSid] = useState('')
  const [botIssue, setBotIssue] = useState<{ key: string | null; n: number }>({ key: null, n: 0 })
  const lookup = useMutation({ mutationFn: () => api.post<Result>('/api/check/lookup', { exercise, student_id: sid }) })
  const exs = cfg.data?.enabled ? cfg.data.exercises : []
  useEffect(() => { if (!exercise && exs.length) setExercise(exs[0].id) }, [exs, exercise])

  const submit = (e: FormEvent) => { e.preventDefault(); if (sid.trim()) lookup.mutate() }
  const r = lookup.data

  return (
    <div className="min-h-screen bg-bg text-ink">
      <header className="flex items-center gap-3 border-b border-line bg-surface px-4 py-3">
        <span className="font-semibold">StudentFlow</span><span className="text-muted">· {t('ck.title')}</span>
        <div className="ml-auto flex gap-1" role="group" aria-label={t('ck.language')}>
          {(['en', 'de'] as Lang[]).map((l) => (
            <button key={l} onClick={() => setLang(l)} aria-pressed={lang === l} className={clsx('rounded px-2 py-1 text-[0.85em] font-medium', lang === l ? 'bg-accent text-white' : 'hover:bg-surface-2')}>{l.toUpperCase()}</button>
          ))}
        </div>
      </header>
      <main id="main" className="mx-auto flex max-w-6xl flex-col gap-4 p-4">
        {cfg.isLoading && <Loading />}
        {cfg.data && !cfg.data.enabled && (
          <Card><p className="flex items-center gap-2 text-[1.05em]" data-testid="not-active"><Info size={18} aria-hidden className="text-muted" />{t('ck.notActive')}</p></Card>
        )}
        {cfg.data?.enabled && (
          <>
            {cfg.data.mode === 'demo' && <p className="text-[0.9em] text-muted">{t('ck.demo')}</p>}
            <Card>
              <form onSubmit={submit} className="flex flex-wrap items-end gap-3">
                {exs.length > 1 && (
                  <label className="flex flex-col gap-1 text-[0.9em]">{t('ck.exercise')}
                    <select value={exercise} onChange={(e) => setExercise(e.target.value)} className={inputCls}>
                      {exs.map((x) => <option key={x.id} value={x.id}>{x.name[lang]}</option>)}
                    </select>
                  </label>
                )}
                <label className="flex flex-col gap-1 text-[0.9em]">{t('ck.id')}
                  <input value={sid} onChange={(e) => setSid(e.target.value)} placeholder={t('ck.idPh')} autoComplete="off" spellCheck={false} className={clsx(inputCls, 'w-56 font-mono')} />
                </label>
                <Button type="submit" variant="primary" disabled={!sid.trim() || lookup.isPending}>{t('ck.check')}</Button>
              </form>
              {lookup.error && <p role="alert" className="mt-3 text-bad">{lookupError(lookup.error, t)}</p>}
            </Card>
            {r && (
              <div className="grid gap-4 lg:grid-cols-[1fr_22rem]">
                <Report r={r} lang={lang} onRecheck={() => lookup.mutate()} rechecking={lookup.isPending} onAsk={(key) => setBotIssue((b) => ({ key, n: b.n + 1 }))} />
                <Bot key={r.token} r={r} lang={lang} contact={cfg.data.contact} ask={botIssue} />
              </div>
            )}
          </>
        )}
      </main>
    </div>
  )
}

function lookupError(e: unknown, t: (k: string) => string) {
  if (e instanceof ApiError) {
    if (e.status === 429) return t('ck.tooMany')
    try { return t(`ck.err.${JSON.parse(e.message).error}`) } catch { /* plain text */ }
    return e.message
  }
  return String(e)
}

function Report({ r, lang, onRecheck, rechecking, onAsk }: { r: Result; lang: Lang; onRecheck: () => void; rechecking: boolean; onAsk: (key: string) => void }) {
  const { t } = useI18n()
  const serious = r.issues.filter((i) => i.severity !== 'low').length
  const status = r.status === 'complete' ? { icon: CheckCircle2, cls: 'text-ok', text: t('ck.s.complete') }
    : r.status === 'complete_issues' ? { icon: AlertTriangle, cls: 'text-warn', text: t(serious === 1 ? 'ck.s.issue1' : 'ck.s.issues', { n: serious }) }
    : { icon: XCircle, cls: 'text-bad', text: t(r.missing === 1 ? 'ck.s.incomplete1' : 'ck.s.incomplete', { n: r.missing }) }
  return (
    <div className="flex flex-col gap-4" data-testid="check-result">
      <Card>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className={clsx('flex items-center gap-2 text-xl font-semibold', status.cls)} data-testid="check-status"><status.icon size={22} aria-hidden />{status.text}</h1>
          <span className="text-muted">{r.student} · {r.exercise.name[lang]}</span>
        </div>
        <p className="mt-1 text-[0.9em] text-muted">{t('ck.lastActivity')}: {fmtDateTime(r.last_activity, lang)}</p>
        <div className="mt-3 flex flex-wrap items-center gap-3 text-[0.9em]">
          <Button size="sm" icon={<RefreshCw size={14} aria-hidden />} onClick={onRecheck} disabled={rechecking}>{t('ck.recheck')}</Button>
          <span className="text-muted" data-testid="data-as-of">{r.data_client && r.data_updated ? t('live.asOf', { time: fmtAsOf(r.data_updated, lang), client: r.data_client }) : t('ck.updated', { d: fmtDateTime(r.data_updated, lang) })}</span>
        </div>
      </Card>

      {r.issues.length === 0 && r.status === 'complete' && (
        <Card><p className="flex items-center gap-2 text-ok" data-testid="all-good"><CheckCircle2 size={18} aria-hidden />{t('ck.allGood')}</p></Card>
      )}

      {r.issues.length > 0 && (
        <section aria-label={t('ck.issues')} className="flex flex-col gap-3">
          {r.issues.map((i) => <IssueView key={i.key} i={i} lang={lang} onAsk={() => onAsk(i.key)} />)}
        </section>
      )}

      <Card title={t('ck.steps')}>
        <ol className="flex flex-col gap-1.5" data-testid="check-steps">
          {r.steps.map((s) => (
            <li key={s.label} className="flex flex-wrap items-baseline gap-x-2">
              <StateIcon s={s.state} className="self-center" />
              <span className={clsx(s.state === 'done' ? '' : 'font-medium')}>{s.label}</span>
              <span className="text-[0.85em] text-muted">{t(`state.${s.state}`)}{s.optional ? ` · ${t('ck.optional')}` : ''}</span>
              {s.events[0] && <span className="tabular text-[0.85em] text-muted">· {fmtDateTime(s.events[0].ts, lang)}{s.events[0].document_number ? ` · ${s.events[0].document_type ?? ''} ${s.events[0].document_number}` : ''}</span>}
            </li>
          ))}
        </ol>
      </Card>
    </div>
  )
}

function TCode({ code, name }: { code: string; name?: string | null }) {
  const { t } = useI18n()
  const [copied, setCopied] = useState(false)
  return (
    <div className="flex flex-wrap items-center gap-2">
      <button type="button" data-testid="tcode" onClick={() => { void navigator.clipboard?.writeText(code); setCopied(true); setTimeout(() => setCopied(false), 1500) }}
        title={t('ck.copy')} className="inline-flex items-center gap-1.5 rounded-lg border-2 border-accent px-3 py-1 font-mono text-lg font-bold text-accent hover:bg-accent-soft">
        {code}<ClipboardCopy size={15} aria-hidden />
      </button>
      {name && <span className="text-muted">{name}</span>}
      {copied && <span className="text-[0.85em] text-ok" role="status">{t('ck.copied')}</span>}
    </div>
  )
}

function IssueView({ i, lang, onAsk }: { i: IssueCard; lang: Lang; onAsk: () => void }) {
  const { t } = useI18n()
  const g = i.guide?.[lang]
  return (
    <Card className={clsx('border-l-4', i.severity === 'high' ? 'border-l-bad' : i.severity === 'medium' ? 'border-l-warn' : 'border-l-line')}>
      <article data-rule={i.rule} data-testid="check-issue" className="flex flex-col gap-3">
        <div>
          <h2 className="text-[0.85em] font-medium uppercase tracking-wide text-muted">{t('ck.whatsWrong')}</h2>
          <p className="text-[1.05em] font-medium">{i.message[lang]}</p>
        </div>
        {(g || i.tcode) && (
          <div>
            <h2 className="mb-1 text-[0.85em] font-medium uppercase tracking-wide text-muted">{t('ck.fixWith')}</h2>
            <TCode code={g?.tcode ?? i.tcode!} name={g?.tcode_name} />
          </div>
        )}
        {g ? (
          <>
            {g.prerequisites && <p className="text-[0.95em]"><span className="font-medium">{t('ck.before')}:</span> {g.prerequisites}</p>}
            {g.order_hint && <p className="flex gap-2 rounded-lg bg-warn-soft px-3 py-2 text-[0.95em]"><AlertTriangle size={16} aria-hidden className="mt-0.5 shrink-0 text-warn" />{g.order_hint}</p>}
            <div>
              <h2 className="mb-1 text-[0.85em] font-medium uppercase tracking-wide text-muted">{t('ck.howTo')}</h2>
              <ol className="list-decimal space-y-1 pl-5" data-testid="fix-steps">{g.steps.map((s, n) => <li key={n}>{s}</li>)}</ol>
            </div>
            <p><span className="font-medium">{t('ck.checkIt')}:</span> {g.check}</p>
            {g.common_mistakes.length > 0 && (
              <ul className="list-disc space-y-0.5 pl-5 text-[0.95em] text-muted">{g.common_mistakes.map((m, n) => <li key={n}><span className="font-medium text-ink">{t('ck.mistake')}:</span> {m}</li>)}</ul>
            )}
            {g.needs_review && <p className="flex items-center gap-2 text-[0.9em] text-muted"><Info size={15} aria-hidden />{t('ck.review')}</p>}
          </>
        ) : (
          <>
            {i.fallback_fix && <p>{i.fallback_fix[lang]}</p>}
            <p className="flex items-center gap-2 text-[0.9em] text-muted"><Info size={15} aria-hidden />{t('ck.noGuide')}</p>
          </>
        )}
        <div><Button size="sm" icon={<MessageCircleQuestion size={15} aria-hidden />} onClick={onAsk}>{t('ck.ask')}</Button></div>
      </article>
    </Card>
  )
}

function Bot({ r, lang, contact, ask }: { r: Result; lang: Lang; contact: Bi; ask: { key: string | null; n: number } }) {
  const { t } = useI18n()
  const [msgs, setMsgs] = useState<Msg[]>([{ from: 'bot', text: t(r.issues.length ? 'bot.hello' : 'bot.helloNone') }])
  const [q, setQ] = useState('')
  const end = useRef<HTMLDivElement>(null)
  const send = useMutation({
    mutationFn: (v: { question: string; issue: string | null }) => api.post<Answer>('/api/check/ask', { token: r.token, question: v.question, issue: v.issue, lang }),
    onSuccess: (answer) => setMsgs((m) => [...m, { from: 'bot', answer }]),
    onError: () => setMsgs((m) => [...m, { from: 'bot', text: t('bot.expired') }]),
  })
  const quick = (i: IssueCard) => {
    setMsgs((m) => [...m, { from: 'me', text: t('bot.helpWith', { x: `${i.guide?.[lang].tcode_name ?? i.step ?? i.rule} (${i.guide?.[lang].tcode ?? i.tcode})` }) }])
    send.mutate({ question: '', issue: i.key })
  }
  useEffect(() => {
    const i = r.issues.find((x) => x.key === ask.key)
    if (i) quick(i)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ask.n])
  useEffect(() => { end.current?.scrollIntoView?.({ block: 'nearest' }) }, [msgs])
  const submit = (e: FormEvent) => {
    e.preventDefault()
    const text = q.trim()
    if (!text) return
    setMsgs((m) => [...m, { from: 'me', text }])
    setQ('')
    send.mutate({ question: text, issue: null })
  }
  return (
    <aside aria-label={t('bot.title')} className="lg:sticky lg:top-4 lg:self-start">
      <Card title={t('bot.title')} bodyClass="flex flex-col gap-2 p-3">
        <div className="flex max-h-[60vh] flex-col gap-2 overflow-y-auto" data-testid="bot-log" aria-live="polite">
          {msgs.map((m, n) => (
            <div key={n} className={clsx('rounded-lg px-3 py-2 text-[0.92em]', m.from === 'me' ? 'self-end bg-accent-soft' : 'bg-surface-2')}>
              {m.text}{m.answer && <AnswerView a={m.answer} lang={lang} contact={contact} />}
            </div>
          ))}
          {msgs.length === 1 && r.issues.filter((i) => i.tcode).map((i) => (
            <button key={i.key} type="button" onClick={() => quick(i)} className="self-start rounded-full border border-accent px-3 py-1 text-left text-[0.88em] text-accent hover:bg-accent-soft">
              {t('bot.helpWith', { x: `${i.guide?.[lang].tcode_name ?? i.step ?? i.rule} (${i.guide?.[lang].tcode ?? i.tcode})` })}
            </button>
          ))}
          <div ref={end} />
        </div>
        <form onSubmit={submit} className="flex gap-2">
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('bot.ph')} aria-label={t('bot.ph')} maxLength={500} className={clsx(inputCls, 'min-w-0 flex-1')} />
          <Button type="submit" variant="primary" aria-label={t('bot.send')} disabled={!q.trim() || send.isPending} icon={<Send size={15} aria-hidden />} />
        </form>
        <p className="text-[0.8em] text-muted">{t('bot.note')}</p>
      </Card>
    </aside>
  )
}

function AnswerView({ a, lang, contact }: { a: Answer; lang: Lang; contact: Bi }) {
  const { t } = useI18n()
  if (a.kind === 'none') return <p data-testid="bot-none">{t('bot.none')} {contact[lang]}</p>
  const row = (k: string, v: React.ReactNode) => <div className="grid grid-cols-[6.5rem_1fr] gap-2"><dt className="font-medium">{k}</dt><dd>{v}</dd></div>
  if (a.kind === 'error') {
    return (
      <dl className="flex flex-col gap-1" data-testid="bot-answer">
        {a.message && row(t('bot.message'), a.message[lang])}
        {a.tcode && row(t('bot.transaction'), <span className="font-mono font-bold">{a.tcode}</span>)}
        {row(t('bot.cause'), a.cause)}
        {row(t('bot.fix'), a.fix)}
        {a.needs_review && <p className="text-muted">{t('ck.review')}</p>}
      </dl>
    )
  }
  return (
    <dl className="flex flex-col gap-1" data-testid="bot-answer">
      {row(t('bot.transaction'), <><span className="font-mono font-bold">{a.tcode}</span> <span className="text-muted">{a.tcode_name}</span></>)}
      {a.enter.length > 0 && row(t('bot.enter'), <ul>{a.enter.map((x, n) => <li key={n}>{x.field} → <span className="font-mono font-medium">{x.value}</span></li>)}</ul>)}
      {a.then && row(t('bot.then'), a.then)}
      {row(t('bot.check'), a.check)}
      {a.common_mistake && row(t('bot.mistake'), a.common_mistake)}
      {a.needs_review && <p className="text-muted">{t('ck.review')}</p>}
    </dl>
  )
}
