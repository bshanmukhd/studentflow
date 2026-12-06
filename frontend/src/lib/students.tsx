import clsx from 'clsx'
import { AlertTriangle, ArrowLeftRight, Check, CheckCircle2, CircleDashed, CircleSlash, Repeat, Undo2, X, XCircle, type LucideIcon } from 'lucide-react'
import type { Severity, StepState, StudentStatus } from './api'
import type { Tone } from '../components/ui'

/** Traffic light: tone + icon + label, never colour alone. */
export const STATUS_META: Record<StudentStatus, { tone: Tone; icon: LucideIcon }> = {
  complete: { tone: 'ok', icon: CheckCircle2 },
  complete_issues: { tone: 'warn', icon: AlertTriangle },
  incomplete: { tone: 'bad', icon: XCircle },
  not_started: { tone: 'none', icon: CircleSlash },
}
export const STATUSES: StudentStatus[] = ['complete', 'complete_issues', 'incomplete', 'not_started']

/** Checklist / heatmap cell: ✓ ✗ ⚠ ↻ ⟲, each with its own glyph. */
export const STATE_META: Record<StepState, { tone: Tone; icon: LucideIcon; glyph: string }> = {
  done: { tone: 'ok', icon: Check, glyph: '✓' },
  missing: { tone: 'bad', icon: X, glyph: '✗' },
  not_reached: { tone: 'none', icon: CircleDashed, glyph: '–' },
  wrong_order: { tone: 'warn', icon: ArrowLeftRight, glyph: '⚠' },
  repeated: { tone: 'warn', icon: Repeat, glyph: '↻' },
  reversed: { tone: 'warn', icon: Undo2, glyph: '⟲' },
  not_started: { tone: 'none', icon: CircleSlash, glyph: '·' },
}
export const STATES: StepState[] = ['done', 'missing', 'not_reached', 'wrong_order', 'repeated', 'reversed']

export const SEV_META: Record<Severity, { tone: Tone; icon: LucideIcon }> = {
  high: { tone: 'bad', icon: XCircle },
  medium: { tone: 'warn', icon: AlertTriangle },
  low: { tone: 'info', icon: AlertTriangle },
}
export const SEVERITIES: Severity[] = ['high', 'medium', 'low']

const TONE_CELL: Record<Tone, string> = {
  ok: 'bg-ok-soft text-ok',
  warn: 'bg-warn-soft text-warn',
  bad: 'bg-bad-soft text-bad',
  none: 'bg-none-soft text-none',
  info: 'bg-surface-2 text-muted',
  accent: 'bg-accent-soft text-accent',
}
export const toneCell = (t: Tone) => TONE_CELL[t]

export function StateIcon({ s, size = 15, className }: { s: StepState; size?: number; className?: string }) {
  const { icon: Icon, tone } = STATE_META[s]
  return <Icon size={size} aria-hidden className={clsx('shrink-0', TONE_CELL[tone].split(' ')[1], className)} />
}
