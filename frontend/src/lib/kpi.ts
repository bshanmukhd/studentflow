import type { Cond, KpiDef } from './api'
import { fmtDuration, fmtNumber, fmtPct } from './format'
import type { Lang } from './i18n'

export function localized(v: string | { en: string; de: string } | undefined, lang: Lang): string {
  if (!v) return ''
  return typeof v === 'string' ? v : v[lang] ?? v.en
}

export function fmtKpi(k: Pick<KpiDef, 'type'>, v: number | null | undefined, lang: Lang): string {
  if (v === null || v === undefined) return '–'
  if (k.type === 'share') return fmtPct(v, lang, 1)
  if (k.type === 'duration') return fmtDuration(v, lang)
  return fmtNumber(v, lang, 1)
}

/** Condition for "cases behind this KPI's number" (share KPIs: cases meeting the condition). */
export function kpiCaseConds(k: KpiDef, lang: Lang): { label: string; cond: Cond }[] {
  const out: { label: string; cond: Cond }[] = []
  if (k.of) out.push({ label: `${localized(k.name, lang)} (base)`, cond: k.of })
  if (k.type === 'share' && k.cond) out.push({ label: localized(k.name, lang), cond: k.cond })
  return out
}
