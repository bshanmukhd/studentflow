import clsx from 'clsx'
import { ArrowLeftRight, Repeat, Undo2, XCircle, type LucideIcon } from 'lucide-react'
import type { DevClass } from './api'

export const DEV_CLASSES: DevClass[] = ['missing', 'wrong_order', 'extra', 'reversal']

/** Each class has its own icon (✗ ⇄ ↻ ⟲) so it never depends on colour; colours follow severity. */
export const DEV_META: Record<DevClass, { icon: LucideIcon; cls: string }> = {
  missing: { icon: XCircle, cls: 'text-bad' },
  wrong_order: { icon: ArrowLeftRight, cls: 'text-warn' },
  extra: { icon: Repeat, cls: 'text-warn' },
  reversal: { icon: Undo2, cls: 'text-bad' },
}

export function DevIcon({ c, size = 16, className }: { c: DevClass; size?: number; className?: string }) {
  const { icon: Icon, cls } = DEV_META[c]
  return <Icon size={size} aria-hidden className={clsx('shrink-0', cls, className)} />
}

type D = { class: DevClass; detail: string | null; after: string | null; expected_after: string | null; n?: number | null; lim?: number | null }
type T = (k: string, v?: Record<string, string | number>) => string

/** One plain-language phrase for a deviation (the activity itself is shown next to it). */
export function describeDev(d: D, t: T): string {
  switch (d.class) {
    case 'missing':
      if (d.detail === 'not_reached') return d.after ? t('cf.d.notReached', { after: d.after }) : t('cf.d.notReachedStart')
      return d.expected_after ? t('cf.d.skipped', { exp: d.expected_after }) : t('cf.d.skippedStart')
    case 'wrong_order':
      if (!d.expected_after) return d.after ? t('cf.d.wrongOrderFirst', { after: d.after }) : t('cf.d.wrongOrderStart', { exp: '–' })
      return d.after ? t('cf.d.wrongOrder', { after: d.after, exp: d.expected_after }) : t('cf.d.wrongOrderStart', { exp: d.expected_after })
    case 'extra':
      if (d.detail === 'not_in_model') return t('cf.d.notInModel')
      if (d.n && d.lim) return t('cf.d.repeatedN', { n: d.n, lim: d.lim })
      return t('cf.d.repeated', { lim: d.lim ?? 1 })
    case 'reversal':
      return d.after ? t('cf.d.reversal', { after: d.after }) : t('cf.d.reversalStart')
  }
}
