import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, Play, Save, ThumbsDown } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Badge, Button, Card, ErrorBox, Loading } from '../components/ui'
import { api } from '../lib/api'
import { fmtDateTime, fmtNumber, fmtPct } from '../lib/format'
import { useI18n } from '../lib/i18n'
import { SEV_META } from '../lib/students'
import { useApp } from '../lib/state'

type Rule = { id: string; name?: { en: string; de: string }; type: string; severity: 'high' | 'medium' | 'low' }
type Stat = { fired: number; dismissed: number; share: number | null }
type Fb = { id: string; case_id: string; rule: string; student: string | null; message: string | null; comment: string | null; created_at: string | null }
type Rules = { path: string; text: string; rules: Rule[]; stats: Record<string, Stat>; feedback: Fb[] }
type Check = { rules: number; by_rule: Record<string, { issues: number; cases: number; examples: { case_id: string; message: { en: string; de: string } }[] }> }

/** Diagnosis rules: how often each fires, how often tutors marked it wrong, and an editor that tries changes before saving. */
export function RulesPage() {
  const { t, lang } = useI18n()
  const { dataset } = useApp()
  const qc = useQueryClient()
  const base = `/api/datasets/${dataset!.id}/diagnosis/rules`
  const q = useQuery({ queryKey: ['diag-rules', dataset?.id], queryFn: () => api.get<Rules>(base), enabled: !!dataset })
  const [text, setText] = useState('')
  useEffect(() => { if (q.data) setText(q.data.text) }, [q.data])
  const check = useMutation({ mutationFn: () => api.post<Check>(`${base}/check`, { text }) })
  const save = useMutation({
    mutationFn: () => api.put(base, { text }),
    onSuccess: () => Promise.all(['diag-rules', 'student', 'cohort'].map((k) => qc.invalidateQueries({ queryKey: [k] }))),
  })

  if (q.isLoading) return <Loading />
  if (q.error) return <ErrorBox error={q.error} onRetry={() => q.refetch()} />
  const d = q.data!
  const dirty = text !== d.text
  const comments = (rid: string) => d.feedback.filter((f) => f.rule === rid && f.comment)

  return (
    <div className="mx-auto flex max-w-[1400px] flex-col gap-4">
      <div>
        <h1 className="text-xl font-semibold">{t('ru.title')}</h1>
        <p className="max-w-3xl text-muted">{t('ru.intro')}</p>
      </div>

      <Card title={t('ru.list')} bodyClass="p-0">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-[0.92em]" data-testid="rules">
            <thead className="text-[0.85em] text-muted">
              <tr className="border-b border-line">
                <th className="px-4 py-2 font-medium">{t('ru.rule')}</th>
                <th className="px-3 py-2 font-medium">{t('ru.severity')}</th>
                <th className="px-3 py-2 text-right font-medium">{t('ru.fired')}</th>
                <th className="px-3 py-2 text-right font-medium">{t('ru.wrong')}</th>
                {check.data && <th className="px-3 py-2 text-right font-medium">{t('ru.tried')}</th>}
                <th className="px-3 py-2 font-medium">{t('ru.comments')}</th>
              </tr>
            </thead>
            <tbody>
              {d.rules.map((r) => {
                const s = d.stats[r.id] ?? { fired: 0, dismissed: 0, share: null }
                const { tone, icon: Icon } = SEV_META[r.severity ?? 'medium']
                const tried = check.data?.by_rule[r.id]
                return (
                  <tr key={r.id} data-rule={r.id} className="border-b border-line last:border-0 align-top">
                    <td className="px-4 py-2"><div className="font-medium">{r.name?.[lang] ?? r.id}</div><div className="font-mono text-[0.85em] text-muted">{r.id} · {r.type}</div></td>
                    <td className="px-3 py-2"><Badge tone={tone} icon={false}><Icon size={13} aria-hidden />{t(`sev.${r.severity ?? 'medium'}`)}</Badge></td>
                    <td className="tabular px-3 py-2 text-right">{fmtNumber(s.fired, lang)}</td>
                    <td className="tabular px-3 py-2 text-right">
                      {s.dismissed > 0 ? <span className="inline-flex items-center gap-1 text-warn"><ThumbsDown size={13} aria-hidden />{fmtNumber(s.dismissed, lang)}{s.share != null && ` (${fmtPct(s.share, lang)})`}</span> : '–'}
                    </td>
                    {check.data && <td className="tabular px-3 py-2 text-right">{tried ? fmtNumber(tried.issues, lang) : '–'}</td>}
                    <td className="max-w-md px-3 py-2 text-muted">
                      {comments(r.id).slice(0, 3).map((f) => <div key={f.id}>„{f.comment}“ <span className="text-[0.85em]">· {f.student} · {fmtDateTime(f.created_at, lang)}</span></div>)}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </Card>

      <Card title={t('ru.editor')}>
        <p className="mb-2 text-[0.9em] text-muted">{t('ru.editorHelp', { path: d.path })}</p>
        <textarea
          aria-label={t('ru.editor')} spellCheck={false} value={text} onChange={(e) => setText(e.target.value)}
          className="h-[28rem] w-full rounded-lg border border-line bg-surface p-3 font-mono text-[0.85em] leading-relaxed"
        />
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button icon={<Play size={15} aria-hidden />} disabled={check.isPending} onClick={() => check.mutate()}>{t('ru.check')}</Button>
          <Button variant="primary" icon={<Save size={15} aria-hidden />} disabled={!dirty || save.isPending} onClick={() => save.mutate()}>{t('ru.save')}</Button>
          {dirty && <Button variant="ghost" onClick={() => setText(d.text)}>{t('ru.revert')}</Button>}
          {check.data && !check.error && <span className="inline-flex items-center gap-1 text-ok"><CheckCircle2 size={15} aria-hidden />{t('ru.checked', { n: check.data.rules })}</span>}
          {save.isSuccess && !dirty && <span className="text-ok">{t('ru.saved')}</span>}
        </div>
        {(check.error || save.error) && <div className="mt-2"><ErrorBox error={(check.error || save.error)!} /></div>}
      </Card>
    </div>
  )
}
