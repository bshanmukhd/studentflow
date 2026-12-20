import { useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { ClipboardCopy, X } from 'lucide-react'
import { useMemo, useState } from 'react'
import { api, fParam, type Dfg, type EventRow } from '../lib/api'
import { fmtTs, useCt, type Attempt, type MapDoc, type MissingTable, type Step } from '../lib/course'
import { fmtQty } from '../lib/format'
import { useI18n } from '../lib/i18n'
import { ErrorBox, Loading } from './ui'
import { ProcessGraph, type MapMode, type Selection as MapSel } from './ProcessGraph'
import { Missing, type Selection } from './RunPanels'

const NEEDS: Record<string, string[]> = { mrp: ['EBKN'], pr: ['EBKN'], po: ['EKKN'], gr_po: ['MATDOC'], gi_prod: ['MATDOC'], gr_prod: ['MATDOC'],
  pgi: ['MATDOC'], prod: ['AFKO', 'AFVC', 'JEST'], confirm: ['AFRU'] }
const strip = (n: string) => n.split('/').map((p) => p.replace(/^0+(?=\d)/, '')).join('/')
type Found = { step: string; doc: MapDoc }

/** Does this document stand behind an event? Event numbers: PO header, order/operation, material document/year. */
function matches(d: MapDoc, number: string) {
  const n = d.kind === 'confirm' ? `${d.number}/${d.item}` : d.number
  return n === number || n.startsWith(`${number}/`) || strip(n) === strip(number)
}

type Props = { att: Attempt; steps: Step[]; dataset: string | null; missing: MissingTable[]; material: string | null; sel: Selection; onSelect: (s: Selection) => void }

/** The event-log process map (as on the Process map page), filtered to this sales order's case. */
export function OrderMap({ att, steps, dataset, missing, material, sel, onSelect }: Props) {
  const ct = useCt()
  const { t } = useI18n()
  const [mode, setMode] = useState<MapMode>('frequency')
  const [happyOn, setHappyOn] = useState(false)
  const [pick, setPick] = useState<MapSel>(null)
  const f = fParam({ attrs: { sales_order: [att.sales_order] }, instructor: 'include' })
  const dfg = useQuery({ queryKey: ['order-dfg', dataset, att.sales_order], enabled: !!dataset,
    queryFn: () => api.get<Dfg>(`/api/datasets/${dataset}/dfg`, { f, act_pct: 1 }) })
  const events = useQuery({ queryKey: ['order-events', dataset, att.sales_order], enabled: !!dataset,
    queryFn: async () => {
      const c = await api.get<{ rows: { case_id: string }[] }>(`/api/datasets/${dataset}/cases`, { f, size: 5 })
      const id = c.rows[0]?.case_id
      return id ? (await api.get<{ events: EventRow[] }>(`/api/datasets/${dataset}/cases/${encodeURIComponent(id)}`)).events : []
    } })

  const all: Found[] = useMemo(() => Object.entries(att.map.docs).flatMap(([step, ds]) => (ds ?? []).map((doc) => ({ step, doc }))), [att])
  // activity -> its documents (by the events' document numbers)
  const byActivity = useMemo(() => {
    const m = new Map<string, Found[]>()
    for (const e of events.data ?? []) {
      const num = e.document_number == null ? null : String(e.document_number)
      const hit = num ? all.filter((x) => matches(x.doc, num) && !(m.get(e.activity) ?? []).includes(x)) : []
      m.set(e.activity, [...(m.get(e.activity) ?? []), ...hit])
    }
    return m
  }, [events.data, all])
  const highlight = useMemo(() => (material ? new Set([...byActivity].filter(([, fs]) => fs.some((x) => x.doc.material === material)).map(([a]) => a)) : null), [material, byActivity])
  const activity = pick?.kind === 'node' ? pick.id : null

  return (
    <section className="rounded-xl border border-line bg-surface shadow-[0_1px_2px_rgba(0,0,0,0.04)]">
      <header className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line px-4 py-3">
        <div className="mr-auto">
          <h2 className="text-[0.95em] font-semibold">{ct('map.title', { so: strip(att.sales_order) })}</h2>
          <p className="text-[0.85em] text-muted">{ct('map.hint')}</p>
        </div>
        <div role="radiogroup" aria-label={t('map.mode')} className="inline-flex rounded-lg border border-line bg-surface p-0.5 text-[0.9em]">
          {(['frequency', 'performance'] as const).map((m) => (
            <button key={m} role="radio" aria-checked={mode === m} onClick={() => setMode(m)}
              className={clsx('h-7 rounded-md px-2.5', mode === m ? 'bg-accent text-accent-fg' : 'text-muted hover:text-ink')}>{t(`map.${m}`)}</button>
          ))}
        </div>
        <label className="flex items-center gap-2 text-[0.9em]">
          <input type="checkbox" checked={happyOn} onChange={(e) => setHappyOn(e.target.checked)} className="accent-[var(--accent)]" />{t('map.happy')}
        </label>
      </header>
      <div className="h-[34rem]">
        {!dataset && <p className="p-4 text-muted">{ct('map.noLog')}</p>}
        {dfg.isLoading && <Loading />}
        {dfg.error && <ErrorBox error={dfg.error} onRetry={() => dfg.refetch()} />}
        {dfg.data && !dfg.data.nodes.length && <p className="p-4 text-muted">{ct('map.noCase')}</p>}
        {dfg.data && dfg.data.nodes.length > 0 && (
          <ProcessGraph dfg={dfg.data} mode={mode} pathPct={1} happyOn={happyOn} selection={pick} onSelect={setPick} highlight={highlight} />
        )}
      </div>
      {activity && (
        <Docs key={activity} title={activity} found={byActivity.get(activity) ?? []} tcodes={att.map.tcode} steps={steps}
          missing={missing} material={material} sel={sel} onSelect={onSelect} close={() => setPick(null)} />
      )}
    </section>
  )
}

function Docs({ title, found, tcodes, steps, missing, material, sel, onSelect, close }: {
  title: string; found: Found[]; tcodes: Record<string, string>; steps: Step[]; missing: MissingTable[]; material: string | null
  sel: Selection; onSelect: (s: Selection) => void; close: () => void
}) {
  const ct = useCt()
  const kinds = [...new Set(found.map((x) => x.doc.kind))]
  const stepIds = [...new Set(found.map((x) => x.step))]
  const empty = /requisition/i.test(title) ? ct('map.empty.pr') : ct('map.emptyAct', { a: title })
  return (
    <div className="border-t border-line" aria-live="polite">
      <div className="flex items-center gap-2 px-4 py-2">
        <h3 className="font-semibold">{title}</h3>
        {stepIds.map((s) => <code key={s} className="rounded bg-surface-2 px-1 text-[0.85em]">{steps.find((x) => x.id === s)?.tcode}</code>)}
        <button onClick={close} className="ml-auto rounded p-1 hover:bg-surface-2" aria-label={ct('map.close')}><X size={16} aria-hidden /></button>
      </div>
      <Missing tables={missing.filter((m) => stepIds.some((s) => (NEEDS[s] ?? []).includes(m.table)))} />
      {!found.length && <p className="px-4 pb-3 text-[0.92em] text-muted">{empty}</p>}
      <div className="max-h-80 overflow-auto pb-2">
        {kinds.map((k) => (
          <section key={k}>
            <h4 className="px-4 pt-1 text-[0.85em] font-semibold text-muted">{ct(`k.${k}`)} · {found.filter((x) => x.doc.kind === k).length}</h4>
            <ul>{found.filter((x) => x.doc.kind === k).map(({ step, doc: d }, i) => (
              <DocRow key={`${d.number}:${d.id ?? d.counter ?? i}`} d={d} step={step} tcode={tcodes[step]} material={material} sel={sel} onSelect={onSelect} />
            ))}</ul>
          </section>
        ))}
      </div>
    </div>
  )
}

function selectionOf(d: MapDoc, step: string): NonNullable<Selection> {
  const head = d.number.split('/')[0]
  if (d.kind === 'movement') return { key: d.id!, event: d.id!, step }
  if (d.kind === 'confirm') return { key: `c:${d.number}/${d.item}/${d.counter}`, event: `${d.number}/${d.item}`, step, material: d.material }
  return { key: `${d.kind}:${d.number}`, event: d.number, step, doc: ['po', 'prod', 'delivery'].includes(d.kind) ? head : null, material: d.material }
}

function DocRow({ d, step, tcode, material, sel, onSelect }: { d: MapDoc; step: string; tcode: string; material: string | null; sel: Selection; onSelect: (s: Selection) => void }) {
  const ct = useCt()
  const { lang } = useI18n()
  const me = selectionOf(d, step)
  const on = sel?.key === me.key
  const qty = d.qty != null ? `${fmtQty(d.qty, lang)} ${d.unit ?? ''}`.trim() : null
  const gone = d.state === 'reversed' || d.state === 'cancelled'
  const tags: [string, string][] = []
  if (d.match === 'material') tags.push([ct('map.byMaterial'), 'bg-warn-soft text-warn'])
  if (d.kind === 'pr') tags.push(d.po ? [ct('d.converted', { d: strip(d.po) }), 'bg-ok-soft text-ok'] : [ct('d.notConverted'), 'bg-warn-soft text-warn'])
  if (d.by_mrp) tags.push([ct('d.byMrp'), 'bg-surface-2 text-muted'])
  if (d.gr) tags.push([ct(`gr.${d.gr}`), d.gr === 'received' ? 'bg-ok-soft text-ok' : 'bg-warn-soft text-warn'])
  if (d.kind === 'confirm') tags.push([ct(d.final ? 'd.final' : 'd.partial'), 'bg-surface-2 text-muted'])
  if (d.state && !['posted'].includes(d.state)) tags.push([ct(d.kind === 'movement' ? `m.${d.state}` : `d.${d.state}`), 'bg-warn-soft text-warn'])
  const detail = [
    d.kind === 'confirm' && ct('d.op', { v: d.item ?? '' }),
    d.kind === 'movement' && d.type && d.label && `${d.type} – ${d.label[lang]}`,
    d.kind === 'billing' && d.type,
    d.kind === 'prod' ? (d.qty != null && ct('d.planned', { p: fmtQty(d.qty, lang), d: fmtQty(d.delivered ?? 0, lang), u: d.unit ?? '' })) : qty,
    d.vendor && ct('d.vendor', { v: strip(d.vendor) }),
    d.net != null && ct('d.net', { v: fmtQty(d.net, lang) }),
    d.kind === 'prod' && d.status?.join(' '),
    d.kind === 'prod' && d.ops_total != null && ct('p.opsOf', { done: d.ops_done ?? 0, total: d.ops_total }),
  ].filter(Boolean)
  return (
    <li className={clsx('flex items-start gap-2 px-4 py-1.5 text-[0.88em]', on ? 'bg-accent-soft' : material && d.material === material && 'bg-surface-2')}>
      <button aria-pressed={on} onClick={() => onSelect(on ? null : me)} className="min-w-0 flex-1 text-left">
        <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
          <span className={clsx('font-mono font-semibold', gone && 'line-through')}>{strip(d.number)}</span>
          {tags.map(([t, cls]) => <span key={t} className={clsx('rounded px-1.5 text-[0.85em]', cls)} title={t === ct('map.byMaterial') ? ct('map.byMaterialTip') : undefined}>{t}</span>)}
        </span>
        <span className="block"><span className="font-mono">{d.material ?? '–'}</span>{detail.length > 0 && ` · ${detail.join(' · ')}`}</span>
        <span className="block text-muted">{ct('d.created', { t: fmtTs(d.ts, lang), u: d.user ?? '–' })}</span>
      </button>
      <Copy text={strip(d.number.split('/')[0])} tcode={tcode} />
    </li>
  )
}

function Copy({ text, tcode }: { text: string; tcode: string }) {
  const ct = useCt()
  const [done, setDone] = useState(false)
  return (
    <span className="flex shrink-0 items-center gap-1">
      <code className="rounded bg-surface-2 px-1 text-[0.85em]" title={ct('map.show', { t: tcode })}>{tcode}</code>
      <button onClick={() => { void navigator.clipboard?.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500) }}
        className="rounded p-1 hover:bg-surface-2" aria-label={ct('map.copy', { d: text })} title={done ? ct('map.copied') : ct('map.copy', { d: text })}>
        <ClipboardCopy size={14} className={done ? 'text-ok' : undefined} aria-hidden />
      </button>
    </span>
  )
}
