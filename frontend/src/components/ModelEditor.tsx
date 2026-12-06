import { useMutation, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { ArrowDown, ArrowUp, Plus, Trash2, Wand2 } from 'lucide-react'
import { useId, useState } from 'react'
import { api, type TargetModel } from '../lib/api'
import { useI18n } from '../lib/i18n'
import { useApp } from '../lib/state'
import { Badge, Button, Card, ErrorBox, inputCls } from './ui'

export type Draft = { name: string; steps: { activity: string; optional: boolean; limit: string }[] }

export function draftFrom(m: TargetModel | null | undefined): Draft {
  if (!m) return { name: '', steps: [] }
  const lim = Object.fromEntries(m.tasks.map((t) => [t.label, t.limit]))
  const steps = m.steps ?? m.tasks.map((t) => ({ activity: t.label, optional: t.optional }))
  return { name: m.name, steps: steps.map((s) => ({ ...s, limit: lim[s.activity] === null ? '' : String(lim[s.activity] ?? 1) })) }
}

/** Build the expected sequence step by step. Saved as BPMN, so it can be downloaded and reused. */
export function ModelEditor({ initial, onDone }: { initial: Draft; onDone: () => void }) {
  const { t } = useI18n()
  const { dataset, options } = useApp()
  const qc = useQueryClient()
  const listId = useId()
  const [d, setD] = useState<Draft>(initial)
  const acts = options?.activities ?? []
  const known = new Set(acts)

  const save = useMutation({
    mutationFn: () =>
      api.post(`/api/datasets/${dataset!.id}/model/sequence`, {
        name: d.name.trim() || t('cf.model'),
        steps: d.steps.map((s) => ({ activity: s.activity, optional: s.optional })),
        limits: Object.fromEntries(d.steps.map((s) => [s.activity.trim(), s.limit.trim() === '' ? null : Math.max(1, Number(s.limit) || 1)])),
      }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ['model'] })
      qc.invalidateQueries({ queryKey: ['conformance'] })
      qc.invalidateQueries({ queryKey: ['overview'] })
      qc.invalidateQueries({ queryKey: ['options'] })
      qc.invalidateQueries({ queryKey: ['cases'] })
      onDone()
    },
  })
  const fill = useMutation({
    mutationFn: () => api.get<{ steps: { activity: string; optional: boolean }[]; limits: Record<string, number> }>(`/api/datasets/${dataset!.id}/model/suggest`),
    onSuccess: (r) => setD((x) => ({ ...x, steps: r.steps.map((s) => ({ ...s, limit: String(r.limits[s.activity] ?? 1) })) })),
  })

  const upd = (i: number, patch: Partial<Draft['steps'][number]>) => setD((x) => ({ ...x, steps: x.steps.map((s, j) => (j === i ? { ...s, ...patch } : s)) }))
  const move = (i: number, by: number) =>
    setD((x) => {
      const s = [...x.steps]
      const [it] = s.splice(i, 1)
      s.splice(i + by, 0, it)
      return { ...x, steps: s }
    })

  return (
    <Card title={t('me.title')} actions={<Button size="sm" icon={<Wand2 size={14} />} onClick={() => fill.mutate()} disabled={fill.isPending}>{t('me.fromHappy')}</Button>}>
      <div className="flex flex-col gap-4">
        <p className="text-muted">{t('me.hint')}</p>
        <label className="flex max-w-md flex-col gap-1">
          <span className="font-medium">{t('me.name')}</span>
          <input value={d.name} onChange={(e) => setD({ ...d, name: e.target.value })} className={inputCls} />
        </label>
        <datalist id={listId}>{acts.map((a) => <option key={a} value={a} />)}</datalist>
        <ol className="flex flex-col gap-1.5">
          {d.steps.map((s, i) => (
            <li key={i} className="flex flex-wrap items-center gap-2 rounded-lg border border-line bg-surface-2 p-2">
              <span className="tabular w-6 text-right text-muted">{i + 1}</span>
              <input
                aria-label={t('me.step', { n: i + 1 })}
                list={listId}
                value={s.activity}
                onChange={(e) => upd(i, { activity: e.target.value })}
                className={clsx(inputCls, 'min-w-64 flex-1')}
              />
              {s.activity && !known.has(s.activity) && <Badge tone="warn">{t('me.unknown')}</Badge>}
              <label className="flex items-center gap-1 text-[0.9em]">
                <input type="checkbox" checked={s.optional} onChange={(e) => upd(i, { optional: e.target.checked })} className="accent-[var(--accent)]" />
                {t('me.optional')}
              </label>
              <label className="flex items-center gap-1 text-[0.9em]">
                {t('me.allowed')}
                <input type="number" min={1} value={s.limit} placeholder="∞" onChange={(e) => upd(i, { limit: e.target.value })} className={clsx(inputCls, 'w-16')} />
              </label>
              <span className="ml-auto flex items-center">
                <button disabled={i === 0} onClick={() => move(i, -1)} aria-label={t('me.up')} className="rounded p-1 text-muted hover:bg-surface disabled:opacity-30"><ArrowUp size={15} aria-hidden /></button>
                <button disabled={i === d.steps.length - 1} onClick={() => move(i, 1)} aria-label={t('me.down')} className="rounded p-1 text-muted hover:bg-surface disabled:opacity-30"><ArrowDown size={15} aria-hidden /></button>
                <button onClick={() => setD({ ...d, steps: d.steps.filter((_, j) => j !== i) })} aria-label={t('me.remove')} className="rounded p-1 text-muted hover:bg-surface hover:text-bad"><Trash2 size={15} aria-hidden /></button>
              </span>
            </li>
          ))}
        </ol>
        <div>
          <Button size="sm" icon={<Plus size={14} />} onClick={() => setD({ ...d, steps: [...d.steps, { activity: '', optional: false, limit: '1' }] })}>{t('me.add')}</Button>
        </div>
        {(save.error || fill.error) && <ErrorBox error={save.error ?? fill.error} />}
        <div className="flex items-center gap-3">
          <Button variant="primary" disabled={!d.steps.length || save.isPending} onClick={() => save.mutate()}>{save.isPending ? t('cf.uploading') : t('me.save')}</Button>
          <Button onClick={onDone}>{t('g.cancel')}</Button>
        </div>
      </div>
    </Card>
  )
}
