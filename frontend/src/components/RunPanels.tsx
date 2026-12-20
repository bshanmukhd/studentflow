import clsx from 'clsx'
import { AlertTriangle, Ban, CheckCircle2, ChevronDown, CircleDashed, CircleHelp, CircleSlash, Package, Undo2, X, type LucideIcon } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { fmtTs, useCt, type Attempt, type MissingTable, type Movement, type Operation, type Ref } from '../lib/course'
import { fmtQty } from '../lib/format'
import { useI18n } from '../lib/i18n'

/** What was clicked: `event` is a timeline entry (movement id or order/operation), `step` a checklist step,
 * `doc` a document number other panels refer to (purchase order, production order, delivery). */
export type Selection = { key: string; event: string | null; step: string | null; doc?: string | null; material?: string | null } | null

const MOVE: Record<Movement['state'], { icon: LucideIcon; cls: string }> = {
  posted: { icon: CheckCircle2, cls: 'text-ok' },
  initial: { icon: Package, cls: 'text-muted' },
  reversed: { icon: Ban, cls: 'text-muted' },
  reversal: { icon: Undo2, cls: 'text-warn' },
  missing: { icon: CircleSlash, cls: 'text-muted' },
}
const OP: Record<Operation['state'], { icon: LucideIcon; cls: string }> = {
  confirmed: { icon: CheckCircle2, cls: 'text-ok' },
  partial: { icon: CircleDashed, cls: 'text-accent' },
  open: { icon: CircleSlash, cls: 'text-muted' },
  reversed: { icon: Undo2, cls: 'text-bad' },
  unknown: { icon: CircleHelp, cls: 'text-muted' },
}

type Pick = { material: string | null; setMaterial: (m: string | null) => void }

export function RunPanels({ att, missing, sel, onSelect, material, setMaterial }: { att: Attempt; missing: MissingTable[]; sel: Selection; onSelect: (s: Selection) => void } & Pick) {
  return (
    <>
      <Movements att={att} missing={missing} material={material} clear={() => setMaterial(null)} sel={sel} onSelect={onSelect} />
      <Operations att={att} missing={missing} material={material} clear={() => setMaterial(null)} sel={sel} onSelect={onSelect} />
    </>
  )
}

/** The sales order's BOM; picking a material filters the panels and highlights the process map. */
export function Bom({ att, material, setMaterial, sel }: { att: Attempt; sel: Selection } & Pick) {
  const ct = useCt()
  return (
      <Section title={ct('materials')} count={String(att.tree.length)}>
        <div className="p-4">
          {!att.bom_known && <p className="mb-2 text-[0.9em] text-warn">{ct('noBom', { m: att.material })}</p>}
          <p className="mb-2 text-[0.85em] text-muted">{ct('p.pick')}</p>
          <ul className="text-[0.92em]">
            {att.tree.map((n) => (
              <li key={n.material} style={{ paddingLeft: `${n.level * 1.1}rem` }}>
                <button aria-pressed={material === n.material} onClick={() => setMaterial(material === n.material ? null : n.material)}
                  className={clsx('w-full rounded px-1 py-0.5 text-left hover:bg-surface-2', material === n.material ? 'bg-accent-soft' : sel?.material === n.material && 'outline outline-2 -outline-offset-2 outline-accent')}>
                  <span className="font-mono">{n.material}</span> <span className="text-muted">· {ct(`role.${n.role}`)}{n.text ? ` · ${n.text}` : ''}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      </Section>
  )
}

type PanelProps = { att: Attempt; missing: MissingTable[]; material: string | null; clear: () => void; sel: Selection; onSelect: (s: Selection) => void }

function Movements({ att, missing, material, clear, sel, onSelect }: PanelProps) {
  const ct = useCt()
  const { lang } = useI18n()
  const [type, setType] = useState<string | null>(null)
  const m = att.movements
  const all = (m?.items ?? []).filter((r) => !material || r.material === material)
  const types = [...new Set(all.map((r) => r.type))].sort()
  const shown = all.filter((r) => !type || !types.includes(type) || r.type === type)
  const first = m?.items.find((r) => r.state === 'missing')
  const groups = new Map<string, Movement[]>()
  for (const r of shown) {
    const k = `${r.ref.kind}:${r.ref.number ?? ''}`
    groups.set(k, [...(groups.get(k) ?? []), r])
  }
  return (
    <Section title={ct('p.moves')} count={m ? `${m.done}/${m.total}` : '–'}>
      <Missing tables={missing.filter((x) => x.table === 'MATDOC')} />
      {m && (
        <>
          {!m.items.some((r) => r.state !== 'missing') && (
            <p className="px-4 pt-3 text-[0.92em]">
              {first ? ct(first.ref.number ? 'p.noMoves' : 'p.noMovesDoc', { what: first.label[lang], doc: first.ref.number ?? '', m: first.material ?? '', t: first.type, tcode: first.tcode ?? '' }) : ct('p.noMovesAtAll')}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-1.5 px-4 pt-3">
            {material && <MaterialChip material={material} clear={clear} />}
            {types.length > 1 && types.map((x) => (
              <button key={x} aria-pressed={type === x} onClick={() => setType(type === x ? null : x)}
                className={clsx('h-7 rounded-full border px-2.5 text-[0.85em] tabular-nums', type === x ? 'border-accent bg-accent-soft font-medium text-accent' : 'border-line text-muted hover:text-ink')}>
                {x} <span className="opacity-70">({all.filter((r) => r.type === x).length})</span>
              </button>
            ))}
          </div>
          <div className="max-h-[30rem] overflow-auto py-2">
            {!shown.length && material && <p className="px-4 py-2 text-[0.92em] text-muted">{ct('p.noneFor', { m: material })}</p>}
            {[...groups].map(([k, rows]) => (
              <section key={k} className="py-1">
                <h3 className="px-4 py-1 text-[0.88em] font-semibold">{refName(ct, rows[0].ref)}</h3>
                <ul>{rows.map((r, i) => <MovementRow key={r.id ?? `missing${i}`} r={r} k={r.id ?? `${k}:${r.type}:${r.material}:${r.ref.item}`} sel={sel} onSelect={onSelect} />)}</ul>
              </section>
            ))}
          </div>
        </>
      )}
    </Section>
  )
}

function MovementRow({ r, k, sel, onSelect }: { r: Movement; k: string; sel: Selection; onSelect: (s: Selection) => void }) {
  const ct = useCt()
  const { lang } = useI18n()
  const { icon: Icon, cls } = MOVE[r.state]
  const on = sel?.key === k || (!!sel?.doc && r.ref.number === sel.doc)
  const gone = r.state === 'reversed' || r.state === 'reversal'
  return (
    <li>
      <button aria-pressed={on} onClick={() => onSelect(on ? null : { key: k, event: r.id ?? null, step: r.step })}
        className={clsx('flex w-full gap-2 px-4 py-1.5 text-left text-[0.88em] hover:bg-surface-2', on && 'bg-accent-soft', r.state === 'missing' && 'text-muted')}>
        <Icon size={16} className={clsx('mt-0.5 shrink-0', cls)} aria-hidden />
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-x-2">
            <span className={clsx('font-medium', gone && 'line-through')}>{r.type} – {r.label[lang]}</span>
            {r.state !== 'posted' && <Tag cls={r.state === 'reversal' ? 'bg-warn-soft text-warn' : 'bg-surface-2 text-muted'}>{ct(`m.${r.state}`)}</Tag>}
            {r.duplicate && <Tag cls="bg-warn-soft text-warn"><AlertTriangle size={12} aria-hidden />{ct('m.duplicate')}</Tag>}
          </span>
          <span className={clsx('block', gone && 'line-through')}>
            <span className="font-mono">{r.material ?? '–'}</span>{r.qty != null && ` · ${fmtQty(r.qty, lang)} ${r.unit ?? ''}`}{r.sloc && ` · ${ct('p.sloc')} ${r.sloc}`}{r.ref.item && ` · ${ct('p.item')} ${Number(r.ref.item)}`}
          </span>
          {r.state === 'missing' ? <span className="block">{ct('fixWith')} <code className="rounded bg-surface-2 px-1">{r.tcode}</code></span> : (
            <span className="block text-muted">
              {fmtTs(r.ts, lang)}{r.posted && r.ts && r.posted.slice(0, 10) !== r.ts.slice(0, 10) && ` (${ct('p.posted', { d: fmtDay(r.posted, lang) })})`} · {r.document} · {r.user}
              {r.pair && ` · ${ct(r.state === 'reversal' ? 'm.reverses' : 'm.reversedBy', { d: r.pair.split('/').slice(0, 2).join('/') })}`}
            </span>
          )}
        </span>
      </button>
    </li>
  )
}

function Operations({ att, missing, material, clear, sel, onSelect }: PanelProps) {
  const ct = useCt()
  const { lang } = useI18n()
  const o = att.operations
  const orders = o.orders.filter((x) => !material || x.material === material)
  return (
    <Section title={ct('p.ops')} count={o.total === null ? '–' : `${o.done}/${o.total} ${ct('op.confirmed').toLowerCase()}`}>
      <Missing tables={missing.filter((x) => ['AFKO', 'AFVC', 'CRHD', 'AFRU', 'JEST'].includes(x.table))} />
      {material && <div className="px-4 pt-3"><MaterialChip material={material} clear={clear} /></div>}
      <div className="max-h-[30rem] overflow-auto py-2">
        {!orders.length && <p className="px-4 py-2 text-[0.92em] text-muted">{o.orders.length ? ct('p.noOrderFor', { m: material ?? '' }) : ct('p.noOrders')}</p>}
        {orders.map((x) => (
          <section key={x.order} className="py-1">
            <h3 className={clsx('px-4 pt-1 text-[0.88em] font-semibold', sel?.doc === x.order && 'bg-accent-soft')}>{ct('ref.order', { d: Number(x.order) || x.order })} · <span className="font-mono font-normal">{x.material}</span></h3>
            <p className={clsx('px-4 pb-1 text-[0.85em] text-muted', sel?.doc === x.order && 'bg-accent-soft')}>
              {x.qty != null && `${fmtQty(x.qty, lang)} ${x.unit ?? ''} · `}{x.status.length > 0 && `${x.status.join(' ')} · `}{o.total === null ? '' : x.total ? ct('p.opsOf', { done: x.done, total: x.total }) : ct('p.noOps')}
            </p>
            <ul>
              {x.ops.map((p) => {
                const { icon: Icon, cls } = OP[p.state]
                const on = sel?.key === p.key || sel?.event === p.id
                return (
                  <li key={p.key}>
                    <button aria-pressed={on} onClick={() => onSelect(on ? null : { key: p.key, event: p.id, step: 'confirm' })}
                      className={clsx('flex w-full gap-2 px-4 py-1.5 text-left text-[0.88em] hover:bg-surface-2', on && 'bg-accent-soft')}>
                      <Icon size={16} className={clsx('mt-0.5 shrink-0', cls)} aria-hidden />
                      <span className="min-w-0 flex-1">
                        <span className="flex flex-wrap items-center gap-x-2">
                          <span className="font-medium">{p.vornr} {p.text}</span>
                          {p.center && <span className="text-muted">{p.center}</span>}
                          <span className={clsx('font-medium', cls)}>{ct(`op.${p.state}`)}</span>
                        </span>
                        {p.ts && (
                          <span className="block text-muted">
                            {(p.state === 'confirmed' || p.state === 'partial') && `${ct('p.yield')} ${fmtQty(p.yield, lang)} · ${ct('p.scrap')} ${fmtQty(p.scrap, lang)} ${p.unit ?? ''} · `}{fmtTs(p.ts, lang)} · {p.user}
                          </span>
                        )}
                        {p.history.map((h) => (
                          <span key={h.counter} className="block text-[0.95em] text-muted">
                            <span className={clsx(h.cancelled && 'line-through')}>{ct(h.cancels ? 'h.reversal' : h.final ? 'h.final' : 'h.partial', { n: Number(h.counter), of: Number(h.cancels) })}</span>
                            {h.cancelled && ` (${ct('m.reversed')})`} · {fmtTs(h.ts, lang)} · {h.user}
                          </span>
                        ))}
                        {p.late && <span className="mt-0.5 flex items-center gap-1 text-warn"><AlertTriangle size={13} className="shrink-0" aria-hidden /><span>{ct(`late.${p.late}`)} · <code>CO11N / CO15</code></span></span>}
                      </span>
                    </button>
                  </li>
                )
              })}
            </ul>
          </section>
        ))}
      </div>
    </Section>
  )
}

/** Why a panel has no (or fewer) data: no access, or loaded before the table was part of the template. */
export function Missing({ tables }: { tables: MissingTable[] }) {
  const ct = useCt()
  return tables.map((t) => (
    <p key={t.table} className="mx-4 mt-3 flex gap-2 rounded-lg bg-warn-soft px-3 py-2 text-[0.9em]">
      <AlertTriangle size={16} className="mt-0.5 shrink-0 text-warn" aria-hidden />{ct(t.denied ? 'p.denied' : 'p.notLoaded', { t: t.table })}
    </p>
  ))
}

/** A Card that folds: same look, the title is the switch. */
function Section({ title, count, children }: { title: string; count: string; children: ReactNode }) {
  return (
    <details open className="group rounded-xl border border-line bg-surface shadow-[0_1px_2px_rgba(0,0,0,0.04)]">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-3 group-open:border-b group-open:border-line [&::-webkit-details-marker]:hidden">
        <h2 className="text-[0.95em] font-semibold">{title}</h2>
        <span className="text-[0.88em] tabular-nums text-muted">{count}</span>
        <ChevronDown size={16} className="ml-auto text-muted transition-transform group-open:rotate-180" aria-hidden />
      </summary>
      {children}
    </details>
  )
}

function MaterialChip({ material, clear }: { material: string; clear: () => void }) {
  const ct = useCt()
  return (
    <button onClick={clear} aria-label={ct('p.clear', { m: material })} className="inline-flex h-7 items-center gap-1 rounded-full bg-accent-soft px-2.5 text-[0.85em] font-medium text-accent">
      {material}<X size={13} aria-hidden />
    </button>
  )
}

function Tag({ cls, children }: { cls: string; children: ReactNode }) {
  return <span className={clsx('inline-flex items-center gap-1 rounded-full px-1.5 text-[0.9em]', cls)}>{children}</span>
}

function refName(ct: ReturnType<typeof useCt>, ref: Ref) {
  return ct(ref.number || ref.kind === 'none' ? `ref.${ref.kind}` : `ref.no.${ref.kind}`, { d: Number(ref.number) || (ref.number ?? '') })
}

const fmtDay = (iso: string, lang: string) => new Date(iso).toLocaleDateString(lang === 'de' ? 'de-DE' : 'en-GB', { day: '2-digit', month: 'short' })
