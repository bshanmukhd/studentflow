import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pause, Play, Plug, Plus, RefreshCw, RotateCcw, ShieldCheck, Trash2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Badge, Button, Card, ErrorBox, Field, inputCls, Loading } from '../components/ui'
import { api } from '../lib/api'
import { fmtDateTime, fmtNumber } from '../lib/format'
import { useI18n } from '../lib/i18n'

type Schedule = { enabled: boolean; interval_min: number; days: number[]; from: string; to: string; weekly_full: { enabled: boolean; day: number; time: string } }
type Run = { id: string; template: string; kind: 'full' | 'delta'; started: string; ended: string | null; status: 'ok' | 'failed'; rows: Record<string, number>; diff: Record<string, { before: number | null; after: number }>; error: string | null }
type Conn = {
  id: string; name: string; kind: 'rfc' | 'soap' | 'hana' | 'folder'; params: Record<string, string>; templates: string[]; schedule: Schedule; overlap_days: number
  has_password: boolean | null; last_success: Run | null; last_error: Run | null; next_run: string | null
  hwm: { template: string; table: string; value: string; tz: string }[]; datasets: Record<string, string>
}
type TestResult = { ok: boolean; error?: string; system_id?: string; release?: string; client?: string; host?: string; timezone?: string; read_test?: Check | null }
type Check = { template: string; table: string; ok: boolean; error?: string }
type Template = { id: string; name: { en: string; de: string } }

const FIELDS: Record<Exclude<Conn['kind'], 'folder'>, string[]> = {
  rfc: ['ashost', 'sysnr', 'client', 'user', 'lang', 'saprouter'],
  soap: ['ashost', 'https_port', 'client', 'user', 'lang'],
  hana: ['hana_host', 'hana_port', 'schema', 'client', 'user'],
}
const OPTIONAL = ['lang', 'saprouter']
const NEW: Omit<Conn, 'id' | 'has_password' | 'last_success' | 'last_error' | 'next_run' | 'hwm' | 'datasets'> = {
  name: '', kind: 'rfc', params: { lang: 'EN' }, templates: [], overlap_days: 1,
  schedule: { enabled: false, interval_min: 15, days: [0, 1, 2, 3, 4], from: '07:00', to: '20:00', weekly_full: { enabled: false, day: 6, time: '03:00' } },
}

/** Settings → SAP connections and the data status per connection. Passwords are sent, never shown or prefilled. */
export function LivePage() {
  const { t } = useI18n()
  const list = useQuery({ queryKey: ['sap'], queryFn: () => api.get<{ sdk: boolean; connections: Conn[] }>('/api/sap/connections'), refetchInterval: 10_000 })
  const [adding, setAdding] = useState(false)
  if (list.isLoading) return <Loading />
  if (list.error) return <ErrorBox error={list.error} onRetry={() => list.refetch()} />
  const { sdk, connections } = list.data!
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="mr-auto text-xl font-semibold">{t('live.title')}</h1>
        <Button variant="primary" icon={<Plus size={16} aria-hidden />} onClick={() => setAdding(true)} disabled={adding}>{t('live.add')}</Button>
      </div>
      {!sdk && connections.some((c) => c.kind === 'rfc') && <p className="rounded-lg bg-warn-soft px-3 py-2 text-[0.92em]" data-testid="no-sdk">{t('live.noSdk')}</p>}
      <p className="text-[0.92em] text-muted">{t('live.readOnly')}</p>
      {/* without the RFC SDK (always so in the packaged app) a new connection starts as HTTPS with Make-to-Order */}
      {adding && <ConnForm initial={sdk ? NEW : { ...NEW, kind: 'soap', params: { lang: 'EN' }, templates: ['mto'] }} onDone={() => setAdding(false)} />}
      {connections.map((c) => <ConnCard key={c.id} c={c} />)}
      {!connections.length && !adding && <Card><p className="text-muted">{t('live.none')}</p></Card>}
    </div>
  )
}

function ConnForm({ initial, id, onDone }: { initial: typeof NEW; id?: string; onDone: () => void }) {
  const { t, lang } = useI18n()
  const qc = useQueryClient()
  const templates = useQuery({ queryKey: ['templates'], queryFn: () => api.get<Template[]>('/api/pipelines/templates') })
  const [c, setC] = useState(initial)
  const [password, setPassword] = useState('')
  const save = useMutation({
    mutationFn: () => {
      const body = { ...c, ...(password ? { password } : {}) }
      return id ? api.put(`/api/sap/connections/${id}`, body) : api.post('/api/sap/connections', body)
    },
    onSuccess: async () => { setPassword(''); await qc.invalidateQueries({ queryKey: ['sap'] }); onDone() },
  })
  const set = (k: string, v: string) => setC({ ...c, params: { ...c.params, [k]: v } })
  const sch = (p: Partial<Schedule>) => setC({ ...c, schedule: { ...c.schedule, ...p } })
  const submit = (e: FormEvent) => { e.preventDefault(); save.mutate() }
  const days = t('live.days').split(',')
  return (
    <Card title={id ? c.name : t('live.add')}>
      <form onSubmit={submit} className="flex flex-col gap-3" data-testid="conn-form">
        <div className="flex flex-wrap gap-3">
          <Field label={t('live.name')}><input className={inputCls} required value={c.name} onChange={(e) => setC({ ...c, name: e.target.value })} /></Field>
          <Field label={t('live.kind')}>
            <select className={inputCls} value={c.kind} onChange={(e) => setC({ ...c, kind: e.target.value as Conn['kind'] })}>
              <option value="rfc">{t('live.kind.rfc')}</option>
              <option value="soap">{t('live.kind.soap')}</option>
              <option value="hana">{t('live.kind.hana')}</option>
              <option value="folder">{t('live.kind.folder')}</option>
            </select>
          </Field>
        </div>
        {c.kind !== 'folder' ? (
          <div className="flex flex-wrap gap-3">
            {FIELDS[c.kind].map((k) => (
              <Field key={k} label={t(`live.p.${k}`)}>
                <input className={inputCls} value={c.params[k] ?? ''} required={!OPTIONAL.includes(k)} onChange={(e) => set(k, e.target.value)} />
              </Field>
            ))}
            <Field label={t('live.p.passwd')} hint={id ? t('live.passwordKeep') : t('live.passwordWhere')}>
              <input className={inputCls} type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            </Field>
          </div>
        ) : (
          <Field label={t('live.p.folder')}><input className={`${inputCls} w-[32rem] max-w-full`} required value={c.params.folder ?? ''} onChange={(e) => set('folder', e.target.value)} /></Field>
        )}
        <fieldset>
          <legend className="mb-1 font-medium">{t('live.templates')}</legend>
          <div className="flex flex-wrap gap-3">
            {(templates.data ?? []).map((tp) => (
              <label key={tp.id} className="flex items-center gap-1.5">
                <input type="checkbox" checked={c.templates.includes(tp.id)}
                  onChange={(e) => setC({ ...c, templates: e.target.checked ? [...c.templates, tp.id] : c.templates.filter((x) => x !== tp.id) })} />
                {tp.name[lang]}
              </label>
            ))}
          </div>
        </fieldset>
        <fieldset className="flex flex-wrap items-end gap-3">
          <legend className="mb-1 font-medium">{t('live.schedule')}</legend>
          <label className="flex h-9 items-center gap-1.5"><input type="checkbox" checked={c.schedule.enabled} onChange={(e) => sch({ enabled: e.target.checked })} />{t('live.auto')}</label>
          <Field label={t('live.every')}><input className={`${inputCls} w-20`} type="number" min={5} value={c.schedule.interval_min} onChange={(e) => sch({ interval_min: Number(e.target.value) })} /></Field>
          <Field label={t('live.from')}><input className={inputCls} type="time" value={c.schedule.from} onChange={(e) => sch({ from: e.target.value })} /></Field>
          <Field label={t('live.to')}><input className={inputCls} type="time" value={c.schedule.to} onChange={(e) => sch({ to: e.target.value })} /></Field>
          <div className="flex h-9 items-center gap-2" role="group" aria-label={t('live.onDays')}>
            {days.map((d, i) => (
              <label key={d} className="flex items-center gap-1"><input type="checkbox" checked={c.schedule.days.includes(i)}
                onChange={(e) => sch({ days: e.target.checked ? [...c.schedule.days, i].sort() : c.schedule.days.filter((x) => x !== i) })} />{d}</label>
            ))}
          </div>
          <label className="flex h-9 items-center gap-1.5"><input type="checkbox" checked={c.schedule.weekly_full.enabled}
            onChange={(e) => sch({ weekly_full: { ...c.schedule.weekly_full, enabled: e.target.checked } })} />{t('live.weeklyFull', { d: days[c.schedule.weekly_full.day], h: c.schedule.weekly_full.time })}</label>
          <Field label={t('live.overlap')}><input className={`${inputCls} w-20`} type="number" min={0} value={c.overlap_days} onChange={(e) => setC({ ...c, overlap_days: Number(e.target.value) })} /></Field>
        </fieldset>
        {save.error && <ErrorBox error={save.error} />}
        <div className="flex gap-2">
          <Button variant="primary" type="submit" disabled={save.isPending}>{t('live.save')}</Button>
          <Button type="button" variant="ghost" onClick={onDone}>{t('live.cancel')}</Button>
        </div>
      </form>
    </Card>
  )
}

function ConnCard({ c }: { c: Conn }) {
  const { t, lang } = useI18n()
  const qc = useQueryClient()
  const [editing, setEditing] = useState(false)
  const [showRuns, setShowRuns] = useState(false)
  const refresh = () => qc.invalidateQueries({ queryKey: ['sap'] })
  const test = useMutation({ mutationFn: () => api.post<TestResult>(`/api/sap/connections/${c.id}/test`) })
  const auth = useMutation({ mutationFn: () => api.post<{ ok: boolean; error?: string; tables: Check[] }>(`/api/sap/connections/${c.id}/authcheck`) })
  const run = useMutation({ mutationFn: (full: boolean) => api.post(`/api/sap/connections/${c.id}/run?full=${full}`), onSuccess: () => setTimeout(refresh, 1500) })
  const pause = useMutation({ mutationFn: () => api.post(`/api/sap/connections/${c.id}/pause?paused=${c.schedule.enabled}`), onSuccess: refresh })
  const del = useMutation({ mutationFn: () => api.del(`/api/sap/connections/${c.id}`), onSuccess: refresh })
  const runs = useQuery({ queryKey: ['sap', c.id, 'runs'], queryFn: () => api.get<Run[]>(`/api/sap/connections/${c.id}/runs`), enabled: showRuns })
  if (editing) return <ConnForm initial={c} id={c.id} onDone={() => setEditing(false)} />

  const last = c.last_success
  const secs = (r: Run) => (r.ended ? (new Date(r.ended).getTime() - new Date(r.started).getTime()) / 1000 : null)
  const where = c.kind === 'folder' ? c.params.folder : `${t(`live.kind.${c.kind}`)} · ${c.kind === 'hana' ? `${c.params.hana_host} · ${c.params.schema}` : c.params.ashost} · ${t('live.p.client')} ${c.params.client} · ${c.params.user}`
  return (
    <Card
      title={<span className="flex items-center gap-2"><Plug size={16} aria-hidden />{c.name}</span>}
      actions={<>
        <Button size="sm" onClick={() => setEditing(true)}>{t('live.edit')}</Button>
        <Button size="sm" variant="danger" icon={<Trash2 size={14} aria-hidden />} aria-label={t('live.delete')}
          onClick={() => window.confirm(t('live.confirmDelete', { name: c.name })) && del.mutate()} />
      </>}
    >
      <div className="flex flex-col gap-3" data-testid="conn-card">
        <p className="text-[0.92em] text-muted">{where} · ID {c.id}{c.kind !== 'folder' && !c.has_password && <> · <span className="text-warn">{t('live.noPassword')}</span></>}</p>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" icon={<Plug size={14} aria-hidden />} onClick={() => test.mutate()} disabled={test.isPending}>{t('live.test')}</Button>
          <Button size="sm" icon={<ShieldCheck size={14} aria-hidden />} onClick={() => auth.mutate()} disabled={auth.isPending}>{t('live.authCheck')}</Button>
          <Button size="sm" variant="primary" icon={<RefreshCw size={14} aria-hidden />} onClick={() => run.mutate(false)} disabled={run.isPending}>{t('live.refresh')}</Button>
          <Button size="sm" icon={<RotateCcw size={14} aria-hidden />} onClick={() => run.mutate(true)} disabled={run.isPending}>{t('live.full')}</Button>
          <Button size="sm" icon={c.schedule.enabled ? <Pause size={14} aria-hidden /> : <Play size={14} aria-hidden />} onClick={() => pause.mutate()}>
            {c.schedule.enabled ? t('live.pause') : t('live.resume')}
          </Button>
        </div>
        {test.data && (
          <p className="text-[0.92em]" data-testid="test-result">
            {test.data.ok
              ? <Badge tone="ok">{t('live.testOk', { sys: test.data.system_id ?? '–', rel: test.data.release ?? '–', client: test.data.client ?? '–', tz: test.data.timezone ?? '–' })}</Badge>
              : <Badge tone="bad">{test.data.error}</Badge>}
            {test.data.read_test && <> {test.data.read_test.ok ? <Badge tone="ok">{t('live.readOk', { t: test.data.read_test.table })}</Badge> : <Badge tone="bad">{test.data.read_test.error}</Badge>}</>}
          </p>
        )}
        {auth.data && (
          auth.data.ok
            ? <ul className="flex flex-wrap gap-1.5" data-testid="auth-result">{auth.data.tables.map((x) => <li key={x.template + x.table}><Badge tone={x.ok ? 'ok' : 'bad'}>{x.table}{x.error ? `: ${x.error}` : ''}</Badge></li>)}</ul>
            : <Badge tone="bad">{auth.data.error}</Badge>
        )}

        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-[0.92em]" data-testid="conn-status">
          <dt className="text-muted">{t('live.lastOk')}</dt>
          <dd>{last ? `${fmtDateTime(last.ended ?? last.started, lang)} · ${t(`live.kind.${last.kind}`)} · ${fmtNumber(secs(last), lang, 1)} s` : '–'}</dd>
          <dt className="text-muted">{t('live.next')}</dt>
          <dd>{c.schedule.enabled ? fmtDateTime(c.next_run, lang) : t('live.paused')}</dd>
          {last && Object.keys(last.rows).length > 0 && <>
            <dt className="text-muted">{t('live.rows')}</dt>
            <dd>{Object.entries(last.rows).map(([k, v]) => `${k} ${fmtNumber(v, lang)}`).join(' · ')}</dd>
          </>}
          {last && Object.keys(last.diff).length > 0 && <>
            <dt className="text-muted">{t('live.diff')}</dt>
            <dd>{Object.entries(last.diff).filter(([, d]) => d.before !== d.after).map(([k, d]) => `${k} ${d.before ?? 0} → ${d.after}`).join(' · ') || t('live.noDiff')}</dd>
          </>}
          {c.hwm.length > 0 && <>
            <dt className="text-muted">{t('live.hwm')}</dt>
            <dd>{c.hwm.map((h) => `${h.table} ${h.value} (${h.tz === 'UTC' ? 'UTC' : t('live.systemTime')})`).join(' · ')}</dd>
          </>}
          {c.last_error && <>
            <dt className="text-bad">{t('live.lastError')}</dt>
            <dd className="text-bad" data-testid="last-error">{fmtDateTime(c.last_error.started, lang)} · {c.last_error.error}</dd>
          </>}
        </dl>

        <div>
          <Button size="sm" variant="ghost" onClick={() => setShowRuns(!showRuns)} aria-expanded={showRuns}>{t('live.history')}</Button>
          {showRuns && (runs.data ? (
            <table className="mt-2 w-full text-[0.9em]">
              <thead className="text-left text-muted"><tr><th className="py-1">{t('live.started')}</th><th>{t('live.template')}</th><th>{t('live.kindCol')}</th><th>{t('live.status')}</th><th className="text-right">{t('live.rowsCol')}</th><th className="text-right">s</th></tr></thead>
              <tbody className="divide-y divide-line">
                {runs.data.map((r) => (
                  <tr key={r.id}>
                    <td className="py-1">{fmtDateTime(r.started, lang)}</td><td>{r.template}</td><td>{t(`live.kind.${r.kind}`)}</td>
                    <td>{r.status === 'ok' ? <Badge tone="ok">ok</Badge> : <Badge tone="bad">{r.error ?? t('live.failed')}</Badge>}</td>
                    <td className="text-right">{fmtNumber(Object.values(r.rows).reduce((a, b) => a + b, 0), lang)}</td>
                    <td className="text-right">{fmtNumber(secs(r), lang, 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <Loading />)}
        </div>
      </div>
    </Card>
  )
}
