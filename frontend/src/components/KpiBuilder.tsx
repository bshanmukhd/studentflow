import { useMutation, useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { Plus, Trash2 } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { api, fParam, type Cond, type KpiDef, type KpiValue } from '../lib/api'
import { useI18n } from '../lib/i18n'
import { fmtKpi } from '../lib/kpi'
import { useApp } from '../lib/state'
import { Badge, Button, Card, ErrorBox, Field, inputCls } from './ui'

const BLOCKS = ['has', 'not_has', 'count_ge', 'before', 'not_preceded', 'last_is', 'any_of', 'between_gt', 'attr_in', 'complete', 'incomplete'] as const
type Block = (typeof BLOCKS)[number]
type Row = { kind: Block; negate: boolean; a: string; b: string; n: number; list: string[]; attr: string }

const emptyRow = (acts: string[]): Row => ({ kind: 'has', negate: false, a: acts[0] ?? '', b: acts[1] ?? acts[0] ?? '', n: 2, list: [], attr: '' })

function rowToCond(r: Row): Cond {
  let c: Cond
  switch (r.kind) {
    case 'has':
    case 'not_has':
    case 'last_is':
      c = { [r.kind]: r.a }
      break
    case 'count_ge':
      c = { count_ge: { activity: r.a || null, n: r.n } }
      break
    case 'before':
    case 'not_preceded':
      c = { [r.kind]: { a: r.a, b: r.b } }
      break
    case 'any_of':
      c = { any_of: r.list }
      break
    case 'between_gt':
      c = { between_gt: { from: r.a, to: r.b, seconds: r.n * 3600 } }
      break
    case 'attr_in':
      c = { attr_in: { attr: r.attr, values: r.list } }
      break
    default:
      c = r.kind
  }
  return r.negate ? { not: c } : c
}

function rowsToCond(rows: Row[]): Cond | undefined {
  if (!rows.length) return undefined
  return rows.length === 1 ? rowToCond(rows[0]) : { and: rows.map(rowToCond) }
}

function ActSelect({ value, onChange, acts, allowAny, label }: { value: string; onChange: (v: string) => void; acts: string[]; allowAny?: boolean; label: string }) {
  const { t } = useI18n()
  return (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} className={clsx(inputCls, 'max-w-64')}>
      {allowAny && <option value="">{t('kb.any')}</option>}
      {acts.map((a) => <option key={a} value={a}>{a}</option>)}
    </select>
  )
}

function CondRows({ rows, setRows, acts, attrs }: { rows: Row[]; setRows: (r: Row[]) => void; acts: string[]; attrs: Record<string, string[]> }) {
  const { t } = useI18n()
  const upd = (i: number, patch: Partial<Row>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)))
  return (
    <div className="flex flex-col gap-2">
      {rows.map((r, i) => (
        <div key={i} className="flex flex-wrap items-center gap-2 rounded-lg border border-line bg-surface-2 p-2">
          <label className="flex items-center gap-1 text-[0.9em]">
            <input type="checkbox" checked={r.negate} onChange={(e) => upd(i, { negate: e.target.checked })} className="accent-[var(--accent)]" />
            {t('kb.negate')}
          </label>
          <select aria-label={t('kb.cond')} value={r.kind} onChange={(e) => upd(i, { kind: e.target.value as Block })} className={inputCls}>
            {BLOCKS.map((b) => <option key={b} value={b}>{t(`kb.block.${b}`)}</option>)}
          </select>
          {(r.kind === 'has' || r.kind === 'not_has' || r.kind === 'last_is') && <ActSelect label={t('kb.activity')} value={r.a} onChange={(a) => upd(i, { a })} acts={acts} />}
          {r.kind === 'count_ge' && (
            <>
              <ActSelect label={t('kb.activity')} value={r.a} onChange={(a) => upd(i, { a })} acts={acts} allowAny />
              <input type="number" min={2} value={r.n} onChange={(e) => upd(i, { n: Math.max(2, Number(e.target.value)) })} className={clsx(inputCls, 'w-20')} aria-label={t('kb.times')} />
              <span className="text-muted">{t('kb.times')}</span>
            </>
          )}
          {(r.kind === 'before' || r.kind === 'not_preceded' || r.kind === 'between_gt') && (
            <>
              <span className="text-muted">A</span>
              <ActSelect label="A" value={r.a} onChange={(a) => upd(i, { a })} acts={acts} />
              <span className="text-muted">B</span>
              <ActSelect label="B" value={r.b} onChange={(b) => upd(i, { b })} acts={acts} />
            </>
          )}
          {r.kind === 'between_gt' && (
            <>
              <input type="number" min={0} step={0.5} value={r.n} onChange={(e) => upd(i, { n: Number(e.target.value) })} className={clsx(inputCls, 'w-24')} aria-label={t('kb.hours')} />
              <span className="text-muted">{t('kb.hours')}</span>
            </>
          )}
          {r.kind === 'any_of' && (
            <select multiple aria-label={t('kb.activity')} value={r.list} onChange={(e) => upd(i, { list: Array.from(e.target.selectedOptions).map((o) => o.value) })} className="min-h-24 rounded-lg border border-line bg-surface px-2">
              {acts.map((a) => <option key={a} value={a}>{a}</option>)}
            </select>
          )}
          {r.kind === 'attr_in' && (
            <>
              <select aria-label={t('f.attribute')} value={r.attr} onChange={(e) => upd(i, { attr: e.target.value, list: [] })} className={inputCls}>
                <option value="">—</option>
                {Object.keys(attrs).map((a) => <option key={a} value={a}>{a}</option>)}
              </select>
              {r.attr && (
                <select multiple aria-label={t('kb.values')} value={r.list} onChange={(e) => upd(i, { list: Array.from(e.target.selectedOptions).map((o) => o.value) })} className="min-h-24 rounded-lg border border-line bg-surface px-2">
                  {(attrs[r.attr] ?? []).map((v) => <option key={v} value={v}>{v}</option>)}
                </select>
              )}
            </>
          )}
          <button onClick={() => setRows(rows.filter((_, j) => j !== i))} aria-label={t('kb.remove')} className="ml-auto rounded p-1 text-muted hover:bg-surface hover:text-bad">
            <Trash2 size={15} aria-hidden />
          </button>
        </div>
      ))}
      <div className="flex items-center gap-3">
        <Button size="sm" icon={<Plus size={14} />} onClick={() => setRows([...rows, emptyRow(acts)])}>{t('kb.addCond')}</Button>
        {rows.length > 1 && <span className="text-[0.85em] text-muted">{t('kb.allOf')}</span>}
      </div>
    </div>
  )
}

export function KpiBuilder({ onSaved, onCancel }: { onSaved: (id: string) => void; onCancel: () => void }) {
  const { t, lang } = useI18n()
  const { dataset, options, filters } = useApp()
  const acts = useMemo(() => options?.activities ?? [], [options])
  const [name, setName] = useState('')
  const [type, setType] = useState<KpiDef['type']>('share')
  const [rows, setRows] = useState<Row[]>(() => [emptyRow(acts)])
  const [ofRows, setOfRows] = useState<Row[]>([])
  const [measure, setMeasure] = useState<'throughput' | 'between' | 'events' | 'activity_count'>('between')
  const [from, setFrom] = useState(acts[0] ?? '')
  const [to, setTo] = useState(acts[1] ?? '')
  const [fromOcc, setFromOcc] = useState<'first' | 'last'>('first')
  const [toOcc, setToOcc] = useState<'first' | 'last'>('first')
  const [agg, setAgg] = useState<NonNullable<KpiDef['agg']>>('median')
  const [better, setBetter] = useState<'lower' | 'higher'>('lower')
  const [issue, setIssue] = useState(false)

  useEffect(() => {
    if (!from && acts.length) setFrom(acts[0])
    if (!to && acts.length > 1) setTo(acts[1])
  }, [acts, from, to])

  const def: KpiDef = useMemo(() => {
    const base = { name: name.trim(), type, better, of: rowsToCond(ofRows) }
    if (type === 'share') return { ...base, cond: rowsToCond(rows) ?? 'complete', issue }
    const m =
      measure === 'between' ? { between: { from, to, from_occ: fromOcc, to_occ: toOcc } } : measure === 'activity_count' ? { activity_count: from } : measure
    return { ...base, measure: m, agg }
  }, [name, type, better, ofRows, rows, issue, measure, from, to, fromOcc, toOcc, agg])

  const preview = useQuery({
    queryKey: ['kpi-preview', dataset?.id, def, filters],
    queryFn: () => api.post<KpiValue>(`/api/datasets/${dataset!.id}/kpis/preview`, { kpi: def, f: JSON.parse(fParam(filters) ?? '{}') }),
    enabled: !!dataset,
    retry: false,
  })
  const save = useMutation({
    mutationFn: () => api.post<{ id: string }>(`/api/datasets/${dataset!.id}/kpis`, { kpi: def }),
    onSuccess: (r) => onSaved(r.id),
  })

  return (
    <Card title={t('kb.title')}>
      <div className="flex max-w-4xl flex-col gap-5">
        <Field label={t('kb.name')}>
          <input value={name} onChange={(e) => setName(e.target.value)} className={inputCls} placeholder="e.g. PO changed after GR" />
        </Field>
        <fieldset>
          <legend className="mb-1 text-[0.9em] font-medium">{t('kb.type')}</legend>
          <div role="radiogroup" className="inline-flex rounded-lg border border-line p-0.5">
            {(['share', 'duration', 'count'] as const).map((k) => (
              <button key={k} role="radio" aria-checked={type === k} onClick={() => { setType(k); if (k === 'count') setMeasure('events'); if (k === 'duration' && (measure === 'events' || measure === 'activity_count')) setMeasure('between') }}
                className={clsx('h-8 rounded-md px-3', type === k ? 'bg-accent text-accent-fg' : 'text-muted hover:text-ink')}>
                {t(`kb.type.${k}`)}
              </button>
            ))}
          </div>
        </fieldset>

        {type === 'share' ? (
          <fieldset>
            <legend className="mb-1 text-[0.9em] font-medium">{t('kb.cond')}</legend>
            <CondRows rows={rows} setRows={setRows} acts={acts} attrs={options?.attributes ?? {}} />
          </fieldset>
        ) : (
          <div className="flex flex-col gap-3">
            <Field label={t('kb.measure')}>
              <select value={measure} onChange={(e) => setMeasure(e.target.value as typeof measure)} className={clsx(inputCls, 'max-w-sm')}>
                {(type === 'duration' ? ['between', 'throughput'] : ['events', 'activity_count']).map((m) => (
                  <option key={m} value={m}>{t(`kb.measure.${m}`)}</option>
                ))}
              </select>
            </Field>
            {(measure === 'between' || measure === 'activity_count') && (
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-muted">{measure === 'between' ? t('kb.from') : t('kb.activity')}</span>
                <ActSelect label={t('kb.from')} value={from} onChange={setFrom} acts={acts} />
                {measure === 'between' && (
                  <>
                    <select aria-label={t('kb.from')} value={fromOcc} onChange={(e) => setFromOcc(e.target.value as 'first' | 'last')} className={inputCls}>
                      <option value="first">{t('kb.first')}</option><option value="last">{t('kb.last')}</option>
                    </select>
                    <span className="text-muted">{t('kb.to')}</span>
                    <ActSelect label={t('kb.to')} value={to} onChange={setTo} acts={acts} />
                    <select aria-label={t('kb.to')} value={toOcc} onChange={(e) => setToOcc(e.target.value as 'first' | 'last')} className={inputCls}>
                      <option value="first">{t('kb.first')}</option><option value="last">{t('kb.last')}</option>
                    </select>
                  </>
                )}
              </div>
            )}
            <Field label={t('kb.agg')}>
              <select value={agg} onChange={(e) => setAgg(e.target.value as typeof agg)} className={clsx(inputCls, 'max-w-xs')}>
                {(['median', 'mean', 'p90', 'min', 'max'] as const).map((a) => <option key={a} value={a}>{t(`kb.agg.${a}`)}</option>)}
              </select>
            </Field>
          </div>
        )}

        <fieldset>
          <legend className="mb-1 text-[0.9em] font-medium">{t('kb.of')}</legend>
          <CondRows rows={ofRows} setRows={setOfRows} acts={acts} attrs={options?.attributes ?? {}} />
        </fieldset>

        <div className="flex flex-wrap items-center gap-5">
          <label className="flex items-center gap-2">
            {t('kb.better')}
            <select value={better} onChange={(e) => setBetter(e.target.value as 'lower' | 'higher')} className={inputCls}>
              <option value="lower">{t('kb.better.lower')}</option><option value="higher">{t('kb.better.higher')}</option>
            </select>
          </label>
          {type === 'share' && (
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={issue} onChange={(e) => setIssue(e.target.checked)} className="accent-[var(--accent)]" />
              {t('kb.issue')}
            </label>
          )}
        </div>

        <div className="rounded-lg border border-line bg-surface-2 p-3" aria-live="polite">
          <div className="text-[0.85em] text-muted">{t('kb.preview')}</div>
          {preview.error ? (
            <ErrorBox error={preview.error} />
          ) : (
            <div className="flex items-baseline gap-3">
              <span className="tabular text-2xl font-semibold" data-testid="kpi-preview">{fmtKpi(def, preview.data?.value, lang)}</span>
              {preview.data && (
                <span className="text-muted">
                  {type === 'share' ? t('kpi.basis', { num: preview.data.numerator, n: preview.data.n }) : t('kpi.basisDur', { n: preview.data.n })}
                </span>
              )}
            </div>
          )}
        </div>

        <div className="flex items-center gap-3">
          <Button variant="primary" disabled={!name.trim() || save.isPending || !!preview.error} onClick={() => save.mutate()}>{t('kb.save')}</Button>
          <Button onClick={onCancel}>{t('g.cancel')}</Button>
          {!name.trim() && <Badge tone="info">{t('kb.needName')}</Badge>}
          {save.error && <ErrorBox error={save.error} />}
        </div>
      </div>
    </Card>
  )
}
