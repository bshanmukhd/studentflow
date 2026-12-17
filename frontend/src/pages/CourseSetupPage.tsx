import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Check, Plus, Trash2, Upload } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Missing } from '../components/RunPanels'
import { Button, Card, ErrorBox, Field, Loading, inputCls } from '../components/ui'
import { api } from '../lib/api'
import { RUNS, useCourseSource, useCt, useOverview, type RunId } from '../lib/course'
import { SourcePicker } from './CoursePage'

type GroupCfg = { id: string; name: string; user_pattern: string; runs: Record<RunId, { material_pattern: string | null }>; roster: string[] }
type Cfg = { stuck_days: number; groups: GroupCfg[] }

export function CourseSetupPage() {
  const ct = useCt()
  const qc = useQueryClient()
  const cs = useCourseSource()
  const ov = useOverview(cs.source)
  const cfg = useQuery({ queryKey: ['course-config'], queryFn: () => api.get<Cfg>('/api/course/config') })
  const [draft, setDraft] = useState<Cfg | null>(null)
  useEffect(() => { if (cfg.data) setDraft(structuredClone(cfg.data)) }, [cfg.data])
  const done = (c: Cfg) => {
    qc.setQueryData(['course-config'], c)
    qc.invalidateQueries({ queryKey: ['course'] })
  }
  const save = useMutation({ mutationFn: (c: Cfg) => api.put<Cfg>('/api/course/config', c), onSuccess: done })
  const confirm = useMutation({
    mutationFn: (b: { group: string; run: RunId; prefix: string }) => api.post<Cfg>('/api/course/confirm', b),
    onSuccess: done,
  })

  if (cfg.isLoading || !draft) return cfg.error ? <ErrorBox error={cfg.error} /> : <Loading />
  const set = (fn: (c: Cfg) => void) => setDraft((d) => { const c = structuredClone(d!); fn(c); return c })
  const disc = ov.data?.discovery
  const dirty = JSON.stringify(draft) !== JSON.stringify(cfg.data)

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <Link to="/course" className="inline-flex items-center gap-1 text-muted hover:text-ink"><ArrowLeft size={16} aria-hidden />{ct('back')}</Link>
        <h1 className="text-[1.4em] font-semibold">{ct('setup')}</h1>
        <div className="ml-auto"><SourcePicker cs={cs} /></div>
      </div>

      {!!ov.data?.missing_tables.length && (
        <Card title={ct('p.tables')} bodyClass="pb-4"><Missing tables={ov.data.missing_tables} /></Card>
      )}

      {disc && (
        <Card title={ct('unassigned')}>
          {!disc.unknown_users.length && !disc.mismatches.length && !disc.unassigned_sales_orders.length ? (
            <p className="text-muted">{ct('u.nothing')}</p>
          ) : (
            <div className="grid gap-4 md:grid-cols-3">
              <section>
                <h3 className="mb-1 font-medium">{ct('u.users')}</h3>
                {disc.unknown_users.length ? (
                  <ul className="flex flex-col gap-1">
                    {disc.unknown_users.map((u) => (
                      <li key={u.prefix} className="flex items-center gap-2">
                        <span className="font-mono">{u.prefix}</span>
                        <span className="text-muted">{u.users} · {u.examples.join(', ')}</span>
                        <button className="ml-auto text-[0.9em] text-accent hover:underline" onClick={() => set((c) => {
                          const id = u.prefix.replace(/-$/, '').toLowerCase().replace(/[^a-z0-9_]/g, '_')
                          if (!c.groups.some((g) => g.id === id))
                            c.groups.push({ id, name: u.prefix.replace(/-$/, ''), user_pattern: `^${u.prefix}(?P<sid>[A-Z0-9]{2})$`, runs: { tutorial: { material_pattern: null }, project: { material_pattern: null } }, roster: [] })
                        })}>{ct('u.addGroup')}</button>
                      </li>
                    ))}
                  </ul>
                ) : <p className="text-muted">–</p>}
              </section>
              <section>
                <h3 className="mb-1 font-medium">{ct('u.mismatch')}</h3>
                {disc.mismatches.length ? (
                  <ul>{disc.mismatches.map((m) => (
                    <li key={m.sales_order}><Link className="text-accent hover:underline" to={`/course/student/${m.user}?run=${m.run}`}>{m.user}</Link> · {m.material} · SO {m.sales_order}</li>
                  ))}</ul>
                ) : <p className="text-muted">–</p>}
              </section>
              <section>
                <h3 className="mb-1 font-medium">{ct('u.sos')}</h3>
                {disc.unassigned_sales_orders.length ? (
                  <ul className="max-h-40 overflow-auto">{disc.unassigned_sales_orders.map((s) => (
                    <li key={s.sales_order}>{s.user} · {s.material ?? '–'} · SO {s.sales_order}</li>
                  ))}</ul>
                ) : <p className="text-muted">–</p>}
              </section>
            </div>
          )}
        </Card>
      )}

      {disc && (
        <Card title={ct('discovered')}>
          <p className="mb-3 text-[0.9em] text-muted">{ct('discoveredHint')}</p>
          <div className="flex flex-col gap-5">
            {disc.groups.map((g) => (
              <section key={g.id}>
                <h3 className="mb-1 font-medium">{g.name}</h3>
                {!g.prefixes.length ? <p className="text-muted">{ct('d.none')}</p> : (
                  <table className="w-full text-[0.92em]">
                    <thead className="text-left text-muted">
                      <tr>
                        <th className="py-1 font-medium">{ct('d.prefix')}</th><th className="font-medium">{ct('d.materials')}</th><th className="font-medium">{ct('d.users')}</th>
                        <th className="font-medium">{ct('d.sos')}</th><th className="font-medium">{ct('d.examples')}</th><th className="font-medium">{ct('d.assigned')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {g.prefixes.map((p) => (
                        <tr key={p.prefix} className="border-t border-line">
                          <td className="py-1.5 font-mono">{p.prefix}</td>
                          <td className="tabular-nums">{p.materials}</td><td className="tabular-nums">{p.users}</td><td className="tabular-nums">{p.sales_orders}</td>
                          <td className="text-muted">{p.examples.join(', ')}</td>
                          <td>
                            {p.run ? (
                              <span className="inline-flex items-center gap-1 text-ok"><Check size={14} aria-hidden />{ct(`run.${p.run}`)}</span>
                            ) : (
                              <span className="flex flex-wrap gap-1">
                                {g.open_runs.map((r) => (
                                  <Button key={r} size="sm" variant={p.suggested === r ? 'primary' : 'secondary'} disabled={confirm.isPending}
                                    onClick={() => confirm.mutate({ group: g.id, run: r, prefix: p.prefix })}>
                                    {ct('d.confirmAs', { run: ct(`run.${r}`) })}{p.suggested === r ? ` (${ct('d.suggested')})` : ''}
                                  </Button>
                                ))}
                                {!g.open_runs.length && <span className="text-muted">–</span>}
                              </span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </section>
            ))}
          </div>
          {confirm.error && <ErrorBox error={confirm.error} />}
        </Card>
      )}

      <Card
        title={ct('groups')}
        actions={
          <Button size="sm" icon={<Plus size={14} />} onClick={() => set((c) => c.groups.push({ id: `group${c.groups.length + 1}`, name: '', user_pattern: '^NEW-(?P<sid>[A-Z0-9]{2})$', runs: { tutorial: { material_pattern: null }, project: { material_pattern: null } }, roster: [] }))}>
            {ct('addGroup')}
          </Button>
        }
      >
        <div className="flex flex-col gap-5">
          <Field label={ct('stuckDays')}>
            <input type="number" min={1} className={`${inputCls} w-24`} value={draft.stuck_days} onChange={(e) => set((c) => { c.stuck_days = Number(e.target.value) || 7 })} />
          </Field>
          {draft.groups.map((g, i) => (
            <fieldset key={i} className="grid gap-3 rounded-xl border border-line p-4 md:grid-cols-2">
              <legend className="px-1 font-medium">{g.name || g.id}</legend>
              <Field label={ct('g.id')}><input className={inputCls} value={g.id} onChange={(e) => set((c) => { c.groups[i].id = e.target.value })} /></Field>
              <Field label={ct('g.name')}><input className={inputCls} value={g.name} onChange={(e) => set((c) => { c.groups[i].name = e.target.value })} /></Field>
              <div className="md:col-span-2">
                <Field label={ct('g.user')} hint={ct('g.userHint')}>
                  <input className={`${inputCls} w-full font-mono`} value={g.user_pattern} onChange={(e) => set((c) => { c.groups[i].user_pattern = e.target.value })} />
                </Field>
              </div>
              {RUNS.map((r) => (
                <Field key={r} label={ct('g.run', { run: ct(`run.${r}`) })} hint={ct('g.runHint')}>
                  <input className={`${inputCls} w-full font-mono`} value={g.runs[r].material_pattern ?? ''} onChange={(e) => set((c) => { c.groups[i].runs[r].material_pattern = e.target.value || null })} />
                </Field>
              ))}
              <div className="md:col-span-2">
                <Field label={ct('g.roster')} hint={ct('g.rosterHint')}>
                  <textarea rows={3} className="w-full rounded-lg border border-line bg-surface p-2.5 font-mono text-[0.9em]" value={g.roster.join('\n')}
                    onChange={(e) => set((c) => { c.groups[i].roster = e.target.value.split('\n') })} />
                </Field>
                <div className="mt-2 flex items-center gap-3">
                  <label className="inline-flex cursor-pointer items-center gap-1.5 text-[0.9em] text-accent hover:underline">
                    <Upload size={14} aria-hidden />{ct('g.upload')}
                    <input type="file" accept=".csv,.txt" className="sr-only" onChange={async (e) => {
                      const f = e.target.files?.[0]
                      if (f) { const text = await f.text(); set((c) => { c.groups[i].roster = text.split(/\r?\n/).filter(Boolean) }) }
                    }} />
                  </label>
                  <button className="ml-auto inline-flex items-center gap-1 text-[0.9em] text-bad hover:underline" onClick={() => set((c) => { c.groups.splice(i, 1) })}>
                    <Trash2 size={14} aria-hidden />{ct('remove')}
                  </button>
                </div>
              </div>
            </fieldset>
          ))}
          <div className="flex items-center gap-3">
            <Button variant="primary" disabled={!dirty || save.isPending} onClick={() => save.mutate({ ...draft, groups: draft.groups.map((g) => ({ ...g, roster: g.roster.filter((x) => x.trim()) })) })}>
              {ct('save')}
            </Button>
            {save.isSuccess && !dirty && <span className="text-ok">{ct('saved')}</span>}
          </div>
          {save.error && <ErrorBox error={save.error} />}
        </div>
      </Card>
    </div>
  )
}
