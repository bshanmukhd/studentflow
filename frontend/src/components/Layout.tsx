import clsx from 'clsx'
import {
  AlertTriangle, BarChart3, ClipboardCopy, Power, Database, GitBranch, Gauge, GraduationCap, LayoutDashboard, ListChecks, Microscope, ScrollText, Moon, PanelLeftClose, PanelLeftOpen,
  MessageCircleQuestion, Projector, School, Sun, Users, Workflow,
} from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import { api } from '../lib/api'
import { fmtAsOf } from '../lib/format'
import { useI18n } from '../lib/i18n'
import type { Kb } from '../pages/KbPage'
import { useApp } from '../lib/state'
import { CaseDrawer } from './CaseDrawer'
import { FilterBar } from './FilterBar'

export const NAV = [
  { to: '/course', key: 'course', icon: School },
  { to: '/', key: 'overview', icon: LayoutDashboard },
  { to: '/map', key: 'map', icon: Workflow },
  { to: '/variants', key: 'variants', icon: GitBranch },
  { to: '/conformance', key: 'conformance', icon: ListChecks },
  { to: '/kpis', key: 'kpis', icon: Gauge },
  { to: '/students', key: 'students', icon: GraduationCap },
  { to: '/cohort', key: 'cohort', icon: Users },
  { to: '/rootcause', key: 'rootcause', icon: Microscope },
  { to: '/rules', key: 'rules', icon: ScrollText },
  { to: '/selfcheck', key: 'selfcheck', icon: MessageCircleQuestion },
  { to: '/data', key: 'data', icon: Database },
] as const

function useToggleClass(cls: string, storageKey: string, initial?: boolean): [boolean, () => void] {
  const [on, setOn] = useState(() => document.documentElement.classList.contains(cls) || (initial ?? localStorage.getItem(storageKey) === '1'))
  if (on) document.documentElement.classList.add(cls)
  return [
    on,
    () => {
      const next = !on
      document.documentElement.classList.toggle(cls, next)
      localStorage.setItem(storageKey, next ? '1' : '0')
      setOn(next)
    },
  ]
}

export function Layout({ children }: { children: ReactNode }) {
  const { t, lang, setLang } = useI18n()
  const { datasets, dataset, setDatasetId } = useApp()
  const loc = useLocation()
  // shares the cache with the knowledge-base page; the warning is set only when self-check runs on real data
  const kb = useQuery({ queryKey: ['kb'], queryFn: () => api.get<Kb>('/api/kb') })
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('sf-nav') === '1')
  const [dark, setDark] = useState(() => document.documentElement.classList.contains('dark'))
  const [projector, toggleProjector] = useToggleClass('projector', 'sf-projector')

  const toggleDark = () => {
    const next = !dark
    document.documentElement.classList.toggle('dark', next)
    localStorage.setItem('sf-theme', next ? 'dark' : 'light')
    setDark(next)
  }
  // keep dataset + filters when switching pages, but not page-specific selections
  const keep = (() => {
    const p = new URLSearchParams(loc.search)
    for (const k of ['student', 'attempt', 'case', 'raw', 'issue']) p.delete(k)
    const q = p.toString()
    return q ? `?${q}` : ''
  })()

  return (
    <div className="flex h-full">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:m-2 focus:rounded focus:bg-surface focus:p-2">
        Skip to content
      </a>
      <nav aria-label="Main" className={clsx('no-print flex shrink-0 flex-col border-r border-line bg-surface transition-[width]', collapsed ? 'w-14' : 'w-52')}>
        <div className="flex h-14 items-center gap-2 border-b border-line px-3">
          <img src="/favicon.svg" alt="" className="h-7 w-7" />
          {!collapsed && <span className="text-[1.05em] font-semibold tracking-tight">StudentFlow</span>}
        </div>
        <ul className="flex flex-1 flex-col gap-0.5 p-2">
          {NAV.map(({ to, key, icon: Icon }) => (
            <li key={key}>
              <NavLink
                to={to + keep}
                end={to === '/'}
                title={collapsed ? t(`nav.${key}`) : undefined}
                className={({ isActive }) =>
                  clsx(
                    'flex h-9 items-center gap-2.5 rounded-lg px-2.5',
                    isActive ? 'bg-accent-soft font-medium text-accent' : 'text-muted hover:bg-surface-2 hover:text-ink',
                  )
                }
              >
                <Icon size={18} aria-hidden className="shrink-0" />
                <span className={clsx(collapsed && 'sr-only')}>{t(`nav.${key}`)}</span>
              </NavLink>
            </li>
          ))}
        </ul>
        <button
          onClick={() => {
            localStorage.setItem('sf-nav', collapsed ? '0' : '1')
            setCollapsed(!collapsed)
          }}
          className="m-2 flex h-9 items-center gap-2 rounded-lg px-2.5 text-muted hover:bg-surface-2"
          aria-label={collapsed ? t('nav.expand') : t('nav.collapse')}
        >
          {collapsed ? <PanelLeftOpen size={18} aria-hidden /> : <PanelLeftClose size={18} aria-hidden />}
          {!collapsed && <span>{t('nav.collapse')}</span>}
        </button>
      </nav>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="no-print flex h-14 shrink-0 items-center gap-3 border-b border-line bg-surface px-4">
          <BarChart3 size={18} className="text-muted" aria-hidden />
          <label htmlFor="ds-picker" className="sr-only">{t('top.dataset')}</label>
          {datasets.length ? (
            <select
              id="ds-picker"
              value={dataset?.id ?? ''}
              onChange={(e) => setDatasetId(e.target.value)}
              className="h-9 max-w-[26rem] rounded-lg border border-line bg-surface px-2 font-medium"
            >
              {datasets.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                  {d.process ? ` · ${d.process}` : ''}
                </option>
              ))}
            </select>
          ) : (
            <span className="text-muted">{t('top.noDataset')}</span>
          )}
          {dataset?.meta.live && (
            <span className="text-[0.9em] text-muted" data-testid="data-as-of" title={dataset.meta.live.connection}>
              {t('live.asOf', { time: fmtAsOf(dataset.meta.live.as_of, lang), client: dataset.meta.live.client ?? dataset.meta.live.connection })}
            </span>
          )}
          <div className="ml-auto flex items-center gap-1">
            <button onClick={() => setLang(lang === 'en' ? 'de' : 'en')} className="h-9 rounded-lg px-2.5 font-medium text-muted hover:bg-surface-2 hover:text-ink" aria-label={t('top.language')}>
              {lang === 'en' ? 'DE' : 'EN'}
            </button>
            <button onClick={toggleProjector} aria-pressed={projector} className={clsx('rounded-lg p-2 hover:bg-surface-2', projector ? 'text-accent' : 'text-muted')} aria-label={t('top.projector')} title={t('top.projector')}>
              <Projector size={18} aria-hidden />
            </button>
            <button onClick={toggleDark} className="rounded-lg p-2 text-muted hover:bg-surface-2 hover:text-ink" aria-label={dark ? t('top.theme.light') : t('top.theme.dark')} title={dark ? t('top.theme.light') : t('top.theme.dark')}>
              {dark ? <Sun size={18} aria-hidden /> : <Moon size={18} aria-hidden />}
            </button>
            <DesktopButtons />
          </div>
        </header>
        {kb.data?.warning && (
          <div role="alert" data-testid="real-data-warning" className="flex items-start gap-2 border-b border-line bg-warn-soft px-4 py-2 text-[0.92em]">
            <AlertTriangle size={16} aria-hidden className="mt-0.5 shrink-0 text-warn" />{kb.data.warning[lang]}
          </div>
        )}
        {!['/data/upload', '/data/sap', '/data/live', '/selfcheck'].includes(loc.pathname) && !loc.pathname.startsWith('/course') && (
          <div className="no-print">
            <FilterBar />
          </div>
        )}
        <main id="main" className="print-flat min-h-0 flex-1 overflow-auto p-4 lg:p-6">
          {children}
        </main>
      </div>
      <CaseDrawer />
    </div>
  )
}

/** Packaged app only: copy diagnostics for a bug report, and stop the local server. */
function DesktopButtons() {
  const { t } = useI18n()
  const health = useQuery({ queryKey: ['health'], queryFn: () => api.get<{ desktop: boolean }>('/api/health'), staleTime: Infinity })
  const [copied, setCopied] = useState(false)
  const [stopped, setStopped] = useState(false)
  if (!health.data?.desktop) return null
  const copy = async () => {
    await navigator.clipboard.writeText(await (await fetch('/api/diagnostics')).text())
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }
  const quit = async () => {
    if (!confirm(t('top.quitConfirm'))) return
    await fetch('/api/quit', { method: 'POST' })
    setStopped(true)
  }
  return (
    <>
      <button onClick={copy} className="flex h-9 items-center gap-1.5 rounded-lg px-2.5 text-muted hover:bg-surface-2 hover:text-ink" title={t('top.diagnosticsHint')}>
        <ClipboardCopy size={16} aria-hidden />{copied ? t('top.copied') : t('top.diagnostics')}
      </button>
      <button onClick={quit} className="flex h-9 items-center gap-1.5 rounded-lg px-2.5 text-muted hover:bg-surface-2 hover:text-ink">
        <Power size={16} aria-hidden />{t('top.quit')}
      </button>
      {stopped && (
        <div role="alert" className="fixed inset-0 z-50 grid place-items-center bg-bg p-8 text-center">
          <div><p className="text-lg font-semibold">{t('top.stopped')}</p><p className="mt-2 text-muted">{t('top.stoppedHint')}</p></div>
        </div>
      )}
    </>
  )
}
