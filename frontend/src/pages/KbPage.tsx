import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { ExternalLink, Pencil, Plus, Save, Trash2, X } from 'lucide-react'
import { useState } from 'react'
import { Badge, Button, Card, EmptyState, ErrorBox, inputCls, Loading } from '../components/ui'
import { api } from '../lib/api'
import { fmtDateTime } from '../lib/format'
import { useI18n, type Lang } from '../lib/i18n'

type Bi = { en: string; de: string }
type Entry = {
  id: string; tcode: string; activity?: string; rules?: string[]; keywords?: (string | number)[]; needs_review?: boolean; source?: string
  tcode_name: Bi; check: Bi; prerequisites?: Bi; order_hint?: Bi; then?: Bi
  steps: { en: string[]; de: string[] }; enter?: { field: Bi; value: string }[]; common_mistakes?: Bi[]
  [k: string]: unknown
}
type Exercise = { id: string; file: string; name: Bi; process: string; entries: Entry[]; errors: { id: string }[] }
export type Kb = { enabled: boolean; mode: 'demo' | 'real'; warning: Bi | null; exercises: Exercise[] }
type Unanswered = { id: string; ts: string | null; exercise: string; question: string; rule: string | null }
type Stats = { lookups_per_day: { day: string; n: number }[]; top_issues: { exercise: string; rule: string; name: Bi; n: number }[]; top_tcodes: { tcode: string; n: number }[]; unanswered: number }

const LANGS: Lang[] = ['en', 'de']
const BI_TEXT = ['tcode_name', 'prerequisites', 'order_hint', 'then', 'check'] as const
type Form = {
  id: string; tcode: string; activity: string; rules: string; keywords: string; needs_review: boolean
  text: Record<(typeof BI_TEXT)[number], Bi>; steps: Bi; enter: Bi; mistakes: Bi
}

const lines = (s: string) => s.split('\n').map((x) => x.trim()).filter(Boolean)
const list = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean)
const both = (f: (l: Lang) => string): Bi => ({ en: f('en'), de: f('de') })

function toForm(e: Partial<Entry>): Form {
  return {
    id: e.id ?? '', tcode: e.tcode ?? '', activity: e.activity ?? '', rules: (e.rules ?? []).join(', '), keywords: (e.keywords ?? []).join(', '),
    needs_review: !!e.needs_review,
    text: Object.fromEntries(BI_TEXT.map((k) => [k, both((l) => (e[k] as Bi | undefined)?.[l] ?? '')])) as Form['text'],
    steps: both((l) => (e.steps?.[l] ?? []).join('\n')),
    enter: both((l) => (e.enter ?? []).map((x) => `${x.field[l]} = ${x.value}`).join('\n')),
    mistakes: both((l) => (e.common_mistakes ?? []).map((m) => m[l]).join('\n')),
  }
}

/** Back to the YAML shape; keeps fields the form does not show. Throws a readable message when EN and DE lines do not pair up. */
function fromForm(f: Form, orig: Partial<Entry>, t: (k: string) => string): Entry {
  const e: Record<string, unknown> = { ...orig, id: f.id.trim(), tcode: f.tcode.trim().toUpperCase() }
  const set = (k: string, v: unknown, keep: boolean) => { if (keep) e[k] = v; else delete e[k] }
  set('activity', f.activity.trim(), !!f.activity.trim())
  set('rules', list(f.rules), list(f.rules).length > 0)
  set('keywords', list(f.keywords), list(f.keywords).length > 0)
  set('needs_review', true, f.needs_review)
  for (const k of BI_TEXT) set(k, both((l) => f.text[k][l].trim()), !!(f.text[k].en.trim() || f.text[k].de.trim()))
  e.steps = { en: lines(f.steps.en), de: lines(f.steps.de) }
  const [men, mde] = [lines(f.mistakes.en), lines(f.mistakes.de)]
  if (men.length !== mde.length) throw new Error(t('sc.pairMistakes'))
  set('common_mistakes', men.map((en, i) => ({ en, de: mde[i] })), men.length > 0)
  const [nen, nde] = [lines(f.enter.en), lines(f.enter.de)]
  if (nen.length !== nde.length || [...nen, ...nde].some((x) => !x.includes(' = '))) throw new Error(t('sc.pairEnter'))
  const split = (x: string) => [x.slice(0, x.indexOf(' = ')).trim(), x.slice(x.indexOf(' = ') + 3).trim()]
  set('enter', nen.map((x, i) => ({ field: { en: split(x)[0], de: split(nde[i])[0] }, value: split(x)[1] })), nen.length > 0)
  return e as Entry
}

/** Tutor side of the self-check: the help bot's knowledge base, questions it could not answer, and usage counts (no student IDs). */
export function KbPage() {
  const { t, lang } = useI18n()
  const qc = useQueryClient()
  const kb = useQuery({ queryKey: ['kb'], queryFn: () => api.get<Kb>('/api/kb') })
  const un = useQuery({ queryKey: ['kb-unanswered'], queryFn: () => api.get<Unanswered[]>('/api/kb/unanswered') })
  const stats = useQuery({ queryKey: ['kb-stats'], queryFn: () => api.get<Stats>('/api/kb/stats') })
  const [exId, setExId] = useState('')
  const [edit, setEdit] = useState<{ ex: string; orig: Partial<Entry>; isNew: boolean; from?: string } | null>(null)
  const dismiss = useMutation({
    mutationFn: (id: string) => api.del(`/api/kb/unanswered/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['kb-unanswered'] }),
  })

  if (kb.isLoading) return <Loading />
  if (kb.error) return <ErrorBox error={kb.error} onRetry={() => kb.refetch()} />
  const d = kb.data!
  const ex = d.exercises.find((x) => x.id === exId) ?? d.exercises[0]
  const exName = (id: string) => d.exercises.find((x) => x.id === id)?.name[lang] ?? id

  return (
    <div className="mx-auto flex max-w-[1400px] flex-col gap-4">
      <div>
        <h1 className="text-xl font-semibold">{t('sc.title')}</h1>
        <p className="max-w-3xl text-muted">{t('sc.intro')}</p>
        <p className="mt-2 flex flex-wrap items-center gap-2 text-[0.92em]">
          {d.enabled ? <Badge tone={d.mode === 'real' ? 'warn' : 'ok'}>{t(d.mode === 'real' ? 'sc.onReal' : 'sc.onDemo')}</Badge> : <Badge tone="none">{t('sc.off')}</Badge>}
          <a href="/check" target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-accent hover:underline">{t('sc.openCheck')}<ExternalLink size={13} aria-hidden /></a>
          {!d.enabled && <span className="text-muted">{t('sc.howOn')}</span>}
        </p>
      </div>

      {edit ? (
        <Editor key={`${edit.ex}:${edit.orig.id ?? ''}:${edit.from ?? ''}`} {...edit} exName={exName(edit.ex)} onClose={() => setEdit(null)} />
      ) : (
        <Card
          title={t('sc.entries')}
          bodyClass="p-0"
          actions={
            <>
              <select value={ex.id} onChange={(e) => setExId(e.target.value)} className={inputCls} aria-label={t('ck.exercise')}>
                {d.exercises.map((x) => <option key={x.id} value={x.id}>{x.name[lang]}</option>)}
              </select>
              <Button size="sm" icon={<Plus size={14} aria-hidden />} onClick={() => setEdit({ ex: ex.id, orig: {}, isNew: true })}>{t('sc.new')}</Button>
            </>
          }
        >
          <p className="px-4 pt-3 text-[0.85em] text-muted">{t('sc.file', { f: ex.file })}</p>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[0.92em]" data-testid="kb-entries">
              <thead className="text-[0.85em] text-muted">
                <tr className="border-b border-line">
                  <th className="px-4 py-2 font-medium">{t('bot.transaction')}</th>
                  <th className="px-4 py-2 font-medium">EN</th>
                  <th className="px-4 py-2 font-medium">DE</th>
                  <th className="px-4 py-2 font-medium">{t('sc.linked')}</th>
                  <th className="px-4 py-2" />
                </tr>
              </thead>
              <tbody>
                {ex.entries.map((e) => (
                  <tr key={e.id} className="border-b border-line last:border-0">
                    <td className="px-4 py-2 font-mono font-semibold">{e.tcode}</td>
                    <td className="px-4 py-2">{e.tcode_name.en}</td>
                    <td className="px-4 py-2">{e.tcode_name.de}</td>
                    <td className="px-4 py-2 text-[0.9em] text-muted">
                      {[...(e.rules ?? []), e.activity && `/${e.activity}/`].filter(Boolean).join(', ')}
                      {e.needs_review && <> <Badge tone="warn">{t('sc.review')}</Badge></>}
                    </td>
                    <td className="px-4 py-2 text-right">
                      <Button size="sm" variant="ghost" icon={<Pencil size={14} aria-hidden />} onClick={() => setEdit({ ex: ex.id, orig: e, isNew: false })} aria-label={`${t('sc.edit')} ${e.id}`}>{t('sc.edit')}</Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title={t('sc.unanswered', { n: un.data?.length ?? 0 })}>
          {un.data?.length ? (
            <ul className="flex flex-col divide-y divide-line" data-testid="kb-unanswered">
              {un.data.map((u) => (
                <li key={u.id} className="flex flex-wrap items-center gap-2 py-2">
                  <div className="min-w-0 flex-1">
                    <p className="font-medium">“{u.question}”</p>
                    <p className="text-[0.85em] text-muted">{exName(u.exercise)} · {fmtDateTime(u.ts, lang)}{u.rule ? ` · ${u.rule}` : ''}</p>
                  </div>
                  <Button size="sm" icon={<Plus size={14} aria-hidden />}
                    onClick={() => setEdit({ ex: u.exercise, isNew: true, from: u.id, orig: { keywords: [u.question.toLowerCase()], rules: u.rule ? [u.rule] : undefined } })}>
                    {t('sc.fromQuestion')}
                  </Button>
                  <Button size="sm" variant="ghost" icon={<Trash2 size={14} aria-hidden />} onClick={() => dismiss.mutate(u.id)} aria-label={t('sc.dismiss')} />
                </li>
              ))}
            </ul>
          ) : <EmptyState title={t('sc.noUnanswered')} />}
        </Card>

        <Card title={t('sc.usage')}>
          {stats.data && (stats.data.lookups_per_day.length ? (
            <div className="grid gap-4 sm:grid-cols-3 text-[0.92em]" data-testid="kb-stats">
              <CountList title={t('sc.perDay')} rows={stats.data.lookups_per_day.map((r) => [r.day, r.n])} />
              <CountList title={t('sc.topIssues')} rows={stats.data.top_issues.map((r) => [r.name[lang], r.n])} />
              <CountList title={t('sc.topTcodes')} rows={stats.data.top_tcodes.map((r) => [r.tcode, r.n])} mono />
            </div>
          ) : <EmptyState title={t('sc.noUsage')} />)}
        </Card>
      </div>
    </div>
  )
}

function CountList({ title, rows, mono }: { title: string; rows: [string, number][]; mono?: boolean }) {
  return (
    <div>
      <h3 className="mb-1 text-[0.85em] font-medium text-muted">{title}</h3>
      <ul className="flex flex-col gap-0.5">
        {rows.map(([k, n]) => <li key={k} className="flex justify-between gap-2"><span className={clsx('truncate', mono && 'font-mono')}>{k}</span><span className="tabular text-muted">{n}</span></li>)}
      </ul>
    </div>
  )
}

function Editor({ ex, exName, orig, isNew, from, onClose }: { ex: string; exName: string; orig: Partial<Entry>; isNew: boolean; from?: string; onClose: () => void }) {
  const { t } = useI18n()
  const qc = useQueryClient()
  const [f, setF] = useState(() => toForm(orig))
  const [err, setErr] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: async () => {
      const entry = fromForm(f, orig, t)
      await (isNew ? api.post(`/api/kb/${ex}/entries`, entry) : api.put(`/api/kb/${ex}/entries/${orig.id}`, entry))
      if (from) await api.del(`/api/kb/unanswered/${from}`)
    },
    onSuccess: () => { ['kb', 'kb-unanswered'].forEach((k) => qc.invalidateQueries({ queryKey: [k] })); onClose() },
    onError: (e) => setErr(e instanceof Error ? e.message : String(e)),
  })
  const bi = (label: string, get: (l: Lang) => string, put: (l: Lang, v: string) => void, rows = 1, hint?: string) => (
    <div key={label} className="grid gap-2 md:grid-cols-[10rem_1fr_1fr]">
      <span className="pt-2 text-[0.9em] font-medium">{label}{hint && <span className="block text-[0.85em] font-normal text-muted">{hint}</span>}</span>
      {LANGS.map((l) => rows > 1
        ? <textarea key={l} rows={rows} value={get(l)} onChange={(e) => put(l, e.target.value)} aria-label={`${label} ${l.toUpperCase()}`} className={clsx(inputCls, 'h-auto py-1.5')} />
        : <input key={l} value={get(l)} onChange={(e) => put(l, e.target.value)} aria-label={`${label} ${l.toUpperCase()}`} className={inputCls} />)}
    </div>
  )
  const plain = (label: string, k: 'id' | 'tcode' | 'activity' | 'rules' | 'keywords', hint?: string) => (
    <label className="flex flex-col gap-1 text-[0.9em] font-medium">{label}
      <input value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} className={clsx(inputCls, 'font-normal', ['id', 'tcode', 'activity'].includes(k) && 'font-mono')} />
      {hint && <span className="text-[0.85em] font-normal text-muted">{hint}</span>}
    </label>
  )
  return (
    <Card title={`${isNew ? t('sc.new') : `${t('sc.edit')}: ${orig.id}`} · ${exName}`} actions={<Button size="sm" variant="ghost" icon={<X size={14} aria-hidden />} onClick={onClose}>{t('sc.cancel')}</Button>}>
      <form className="flex flex-col gap-3" onSubmit={(e) => { e.preventDefault(); setErr(null); save.mutate() }} data-testid="kb-editor">
        <div className="grid gap-3 md:grid-cols-3">
          {plain('ID', 'id', t('sc.idHint'))}
          {plain(t('bot.transaction'), 'tcode')}
          {plain(t('sc.activity'), 'activity', t('sc.activityHint'))}
          {plain(t('sc.rules'), 'rules', t('sc.listHint'))}
          <div className="md:col-span-2">{plain(t('sc.keywords'), 'keywords', t('sc.keywordsHint'))}</div>
        </div>
        <div className="hidden gap-2 text-[0.85em] font-medium text-muted md:grid md:grid-cols-[10rem_1fr_1fr]"><span /><span>English</span><span>Deutsch</span></div>
        {BI_TEXT.map((k) => bi(t(`sc.f.${k}`), (l) => f.text[k][l], (l, v) => setF({ ...f, text: { ...f.text, [k]: { ...f.text[k], [l]: v } } }), k === 'tcode_name' ? 1 : 2))}
        {bi(t('sc.f.steps'), (l) => f.steps[l], (l, v) => setF({ ...f, steps: { ...f.steps, [l]: v } }), 5, t('sc.linesHint'))}
        {bi(t('sc.f.enter'), (l) => f.enter[l], (l, v) => setF({ ...f, enter: { ...f.enter, [l]: v } }), 3, t('sc.enterHint'))}
        {bi(t('sc.f.mistakes'), (l) => f.mistakes[l], (l, v) => setF({ ...f, mistakes: { ...f.mistakes, [l]: v } }), 2, t('sc.linesHint'))}
        <p className="text-[0.85em] text-muted">{t('sc.placeholders')}</p>
        <label className="flex items-center gap-2 text-[0.92em]">
          <input type="checkbox" checked={f.needs_review} onChange={(e) => setF({ ...f, needs_review: e.target.checked })} />{t('sc.needsReview')}
        </label>
        {err && <p role="alert" className="text-bad">{err}</p>}
        <div><Button type="submit" variant="primary" icon={<Save size={15} aria-hidden />} disabled={save.isPending}>{t('sc.save')}</Button></div>
      </form>
    </Card>
  )
}
