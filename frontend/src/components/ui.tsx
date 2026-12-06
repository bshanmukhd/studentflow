import clsx from 'clsx'
import { AlertTriangle, CheckCircle2, CircleSlash, Info, Loader2, XCircle } from 'lucide-react'
import { useEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { useI18n } from '../lib/i18n'

export function Card({ title, actions, children, className, bodyClass }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; bodyClass?: string }) {
  return (
    <section className={clsx('rounded-xl border border-line bg-surface shadow-[0_1px_2px_rgba(0,0,0,0.04)]', className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
          {title && <h2 className="text-[0.95em] font-semibold">{title}</h2>}
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={clsx('p-4', bodyClass)}>{children}</div>
    </section>
  )
}

type BtnProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' | 'ghost' | 'danger'; size?: 'sm' | 'md'; icon?: ReactNode }

export function Button({ variant = 'secondary', size = 'md', icon, className, children, ...rest }: BtnProps) {
  return (
    <button
      {...rest}
      className={clsx(
        'inline-flex items-center justify-center gap-1.5 rounded-lg font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50',
        size === 'sm' ? 'h-8 px-2.5 text-[0.9em]' : 'h-9 px-3.5',
        variant === 'primary' && 'bg-accent text-accent-fg hover:opacity-90',
        variant === 'secondary' && 'border border-line bg-surface hover:bg-surface-2',
        variant === 'ghost' && 'hover:bg-surface-2',
        variant === 'danger' && 'border border-line bg-surface text-bad hover:bg-bad-soft',
        className,
      )}
    >
      {icon}
      {children}
    </button>
  )
}

export type Tone = 'ok' | 'warn' | 'bad' | 'none' | 'info' | 'accent'

const TONE: Record<Tone, string> = {
  ok: 'bg-ok-soft text-ok',
  warn: 'bg-warn-soft text-warn',
  bad: 'bg-bad-soft text-bad',
  none: 'bg-none-soft text-none',
  info: 'bg-surface-2 text-muted',
  accent: 'bg-accent-soft text-accent',
}

const TONE_ICON: Record<Tone, ReactNode> = {
  ok: <CheckCircle2 size={14} aria-hidden />,
  warn: <AlertTriangle size={14} aria-hidden />,
  bad: <XCircle size={14} aria-hidden />,
  none: <CircleSlash size={14} aria-hidden />,
  info: <Info size={14} aria-hidden />,
  accent: <Info size={14} aria-hidden />,
}

/** Status pill: colour + icon + text, so meaning never depends on colour alone. */
export function Badge({ tone, children, icon = true, className }: { tone: Tone; children: ReactNode; icon?: boolean; className?: string }) {
  return (
    <span className={clsx('inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-[0.85em] font-medium', TONE[tone], className)}>
      {icon && TONE_ICON[tone]}
      {children}
    </span>
  )
}

export function Spinner({ label }: { label?: string }) {
  const { t } = useI18n()
  return (
    <div role="status" className="flex items-center gap-2 text-muted">
      <Loader2 className="animate-spin" size={18} aria-hidden />
      <span>{label ?? t('g.loading')}</span>
    </div>
  )
}

export function Loading({ label }: { label?: string }) {
  return (
    <div className="flex min-h-40 items-center justify-center">
      <Spinner label={label} />
    </div>
  )
}

export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useI18n()
  const msg = error instanceof Error ? error.message : String(error)
  return (
    <div role="alert" className="flex items-start gap-3 rounded-lg border border-bad/30 bg-bad-soft p-3 text-bad">
      <XCircle size={18} className="mt-0.5 shrink-0" aria-hidden />
      <div className="flex-1">
        <div className="font-semibold">{t('g.error')}</div>
        <div className="text-ink">{msg}</div>
      </div>
      {onRetry && (
        <Button size="sm" onClick={onRetry}>
          {t('g.retry')}
        </Button>
      )}
    </div>
  )
}

export function EmptyState({ icon, title, body, children }: { icon?: ReactNode; title: string; body?: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 px-6 py-14 text-center">
      {icon && <div className="text-muted">{icon}</div>}
      <h2 className="text-lg font-semibold">{title}</h2>
      {body && <p className="max-w-md text-muted">{body}</p>}
      {children && <div className="mt-2 flex flex-wrap items-center justify-center gap-2">{children}</div>}
    </div>
  )
}

export function Stat({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) {
  return (
    <div className="min-w-0">
      <div className="text-[0.85em] text-muted">{label}</div>
      <div className="tabular truncate text-xl font-semibold">{value}</div>
      {sub && <div className="text-[0.85em] text-muted">{sub}</div>}
    </div>
  )
}

/** Small popover anchored to a trigger; closes on outside click and Escape. */
export function Popover({ trigger, children, align = 'left', label }: { trigger: (open: boolean) => ReactNode; children: (close: () => void) => ReactNode; align?: 'left' | 'right'; label: string }) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const onDoc = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', onDoc)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDoc)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])
  return (
    <div className="relative" ref={ref}>
      <div onClick={() => setOpen((o) => !o)} aria-haspopup="dialog" aria-expanded={open} aria-label={label}>
        {trigger(open)}
      </div>
      {open && (
        <div role="dialog" aria-label={label} className={clsx('absolute z-40 mt-1 min-w-64 rounded-lg border border-line bg-surface p-2 shadow-lg', align === 'right' ? 'right-0' : 'left-0')}>
          {children(() => setOpen(false))}
        </div>
      )}
    </div>
  )
}

/** Searchable checkbox list. */
export function CheckList({ values, selected, onChange, render }: { values: string[]; selected: string[]; onChange: (v: string[]) => void; render?: (v: string) => ReactNode }) {
  const { t } = useI18n()
  const [q, setQ] = useState('')
  const shown = values.filter((v) => v.toLowerCase().includes(q.toLowerCase())).slice(0, 300)
  return (
    <div className="flex flex-col gap-1">
      {values.length > 8 && (
        <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('f.search')} className="mb-1 h-8 rounded-md border border-line bg-surface-2 px-2" aria-label={t('f.search')} />
      )}
      <div className="max-h-64 overflow-auto">
        {shown.length === 0 && <div className="p-2 text-muted">{t('f.none')}</div>}
        {shown.map((v) => (
          <label key={v} className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 hover:bg-surface-2">
            <input
              type="checkbox"
              checked={selected.includes(v)}
              onChange={(e) => onChange(e.target.checked ? [...selected, v] : selected.filter((x) => x !== v))}
              className="accent-[var(--accent)]"
            />
            <span className="truncate">{render ? render(v) : v}</span>
          </label>
        ))}
      </div>
    </div>
  )
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-[0.9em] font-medium">{label}</span>
      {children}
      {hint && <span className="text-[0.85em] text-muted">{hint}</span>}
    </label>
  )
}

export const inputCls = 'h-9 rounded-lg border border-line bg-surface px-2.5 text-ink'
