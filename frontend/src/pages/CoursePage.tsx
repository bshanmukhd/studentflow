import { useMutation, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { AlertTriangle, ChevronRight, Settings2 } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Button, Card, EmptyState, ErrorBox, Loading, inputCls } from '../components/ui'
import { api } from '../lib/api'
import { RUNS, StatusBar, fmtTs, useCourseSource, useCt, useOverview, useStepLabel, type Group, type RunId } from '../lib/course'
import { useI18n } from '../lib/i18n'

export function SourcePicker({ cs }: { cs: ReturnType<typeof useCourseSource> }) {
  const ct = useCt()
  const qc = useQueryClient()
  const sample = useMutation({
    mutationFn: () => api.post('/api/course/sample'),
    onSuccess: () => {
      cs.setSource('course_sample')
      qc.invalidateQueries({ queryKey: ['course-sources'] })
      qc.invalidateQueries({ queryKey: ['course'] })
    },
  })
  return (
    <div className="flex flex-wrap items-center gap-2">
      {cs.list.length > 0 && (
        <label className="flex items-center gap-2">
          <span className="text-muted">{ct('source')}</span>
          <select className={inputCls} value={cs.source ?? ''} onChange={(e) => cs.setSource(e.target.value)}>
            {cs.list.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </label>
      )}
      <Button size="sm" onClick={() => sample.mutate()} disabled={sample.isPending}>
        {cs.list.some((s) => s.sample) ? ct('reloadSample') : ct('loadSample')}
      </Button>
    </div>
  )
}

export function CoursePage() {
  const ct = useCt()
  const cs = useCourseSource()
  const ov = useOverview(cs.source)
  const [group, setGroup] = useState<string>('')
  const [runs, setRuns] = useState<'both' | RunId>('both')

  if (cs.sources.isLoading) return <Loading />
  if (!cs.source)
    return (
      <EmptyState title={ct('noSource')} body={ct('noSourceBody')}>
        <SourcePicker cs={cs} />
      </EmptyState>
    )
  const shown: RunId[] = runs === 'both' ? RUNS : [runs]
  return (
    <div className="mx-auto flex max-w-7xl flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-[1.4em] font-semibold">{ct('title')}</h1>
        <div className="ml-auto"><SourcePicker cs={cs} /></div>
      </div>
      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-line bg-surface p-3">
        <label className="flex items-center gap-2" title={ct('semesterNote')}>
          <span className="text-muted">{ct('semester')}</span>
          <select className={inputCls} disabled><option>{ct('semesterCurrent')}</option></select>
        </label>
        <label className="flex items-center gap-2">
          <span className="sr-only">{ct('groups')}</span>
          <select className={inputCls} value={group} onChange={(e) => setGroup(e.target.value)}>
            <option value="">{ct('allGroups')}</option>
            {ov.data?.groups.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
          </select>
        </label>
        <div role="radiogroup" aria-label={ct('run.tutorial') + ' / ' + ct('run.project')} className="inline-flex rounded-lg border border-line p-0.5">
          {(['tutorial', 'project', 'both'] as const).map((r) => (
            <button key={r} role="radio" aria-checked={runs === r} onClick={() => setRuns(r)}
              className={clsx('h-8 rounded-md px-3', runs === r ? 'bg-accent-soft font-medium text-accent' : 'text-muted hover:text-ink')}>
              {r === 'both' ? ct('both') : ct(`run.${r}`)}
            </button>
          ))}
        </div>
        <Link to="/course/setup" className="ml-auto inline-flex items-center gap-1.5 text-accent hover:underline">
          <Settings2 size={16} aria-hidden />{ct('setup')}
        </Link>
      </div>
      {ov.isLoading && <Loading />}
      {ov.error && <ErrorBox error={ov.error} onRetry={() => ov.refetch()} />}
      {ov.data?.discovery.attention && (
        <div role="status" className="flex flex-wrap items-center gap-2 rounded-xl border border-warn/40 bg-warn-soft px-4 py-3">
          <AlertTriangle size={18} className="text-warn" aria-hidden />
          <span>{ct('banner')}</span>
          <Link to="/course/setup" className="ml-auto font-medium text-accent hover:underline">{ct('openSetup')}</Link>
        </div>
      )}
      <div className="grid gap-4 lg:grid-cols-2 2xl:grid-cols-3">
        {ov.data?.groups.filter((g) => !group || g.id === group).map((g) => (
          <GroupCard key={g.id} g={g} runs={shown} steps={ov.data.steps} />
        ))}
      </div>
    </div>
  )
}

function GroupCard({ g, runs, steps }: { g: Group; runs: RunId[]; steps: Parameters<ReturnType<typeof useStepLabel>>[0] }) {
  const ct = useCt()
  const { lang } = useI18n()
  const stepLabel = useStepLabel()
  return (
    <Card
      title={
        <Link to={`/course/group/${g.id}`} className="inline-flex items-center gap-1 hover:text-accent">
          {g.name}<ChevronRight size={16} aria-hidden />
        </Link>
      }
      actions={<span className="text-muted">{ct('students', { n: g.students.length })}</span>}
    >
      <div className="flex flex-col gap-4">
        {runs.map((r) => {
          const s = g.runs[r]
          return (
            <section key={r} aria-label={ct(`run.${r}`)}>
              <h3 className="mb-1.5 font-medium">{ct(`run.${r}`)}</h3>
              {!s.confirmed ? (
                <p className="text-[0.92em] text-muted">
                  {ct('unconfirmed')} · <Link to="/course/setup" className="text-accent hover:underline">{ct('confirmNow')}</Link>
                </p>
              ) : (
                <>
                  <StatusBar counts={s.counts} label={`${g.name} ${ct(`run.${r}`)}`} />
                  <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-[0.9em]">
                    <dt className="text-muted">{ct('commonIssue')}</dt>
                    <dd>{s.most_common_issue ? `${ct(`i.${s.most_common_issue.kind}`)} · ${stepLabel(steps, s.most_common_issue.step)} (${s.most_common_issue.students})` : ct('noIssues')}</dd>
                    <dt className="text-muted">{ct('lastActivity')}</dt>
                    <dd>{fmtTs(s.last_activity, lang)}</dd>
                  </dl>
                </>
              )}
            </section>
          )
        })}
      </div>
    </Card>
  )
}
