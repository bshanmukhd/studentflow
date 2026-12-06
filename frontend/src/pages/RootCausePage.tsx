import { keepPreviousData, useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { CheckCircle2, CircleHelp, Filter, GitFork, List } from 'lucide-react'
import { useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { CaseListDrawer, type CaseList } from '../components/CaseListDrawer'
import { Badge, Button, Card, EmptyState, ErrorBox, Field, Loading, inputCls } from '../components/ui'
import { api, fParam, type L10n } from '../lib/api'
import { fmtNumber, fmtPct, labelOf } from '../lib/format'
import { hasKey, useI18n } from '../lib/i18n'
import { mergeFilters, useApp, type Filters } from '../lib/state'

type Issue = { key: string; source: 'kpi' | 'rule'; name: L10n; cond: unknown; cases: number }
type Also = { attr: string; attr_label: string; value: string }
type Factor = {
  key: string; group: 'attribute' | 'time' | 'user' | 'activity'; attr: string; attr_label: string; value: string; cond: unknown; also?: Also[]
  n: number; issue: number; share: number; rest_share: number | null; lift: number; diff: number; excess: number; coverage: number; p: number
}
type AttrImp = { attr: string; attr_label: string; group: string; v: number; p: number; values: number; top_value: string; top_share: number }
type Node = { n: number; issue: number; share: number; split?: { attr: string; attr_label: string; value: string; cond: unknown }; yes?: Node; no?: Node }
type Result = { cases: number; issue_cases: number; base_rate: number; factors: Factor[]; attributes: AttrImp[]; tree: Node | null; cond: unknown; min_n: number }

const GROUPS = ['attribute', 'time', 'user', 'activity'] as const
type Sort = 'excess' | 'lift' | 'share' | 'lower'

export function RootCausePage() {
  const { t, lang } = useI18n()
  const { dataset, filters, options } = useApp()
  const [params, setParams] = useSearchParams()
  const [custom, setCustom] = useState<{ mode: 'has' | 'not_has'; activity: string }>({ mode: 'not_has', activity: '' })
  const [groups, setGroups] = useState<Record<string, boolean>>({ attribute: true, time: true, user: true, activity: false })
  const [sort, setSort] = useState<Sort>('excess')
  const [all, setAll] = useState(false)
  const [list, setList] = useState<CaseList>(null)
  const f = fParam(filters)
  const ds = dataset!

  const issues = useQuery({
    queryKey: ['rc-issues', ds.id, f],
    queryFn: () => api.get<Issue[]>(`/api/datasets/${ds.id}/rootcause/issues`, { f }),
    placeholderData: keepPreviousData,
  })
  const key = params.get('issue') ?? issues.data?.[0]?.key ?? null
  const isCustom = key === 'custom'
  const customCond = custom.activity ? { [custom.mode]: custom.activity } : null
  const issue = issues.data?.find((i) => i.key === key)
  const issueName = isCustom ? (customCond ? `${t(custom.mode === 'has' ? 'rc.custom.has' : 'rc.custom.lacks')} ${custom.activity}` : '') : issue?.name[lang] ?? key ?? ''
  const setKey = (k: string) =>
    setParams((p) => {
      const n = new URLSearchParams(p)
      n.set('issue', k)
      return n
    })

  const res = useQuery({
    queryKey: ['rc', ds.id, f, key, isCustom ? customCond : null, groups.activity],
    queryFn: () => api.post<Result>(`/api/datasets/${ds.id}/rootcause`, { issue: isCustom ? null : key, cond: isCustom ? customCond : null, f, activities: groups.activity }),
    enabled: !!key && (!isCustom || !!customCond),
    placeholderData: keepPreviousData,
    retry: false,
  })
  const r = res.data

  const factors = useMemo(() => {
    const rows = (r?.factors ?? []).filter((x) => groups[x.group])
    const s = [...rows]
    if (sort === 'lift') s.sort((a, b) => b.lift - a.lift || a.p - b.p)
    else if (sort === 'share') s.sort((a, b) => b.share - a.share || b.n - a.n)
    else if (sort === 'lower') s.sort((a, b) => a.excess - b.excess)
    else s.sort((a, b) => b.excess - a.excess || a.p - b.p)
    return sort === 'lower' ? s.filter((x) => x.diff < 0) : s.filter((x) => x.excess > 0 || sort !== 'excess')
  }, [r, groups, sort])
  const shown = all ? factors : factors.slice(0, 20)

  const attrName = (a: string, label: string) => (hasKey(`rc.attr.${label}`) ? t(`rc.attr.${label}`) : labelOf(label || a))
  const issueCond = { label: issueName, cond: r?.cond }
  const open = (title: string, conds: { label: string; cond: unknown }[]) => setList({ title, filter: { conds } as Filters })
  const val = (v: string) => (v === 'yes' || v === 'no' ? t(`rc.val.${v}`) : v)
  const factorLabel = (x: { attr: string; attr_label: string; value: string }) => `${attrName(x.attr, x.attr_label)} = ${val(x.value)}`

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="text-xl font-semibold">{t('rc.title')}</h1>
        <p className="mt-1 max-w-3xl text-muted">{t('rc.intro')}</p>
      </div>

      <Card>
        <div className="flex flex-wrap items-end gap-3">
          <Field label={t('rc.issue')}>
            <select className={clsx(inputCls, 'w-[26rem] max-w-full')} value={key ?? ''} onChange={(e) => setKey(e.target.value)} aria-label={t('rc.issue')}>
              {(['kpi', 'rule'] as const).map((src) => {
                const items = (issues.data ?? []).filter((i) => i.source === src)
                return items.length ? (
                  <optgroup key={src} label={t(`rc.src.${src}`)}>
                    {items.map((i) => <option key={i.key} value={i.key}>{i.name[lang]} ({fmtNumber(i.cases, lang)})</option>)}
                  </optgroup>
                ) : null
              })}
              <optgroup label={t('rc.src.custom')}>
                <option value="custom">{t('rc.custom')}</option>
              </optgroup>
            </select>
          </Field>
          {isCustom && (
            <>
              <Field label={t('rc.custom.mode')}>
                <select className={inputCls} value={custom.mode} onChange={(e) => setCustom({ ...custom, mode: e.target.value as 'has' | 'not_has' })}>
                  <option value="not_has">{t('rc.custom.lacks')}</option>
                  <option value="has">{t('rc.custom.has')}</option>
                </select>
              </Field>
              <Field label={t('col.activity')}>
                <select className={clsx(inputCls, 'w-72')} value={custom.activity} onChange={(e) => setCustom({ ...custom, activity: e.target.value })}>
                  <option value="">–</option>
                  {(options?.activities ?? []).map((a) => <option key={a} value={a}>{a}</option>)}
                </select>
              </Field>
            </>
          )}
        </div>
        {issues.error && <div className="mt-3"><ErrorBox error={issues.error} /></div>}
        {issues.data?.length === 0 && !isCustom && <p className="mt-3 text-muted">{t('rc.noIssues')}</p>}
        {r && (
          <div className="mt-4 flex flex-wrap items-center gap-3 border-t border-line pt-3">
            <span className="text-[1.05em]">
              {t('rc.summary', { k: fmtNumber(r.issue_cases, lang), n: fmtNumber(r.cases, lang), p: fmtPct(r.base_rate, lang, 1) })}
            </span>
            {r.issue_cases > 0 && (
              <>
                <Button size="sm" icon={<List size={15} />} onClick={() => open(issueName, [issueCond])}>{t('rc.showCases')}</Button>
                <ApplyFilter conds={[issueCond]} />
              </>
            )}
          </div>
        )}
      </Card>

      {res.error && <ErrorBox error={res.error} onRetry={() => res.refetch()} />}
      {res.isLoading && <Loading />}
      {r && (r.issue_cases === 0 || r.issue_cases === r.cases) && (
        <Card><EmptyState icon={<CircleHelp size={36} />} title={t('rc.nothing')} body={t(r.issue_cases === 0 ? 'rc.nothing.none' : 'rc.nothing.all')} /></Card>
      )}

      {r && r.issue_cases > 0 && r.issue_cases < r.cases && (
        <>
          <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
            <Card title={t('rc.attributes')}>
              <p className="mb-3 text-[0.9em] text-muted">{t('rc.attributesHelp')}</p>
              <ul className="flex flex-col gap-2" data-testid="rc-attributes">
                {r.attributes.slice(0, 8).map((a) => (
                  <li key={a.attr} className="grid grid-cols-[10rem_minmax(0,1fr)_auto] items-center gap-3">
                    <span className="truncate font-medium" title={attrName(a.attr, a.attr_label)}>{attrName(a.attr, a.attr_label)}</span>
                    <div className="h-2 rounded-full bg-surface-2" aria-hidden>
                      <div className="h-2 rounded-full bg-accent" style={{ width: `${Math.max(2, Math.min(100, a.v * 100))}%` }} />
                    </div>
                    <Strength v={a.v} p={a.p} />
                    <span className="col-span-3 -mt-1 text-[0.85em] text-muted">{t('rc.topValue', { v: a.top_value, s: fmtPct(a.top_share, lang) })}</span>
                  </li>
                ))}
              </ul>
            </Card>
            {r.tree && (
              <Card title={<span className="inline-flex items-center gap-2"><GitFork size={16} aria-hidden />{t('rc.tree')}</span>}>
                <p className="mb-3 text-[0.9em] text-muted">{t('rc.treeHelp')}</p>
                {r.tree.split ? (
                  <TreeNode node={r.tree} base={r.base_rate} path={[]} label={t('rc.allCases')} attrName={attrName}
                    onOpen={(title, conds) => open(title, [issueCond, ...conds])} />
                ) : (
                  <p className="text-muted">{t('rc.treeNone')}</p>
                )}
              </Card>
            )}
          </div>

          <Card
            title={t('rc.factors')}
            actions={
              <select className={clsx(inputCls, 'h-8')} value={sort} onChange={(e) => setSort(e.target.value as Sort)} aria-label={t('rc.sort')}>
                {(['excess', 'lift', 'share', 'lower'] as const).map((s) => <option key={s} value={s}>{t(`rc.sort.${s}`)}</option>)}
              </select>
            }
            bodyClass="p-0"
          >
            <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2.5">
              <span className="text-[0.9em] text-muted">{t('rc.show')}</span>
              {GROUPS.map((g) => (
                <label key={g} className={clsx('inline-flex cursor-pointer items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[0.9em]', groups[g] ? 'border-accent bg-accent-soft' : 'border-line')}>
                  <input type="checkbox" className="accent-[var(--accent)]" checked={groups[g]} onChange={(e) => setGroups({ ...groups, [g]: e.target.checked })} />
                  {t(`rc.group.${g}`)}
                </label>
              ))}
              <span className="ml-auto text-[0.85em] text-muted">{t('rc.minN', { n: r.min_n })}</span>
            </div>
            <div className="overflow-auto">
              <table className="w-full text-left text-[0.92em]" data-testid="rc-factors">
                <thead className="bg-surface-2 text-muted">
                  <tr>
                    <th scope="col" className="px-4 py-2 font-medium">{t('rc.col.factor')}</th>
                    <th scope="col" className="px-2 py-2 text-right font-medium">{t('rc.col.cases')}</th>
                    <th scope="col" className="px-2 py-2 text-right font-medium">{t('rc.col.issue')}</th>
                    <th scope="col" className="w-56 px-2 py-2 font-medium">{t('rc.col.share')}</th>
                    <th scope="col" className="px-2 py-2 text-right font-medium">{t('rc.col.lift')}</th>
                    <th scope="col" className="px-2 py-2 text-right font-medium">{t('rc.col.diff')}</th>
                    <th scope="col" className="px-2 py-2 font-medium">{t('rc.col.evidence')}</th>
                    <th scope="col" className="px-4 py-2"><span className="sr-only">{t('g.edit')}</span></th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {shown.map((x) => (
                    <tr key={x.key} data-factor={`${x.attr}=${x.value}`}>
                      <td className="px-4 py-1.5">
                        <div><span className="text-muted">{attrName(x.attr, x.attr_label)} = </span><span className="font-medium">{val(x.value)}</span></div>
                        {x.also && <div className="text-[0.85em] text-muted">{t('rc.also', { v: x.also.map(factorLabel).join(', ') })}</div>}
                      </td>
                      <td className="tabular px-2 py-1.5 text-right">{fmtNumber(x.n, lang)}</td>
                      <td className="tabular px-2 py-1.5 text-right">{fmtNumber(x.issue, lang)}</td>
                      <td className="px-2 py-1.5"><ShareBar share={x.share} base={r.base_rate} lang={lang} /></td>
                      <td className="tabular px-2 py-1.5 text-right font-medium">{x.lift.toLocaleString(lang === 'de' ? 'de-DE' : 'en-GB', { maximumFractionDigits: 1 })}×</td>
                      <td className={clsx('tabular px-2 py-1.5 text-right', x.diff > 0 ? 'text-bad' : 'text-ok')}>
                        {x.diff > 0 ? '+' : '−'}{fmtNumber(Math.abs(x.diff * 100), lang, 0)} {t('rc.pp')}
                      </td>
                      <td className="px-2 py-1.5"><Evidence p={x.p} /></td>
                      <td className="whitespace-nowrap px-4 py-1 text-right">
                        <Button size="sm" variant="ghost" icon={<List size={15} />} aria-label={t('rc.casesWith', { f: factorLabel(x) })} title={t('rc.casesWith', { f: factorLabel(x) })}
                          onClick={() => open(`${issueName} · ${factorLabel(x)}`, [issueCond, { label: factorLabel(x), cond: x.cond }])} />
                      </td>
                    </tr>
                  ))}
                  {shown.length === 0 && (
                    <tr><td colSpan={8} className="px-4 py-6 text-center text-muted">{t('rc.noFactors')}</td></tr>
                  )}
                </tbody>
              </table>
            </div>
            {factors.length > 20 && (
              <div className="border-t border-line px-4 py-2">
                <Button size="sm" variant="ghost" onClick={() => setAll(!all)}>{all ? t('rc.fewer') : t('rc.all', { n: factors.length })}</Button>
              </div>
            )}
          </Card>
          <p className="text-[0.85em] text-muted">{t('rc.caveat')}</p>
        </>
      )}
      <CaseListDrawer list={list} onClose={() => setList(null)} />
    </div>
  )
}

function ApplyFilter({ conds }: { conds: { label: string; cond: unknown }[] }) {
  const { t } = useI18n()
  const { setFilters } = useApp()
  return <Button size="sm" icon={<Filter size={15} />} onClick={() => setFilters((f) => mergeFilters(f, { conds } as Filters))}>{t('rc.applyFilter')}</Button>
}

function ShareBar({ share, base, lang }: { share: number; base: number; lang: 'en' | 'de' }) {
  const { t } = useI18n()
  return (
    <div className="flex items-center gap-2" title={t('rc.shareTip', { s: fmtPct(share, lang), b: fmtPct(base, lang) })}>
      <div className="relative h-2.5 flex-1 rounded-full bg-surface-2" aria-hidden>
        <div className={clsx('h-2.5 rounded-full', share > base ? 'bg-accent' : 'bg-none/60')} style={{ width: `${Math.max(1, share * 100)}%` }} />
        <div className="absolute -top-1 h-[1.1rem] w-0.5 rounded bg-ink/70" style={{ left: `calc(${base * 100}% - 1px)` }} />
      </div>
      <span className="tabular w-12 text-right">{fmtPct(share, lang)}</span>
    </div>
  )
}

function Strength({ v, p }: { v: number; p: number }) {
  const { t } = useI18n()
  const level = p >= 0.05 ? 'none' : v >= 0.3 ? 'strong' : v >= 0.15 ? 'moderate' : 'weak'
  const tone = level === 'strong' ? 'accent' : level === 'moderate' ? 'info' : 'none'
  return <Badge tone={tone} icon={false} className="w-24 justify-center">{t(`rc.strength.${level}`)}</Badge>
}

function Evidence({ p }: { p: number }) {
  const { t } = useI18n()
  if (p < 0.05) return <span className="inline-flex items-center gap-1 text-ink" title={`p = ${p.toPrecision(2)}`}><CheckCircle2 size={14} className="text-ok" aria-hidden />{t('rc.ev.real')}</span>
  return <span className="inline-flex items-center gap-1 text-muted" title={`p = ${p.toPrecision(2)}`}><CircleHelp size={14} aria-hidden />{t('rc.ev.chance')}</span>
}

function TreeNode({ node, base, path, label, attrName, onOpen }: {
  node: Node; base: number; path: { label: string; cond: unknown }[]; label: string
  attrName: (a: string, l: string) => string; onOpen: (title: string, conds: { label: string; cond: unknown }[]) => void
}) {
  const { t, lang } = useI18n()
  const val = (v: string) => (v === 'yes' || v === 'no' ? t(`rc.val.${v}`) : v)
  const s = node.split
  const high = node.share > base * 1.25
  return (
    <div className="flex flex-col gap-1.5">
      <button
        className={clsx('flex w-full flex-wrap items-center gap-2 rounded-lg border px-2.5 py-1.5 text-left hover:bg-surface-2', high ? 'border-accent/50' : 'border-line')}
        onClick={() => onOpen(path.length ? path.map((p) => p.label).join(' · ') : label, path)}
        title={t('rc.treeOpen')}
      >
        <span className="font-medium">{label}</span>
        <span className="ml-auto text-[0.9em] text-muted">{t('rc.treeNode', { k: fmtNumber(node.issue, lang), n: fmtNumber(node.n, lang) })}</span>
        <Badge tone={high ? 'warn' : 'info'} icon={high}>{fmtPct(node.share, lang)}</Badge>
      </button>
      {s && node.yes && node.no && (
        <div className="ml-4 flex flex-col gap-1.5 border-l-2 border-line pl-3">
          {(
            [
              [node.yes, `${attrName(s.attr, s.attr_label)} = ${val(s.value)}`, s.cond],
              [node.no, `${attrName(s.attr, s.attr_label)} ≠ ${val(s.value)}`, { not: s.cond }],
            ] as const
          ).map(([child, lab, cond]) => (
            <TreeNode key={lab} node={child} base={base} path={[...path, { label: lab, cond }]} label={lab} attrName={attrName} onOpen={onOpen} />
          ))}
        </div>
      )}
    </div>
  )
}
