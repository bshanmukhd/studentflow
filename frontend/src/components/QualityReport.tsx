import { useState } from 'react'
import type { QualityReport } from '../lib/api'
import { fmtDateTime, fmtNumber } from '../lib/format'
import { useI18n } from '../lib/i18n'
import { Badge, Stat, type Tone } from './ui'

const TONE: Record<string, Tone> = { ok: 'ok', info: 'info', warning: 'warn', error: 'bad' }
const ORDER: Record<string, number> = { error: 0, warning: 1, info: 2, ok: 3 }

export function QualityReportView({ q }: { q: QualityReport }) {
  const { t, lang } = useI18n()
  const [open, setOpen] = useState<string | null>(null)
  const checks = [...q.checks].sort((a, b) => ORDER[a.severity] - ORDER[b.severity])
  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-5">
        <Stat label={t('q.rows')} value={fmtNumber(q.rows, lang)} />
        <Stat label={t('q.cases')} value={fmtNumber(q.cases, lang)} />
        <Stat label={t('q.events')} value={fmtNumber(q.events, lang)} />
        <Stat label={t('q.activities')} value={fmtNumber(q.activities, lang)} />
        <Stat label={t('q.range')} value={<span className="text-[0.8em]">{fmtDateTime(q.time_from, lang)}</span>} sub={fmtDateTime(q.time_to, lang)} />
      </div>
      <p className="text-[0.9em] text-muted">{t('q.format', { f: q.timestamp_format })}</p>
      <ul className="flex flex-col divide-y divide-line rounded-lg border border-line">
        {checks.map((c) => (
          <li key={c.id} className="px-3 py-2">
            <div className="flex items-start gap-3">
              <Badge tone={TONE[c.severity]} className="mt-0.5 w-24 justify-center">{t(`q.sev.${c.severity}`)}</Badge>
              <span className="flex-1">{c.count ? t(`q.${c.id}`, { count: fmtNumber(c.count, lang), cases: fmtNumber(c.affected_cases, lang) }) : t(`q.${c.id}.ok`)}</span>
              {c.examples.length > 0 && (
                <button className="text-[0.9em] text-accent hover:underline" aria-expanded={open === c.id} onClick={() => setOpen(open === c.id ? null : c.id)}>
                  {t('q.examples')}
                </button>
              )}
            </div>
            {open === c.id && (
              <table className="ml-[7.5rem] mt-2 text-[0.9em]">
                <thead className="text-muted">
                  <tr>
                    <th scope="col" className="pr-4 text-left font-medium">{t('q.row')}</th>
                    <th scope="col" className="pr-4 text-left font-medium">{t('col.case_id')}</th>
                    <th scope="col" className="pr-4 text-left font-medium">{t('col.activity')}</th>
                    <th scope="col" className="pr-4 text-left font-medium">{t('col.timestamp')}</th>
                  </tr>
                </thead>
                <tbody>
                  {c.examples.map((e) => (
                    <tr key={e.row}>
                      <td className="tabular pr-4">{e.row}</td>
                      <td className="pr-4 font-mono">{e.case_id ?? '∅'}</td>
                      <td className="pr-4">{e.activity ?? '∅'}</td>
                      <td className="pr-4 font-mono">{e.timestamp ?? '∅'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}
