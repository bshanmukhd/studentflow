import { useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { ChevronDown, Filter, X } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { api, fParam, type Summary } from '../lib/api'
import { fmtNumber, labelOf } from '../lib/format'
import { useI18n } from '../lib/i18n'
import { countFilters, useApp, type Filters } from '../lib/state'
import { CheckList, Popover } from './ui'

function Trigger({ label, value, active, open }: { label: string; value?: ReactNode; active: boolean; open: boolean }) {
  return (
    <button
      type="button"
      className={clsx(
        'inline-flex h-8 items-center gap-1.5 rounded-lg border px-2.5 text-[0.9em]',
        active ? 'border-accent/50 bg-accent-soft text-ink' : 'border-line bg-surface text-muted hover:text-ink',
      )}
    >
      <span className={clsx(active && 'font-medium')}>{label}</span>
      {value && <span className="max-w-40 truncate font-medium text-accent">{value}</span>}
      <ChevronDown size={14} aria-hidden className={clsx('transition-transform', open && 'rotate-180')} />
    </button>
  )
}

function Chip({ label, onRemove, removeLabel }: { label: ReactNode; onRemove: () => void; removeLabel: string }) {
  return (
    <span className="inline-flex h-8 items-center gap-1 rounded-lg border border-accent/50 bg-accent-soft pl-2.5 pr-1 text-[0.9em]">
      {label}
      <button onClick={onRemove} aria-label={removeLabel} className="rounded p-0.5 hover:bg-surface">
        <X size={14} aria-hidden />
      </button>
    </span>
  )
}

export function FilterBar() {
  const { t, lang } = useI18n()
  const { dataset, options, filters, setFilters } = useApp()
  const [attr, setAttr] = useState<string | null>(null)

  const summary = useQuery({
    queryKey: ['summary', dataset?.id, filters],
    queryFn: () => api.get<Summary>(`/api/datasets/${dataset!.id}/summary`, { f: fParam(filters) }),
    enabled: !!dataset,
    placeholderData: (p) => p,
  }).data

  if (!dataset) return null
  const set = (patch: Partial<Filters>) => setFilters((f) => ({ ...f, ...patch }))
  const sel = (n?: unknown[]) => (n && n.length ? t('f.selected', { n: n.length }) : undefined)
  const attrs = options?.attributes ?? {}
  const attrFilters = filters.attrs ?? {}
  const activeAttrCount = Object.values(attrFilters).filter((v) => v.length).length
  const instructorValue = filters.instructor ?? (dataset.settings.exclude_instructor ? 'exclude' : 'include')

  return (
    <div className="flex flex-wrap items-center gap-2 border-b border-line bg-surface px-4 py-2" role="region" aria-label={t('f.filters')}>
      <span className="mr-1 inline-flex items-center gap-1 font-medium text-muted">
        <Filter size={15} aria-hidden /> {t('f.filters')}
      </span>

      <div className="inline-flex items-center gap-1">
        <label className="sr-only" htmlFor="f-from">{t('f.from')}</label>
        <input
          id="f-from"
          type="date"
          value={filters.from ?? ''}
          min={options?.date_min ?? undefined}
          max={options?.date_max ?? undefined}
          onChange={(e) => set({ from: e.target.value || undefined })}
          className={clsx('h-8 rounded-lg border px-2 text-[0.9em]', filters.from ? 'border-accent/50 bg-accent-soft' : 'border-line bg-surface text-muted')}
          title={t('f.from')}
        />
        <span className="text-muted">–</span>
        <label className="sr-only" htmlFor="f-to">{t('f.to')}</label>
        <input
          id="f-to"
          type="date"
          value={filters.to ?? ''}
          min={options?.date_min ?? undefined}
          max={options?.date_max ?? undefined}
          onChange={(e) => set({ to: e.target.value || undefined })}
          className={clsx('h-8 rounded-lg border px-2 text-[0.9em]', filters.to ? 'border-accent/50 bg-accent-soft' : 'border-line bg-surface text-muted')}
          title={t('f.to')}
        />
      </div>

      <Popover label={t('f.semester')} trigger={(o) => <Trigger label={t('f.semester')} value={sel(filters.semesters)} active={!!filters.semesters?.length} open={o} />}>
        {() => <CheckList values={options?.semesters ?? []} selected={filters.semesters ?? []} onChange={(v) => set({ semesters: v })} />}
      </Popover>

      <Popover label={t('f.student')} trigger={(o) => <Trigger label={t('f.student')} value={filters.students?.length === 1 ? filters.students[0] : sel(filters.students)} active={!!filters.students?.length} open={o} />}>
        {() => <CheckList values={options?.students ?? []} selected={filters.students ?? []} onChange={(v) => set({ students: v })} />}
      </Popover>

      <Popover label={t('f.has')} trigger={(o) => <Trigger label={t('f.has')} value={sel(filters.has)} active={!!filters.has?.length} open={o} />}>
        {() => <CheckList values={options?.activities ?? []} selected={filters.has ?? []} onChange={(v) => set({ has: v })} />}
      </Popover>

      <Popover label={t('f.notHas')} trigger={(o) => <Trigger label={t('f.notHas')} value={sel(filters.not_has)} active={!!filters.not_has?.length} open={o} />}>
        {() => <CheckList values={options?.activities ?? []} selected={filters.not_has ?? []} onChange={(v) => set({ not_has: v })} />}
      </Popover>

      {Object.keys(attrs).length > 0 && (
        <Popover label={t('f.attribute')} trigger={(o) => <Trigger label={t('f.attribute')} value={activeAttrCount ? t('f.selected', { n: activeAttrCount }) : undefined} active={activeAttrCount > 0} open={o} />}>
          {() => (
            <div className="flex w-[30rem] max-w-[80vw] gap-2">
              <ul className="max-h-72 w-44 shrink-0 overflow-auto border-r border-line pr-2" role="listbox" aria-label={t('f.attribute')}>
                {Object.keys(attrs).map((a) => (
                  <li key={a}>
                    <button
                      role="option"
                      aria-selected={attr === a}
                      onClick={() => setAttr(a)}
                      className={clsx('flex w-full items-center justify-between rounded px-2 py-1 text-left hover:bg-surface-2', attr === a && 'bg-surface-2 font-medium')}
                    >
                      <span className="truncate">{labelOf(a)}</span>
                      {!!attrFilters[a]?.length && <span className="text-accent">{attrFilters[a].length}</span>}
                    </button>
                  </li>
                ))}
              </ul>
              <div className="min-w-0 flex-1">
                {attr ? (
                  <CheckList
                    key={attr}
                    values={attrs[attr] ?? []}
                    selected={attrFilters[attr] ?? []}
                    onChange={(v) => set({ attrs: { ...attrFilters, [attr]: v } })}
                  />
                ) : (
                  <p className="p-2 text-muted">← {t('f.attribute')}</p>
                )}
              </div>
            </div>
          )}
        </Popover>
      )}

      <Popover
        label={t('f.status')}
        trigger={(o) => <Trigger label={t('f.status')} value={filters.status ? t(`f.status.${filters.status}`) : undefined} active={!!filters.status} open={o} />}
      >
        {(close) => (
          <div className="flex flex-col">
            {(['complete', 'incomplete', undefined] as const).map((s) => (
              <button key={s ?? 'all'} className={clsx('rounded px-2 py-1 text-left hover:bg-surface-2', filters.status === s && 'font-semibold')} onClick={() => { set({ status: s }); close() }}>
                {s ? t(`f.status.${s}`) : t('g.none')}
              </button>
            ))}
          </div>
        )}
      </Popover>

      {options?.has_model && (
        <Popover
          label={t('cf.filter')}
          trigger={(o) => <Trigger label={t('cf.filter')} value={filters.conformance ? t(`cf.filter.${filters.conformance}`) : undefined} active={!!filters.conformance} open={o} />}
        >
          {(close) => (
            <div className="flex flex-col">
              {(['fit', 'deviating', undefined] as const).map((s) => (
                <button key={s ?? 'all'} className={clsx('rounded px-2 py-1 text-left hover:bg-surface-2', filters.conformance === s && 'font-semibold')} onClick={() => { set({ conformance: s }); close() }}>
                  {s ? t(`cf.filter.${s}`) : t('g.none')}
                </button>
              ))}
            </div>
          )}
        </Popover>
      )}

      <Popover
        label={t('f.instructor')}
        trigger={(o) => <Trigger label={t('f.instructor')} value={t(`f.instructor.${instructorValue}`)} active={instructorValue !== 'include'} open={o} />}
      >
        {(close) => (
          <div className="flex flex-col">
            {(['include', 'exclude', 'only'] as const).map((s) => (
              <button key={s} className={clsx('rounded px-2 py-1 text-left hover:bg-surface-2', instructorValue === s && 'font-semibold')} onClick={() => { set({ instructor: s }); close() }}>
                {t(`f.instructor.${s}`)}
              </button>
            ))}
          </div>
        )}
      </Popover>

      {/* drill-down filters set by clicking charts, maps and tables */}
      {filters.variants?.length ? <Chip label={`${t('f.variant')}: ${filters.variants.join(', ')}`} onRemove={() => set({ variants: undefined })} removeLabel={t('f.remove', { f: t('f.variant') })} /> : null}
      {filters.edge ? <Chip label={`${t('f.edge')}: ${filters.edge[0]} → ${filters.edge[1]}`} onRemove={() => set({ edge: undefined })} removeLabel={t('f.remove', { f: t('f.edge') })} /> : null}
      {(filters.conds ?? []).map((c, i) => (
        <Chip key={c.label + i} label={c.label} onRemove={() => set({ conds: (filters.conds ?? []).filter((_, j) => j !== i) })} removeLabel={t('f.remove', { f: c.label })} />
      ))}
      {filters.cases?.length ? <Chip label={`${t('f.case')}: ${filters.cases.length === 1 ? filters.cases[0] : filters.cases.length}`} onRemove={() => set({ cases: undefined })} removeLabel={t('f.remove', { f: t('f.case') })} /> : null}

      {countFilters(filters) > 0 && (
        <button onClick={() => setFilters({})} className="ml-1 text-[0.9em] text-accent underline-offset-2 hover:underline">
          {t('f.clear')}
        </button>
      )}

      <span className="tabular ml-auto text-[0.9em] text-muted" aria-live="polite">
        {summary && t('f.cases', { n: fmtNumber(summary.cases, lang), total: fmtNumber(summary.cases_total, lang) })}
      </span>
    </div>
  )
}
