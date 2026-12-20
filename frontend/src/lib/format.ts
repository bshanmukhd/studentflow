import type { Lang } from './i18n'

export function fmtNumber(n: number | null | undefined, lang: Lang, digits = 0): string {
  if (n === null || n === undefined || Number.isNaN(n)) return '–'
  return n.toLocaleString(lang === 'de' ? 'de-DE' : 'en-GB', { maximumFractionDigits: digits, minimumFractionDigits: digits })
}

export function fmtPct(share: number | null | undefined, lang: Lang, digits = 0): string {
  if (share === null || share === undefined) return '–'
  return fmtNumber(share * 100, lang, digits) + ' %'
}

/** Seconds -> "2 d 4 h", "36 min", "45 s". */
export function fmtDuration(s: number | null | undefined, lang: Lang): string {
  if (s === null || s === undefined || Number.isNaN(s)) return '–'
  const neg = s < 0
  s = Math.abs(s)
  // round the smallest unit shown (like the backend's messages), so "2 d 8 h 40 min" reads "2 d 9 h"
  const day = lang === 'de' ? 'T' : 'd'
  let out: string
  if (s >= 86400) {
    const hrs = Math.round(s / 3600)
    const d = Math.floor(hrs / 24), h = hrs % 24
    out = `${d} ${day}${h ? ` ${h} h` : ''}`
  } else if (s >= 3600) {
    const mins = Math.round(s / 60)
    const h = Math.floor(mins / 60), m = mins % 60
    out = h >= 24 ? `1 ${day}` : `${h} h${m ? ` ${m} min` : ''}`
  } else if (s >= 60) {
    const m = Math.round(s / 60)
    out = m >= 60 ? '1 h' : `${m} min`
  }
  else out = `${Math.round(s)} s`
  return neg ? `−${out}` : out
}

export function fmtDateTime(iso: string | null | undefined, lang: Lang): string {
  if (!iso) return '–'
  const d = new Date(iso.replace(' ', 'T'))
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString(lang === 'de' ? 'de-DE' : 'en-GB', { dateStyle: 'medium', timeStyle: 'short' })
}

export function fmtDate(iso: string | null | undefined, lang: Lang): string {
  if (!iso) return '–'
  const d = new Date(iso.replace(' ', 'T'))
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleDateString(lang === 'de' ? 'de-DE' : 'en-GB', { dateStyle: 'medium' })
}

/** Attribute column names -> readable labels ("net_value_usd" -> "Net value usd"). */
export function labelOf(name: string): string {
  const s = name.replace(/^sf_/, '').replace(/_/g, ' ')
  return s.charAt(0).toUpperCase() + s.slice(1)
}

/** "14:05" today, otherwise a short date and time: for "Data as of ...". */
export function fmtAsOf(iso: string, lang: Lang): string {
  const d = new Date(iso)
  const loc = lang === 'de' ? 'de-DE' : 'en-GB'
  return d.toDateString() === new Date().toDateString()
    ? d.toLocaleTimeString(loc, { hour: '2-digit', minute: '2-digit' })
    : d.toLocaleString(loc, { dateStyle: 'medium', timeStyle: 'short' })
}

export const fmtQty = (n: number, lang: string) => n.toLocaleString(lang === 'de' ? 'de-DE' : 'en-GB')
