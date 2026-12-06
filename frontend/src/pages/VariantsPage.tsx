import { keepPreviousData, useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { ChevronRight, Repeat } from 'lucide-react'
import { useMemo } from 'react'
import { Card, ErrorBox, Loading, Stat } from '../components/ui'
import { api, fParam, type Variant, type Variants } from '../lib/api'
import { fmtDuration, fmtNumber, fmtPct } from '../lib/format'
import { useI18n } from '../lib/i18n'
import { useApp } from '../lib/state'
import { CaseTable } from './DataPage'

/** Collapse immediate repeats: [RFQ, RFQ, RFQ, Quote] -> [{RFQ, 3}, {Quote, 1}]. */
function collapse(acts: string[]): { a: string; n: number }[] {
  const out: { a: string; n: number }[] = []
  for (const a of acts) {
    const last = out[out.length - 1]
    if (last && last.a === a) last.n++
    else out.push({ a, n: 1 })
  }
  return out
}

function Sequence({ acts }: { acts: string[] }) {
  const { t } = useI18n()
  return (
    <ol className="flex flex-wrap items-center gap-x-1 gap-y-1" aria-label={acts.join(' → ')}>
      {collapse(acts).map((s, i) => (
        <li key={i} className="flex items-center gap-1">
          {i > 0 && <ChevronRight size={12} className="text-muted" aria-hidden />}
          <span className="inline-flex max-w-[14rem] items-center gap-1 rounded-md border border-line bg-surface-2 px-1.5 py-0.5 text-[0.85em]" title={s.n > 1 ? `${s.a} – ${t('var.repeat', { n: s.n })}` : s.a}>
            <span className="truncate">{s.a}</span>
            {s.n > 1 && (
              <span className="tabular inline-flex shrink-0 items-center gap-0.5 font-medium text-ink">
                <Repeat size={10} aria-hidden />×{s.n}
              </span>
            )}
          </span>
        </li>
      ))}
    </ol>
  )
}

export function VariantsPage() {
  const { t, lang } = useI18n()
  const { dataset, filters, setFilters } = useApp()
  // the list ignores the variant filter itself, so the chosen variants stay visible among the others
  const listFilters = useMemo(() => ({ ...filters, variants: undefined }), [filters])
  const q = useQuery({
    queryKey: ['variants', dataset?.id, listFilters],
    queryFn: () => api.get<Variants>(`/api/datasets/${dataset!.id}/variants`, { f: fParam(listFilters), limit: 200 }),
    enabled: !!dataset,
    placeholderData: keepPreviousData,
  })
  const selected = filters.variants ?? []
  const data = q.data
  const maxShare = Math.max(...(data?.variants.map((v) => v.share) ?? [0]), 0.0001)

  function choose(v: Variant, add: boolean) {
    setFilters((f) => {
      const cur = f.variants ?? []
      if (add) return { ...f, variants: cur.includes(v.id) ? cur.filter((x) => x !== v.id) : [...cur, v.id] }
      return { ...f, variants: cur.length === 1 && cur[0] === v.id ? undefined : [v.id] }
    })
  }

  if (!dataset) return null
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold">{t('var.title')}</h1>
      {q.error && <ErrorBox error={q.error} onRetry={() => q.refetch()} />}
      {q.isLoading && <Loading />}
      {data && (
        <>
          <Card>
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
              <Stat label={t('var.count')} value={fmtNumber(data.variant_count, lang)} />
              <Stat label={t('var.cases')} value={fmtNumber(data.cases, lang)} />
              <Stat label={t('var.top1')} value={fmtPct(data.variants[0]?.share ?? 0, lang)} />
              <Stat label={t('var.top5')} value={fmtPct(data.variants[Math.min(4, data.variants.length - 1)]?.cumulative_share ?? 0, lang)} />
            </div>
          </Card>
          <p className="text-muted">{t('var.hint')}</p>
          <Card bodyClass="p-0">
            <ul className="divide-y divide-line">
              {data.variants.map((v, i) => {
                const on = selected.includes(v.id)
                return (
                  <li key={v.id}>
                    <button
                      onClick={(e) => choose(v, e.shiftKey)}
                      aria-pressed={on}
                      aria-label={t('var.row', { id: v.id, n: v.cases, p: fmtPct(v.share, lang, 1) })}
                      className={clsx('grid w-full grid-cols-[3.5rem_11rem_1fr] items-start gap-4 px-4 py-3 text-left hover:bg-surface-2', on && 'bg-accent-soft hover:bg-accent-soft')}
                    >
                      <span className={clsx('tabular pt-0.5 font-semibold', on ? 'text-accent' : 'text-muted')}>#{i + 1}</span>
                      <span className="flex flex-col gap-1">
                        <span className="tabular font-medium">
                          {fmtNumber(v.cases, lang)} {t('var.cases').toLowerCase()} · {fmtPct(v.share, lang, 1)}
                        </span>
                        <span className="h-1.5 w-full rounded-full bg-surface-2" aria-hidden>
                          <span className="block h-1.5 rounded-full bg-accent" style={{ width: `${(v.share / maxShare) * 100}%` }} />
                        </span>
                        <span className="tabular text-[0.85em] text-muted">
                          {t('var.median')}: {fmtDuration(v.median_s, lang)}
                        </span>
                        <span className="tabular text-[0.85em] text-muted">
                          {t('var.steps', { n: v.activities.length })} · {t('var.complete', { p: fmtPct(v.complete_share, lang) })}
                        </span>
                      </span>
                      <Sequence acts={v.activities} />
                    </button>
                  </li>
                )
              })}
            </ul>
            {data.variant_count > data.variants.length && <p className="px-4 py-2 text-muted">{t('var.more', { n: data.variants.length })}</p>}
          </Card>
          {selected.length > 0 && <CaseTable ds={dataset} title={t('var.selectedCases')} size={20} />}
        </>
      )}
    </div>
  )
}
