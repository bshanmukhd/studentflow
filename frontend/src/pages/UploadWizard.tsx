import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { Check, ChevronRight, FileSpreadsheet, Info, Table2, Upload } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { QualityReportView } from '../components/QualityReport'
import { Badge, Button, Card, ErrorBox, Field, Loading, Spinner, inputCls } from '../components/ui'
import { api, type AttributeProfile, type Mapping, type QualityReport, type UploadedFile } from '../lib/api'
import { fmtNumber, fmtPct } from '../lib/format'
import { useI18n } from '../lib/i18n'
import { useApp } from '../lib/state'

type UploadResp = { upload_id: string; files: UploadedFile[]; errors: { name: string; error: string }[] }
type Analysis = { errors: string[]; quality?: QualityReport; attributes?: AttributeProfile[] }

const ROLES = ['case_id', 'activity', 'timestamp', 'resource', 'document_number', 'document_type'] as const
const REQUIRED = new Set(['case_id', 'activity', 'timestamp'])

export function UploadWizard({ onDone }: { onDone?: () => void }) {
  const { t, lang } = useI18n()
  const qc = useQueryClient()
  const nav = useNavigate()
  const { setDatasetId } = useApp()
  const [step, setStep] = useState(0)
  const [upload, setUpload] = useState<UploadResp | null>(null)
  const [fileName, setFileName] = useState<string | null>(null)
  const [mapping, setMapping] = useState<Mapping | null>(null)
  const [levels, setLevels] = useState<Record<string, 'case' | 'event'>>({})
  const [name, setName] = useState('')
  const [process, setProcess] = useState('')
  const [dropDup, setDropDup] = useState(true)
  const [drag, setDrag] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  const file = upload?.files.find((f) => f.name === fileName) ?? null

  const doUpload = useMutation({
    mutationFn: async (files: FileList) => {
      const fd = new FormData()
      Array.from(files).forEach((f) => fd.append('files', f))
      return api.post<UploadResp>('/api/uploads', fd)
    },
    onSuccess: (r) => {
      setUpload(r)
      const main = r.files.find((f) => f.kind === 'eventlog') ?? r.files[0]
      pickFile(main)
      setStep(1)
    },
  })

  const toRaw = useMutation({
    mutationFn: () => api.post<{ id: string }>(`/api/rawsets/from-upload/${upload!.upload_id}`, {}),
    onSuccess: async (r) => {
      await qc.invalidateQueries({ queryKey: ['rawsets'] })
      nav(`/data/sap?raw=${r.id}`)
    },
  })

  function pickFile(f: UploadedFile) {
    setFileName(f.name)
    setMapping(f.suggested_mapping)
    setLevels({})
    setName(f.name.replace(/\.(csv|xlsx|xls|txt|tsv)$/i, ''))
    const m = f.name.match(/\b(P2P|MTO|O2C|OTC|PTP|R2R|H2R)\b/i)
    setProcess(m ? m[1].toUpperCase() : '')
  }

  // debounce mapping changes before re-analysing
  const [debounced, setDebounced] = useState(mapping)
  useEffect(() => {
    const id = setTimeout(() => setDebounced(mapping), 250)
    return () => clearTimeout(id)
  }, [mapping])

  const analysis = useQuery({
    queryKey: ['analyze', upload?.upload_id, fileName, debounced],
    queryFn: () => api.post<Analysis>(`/api/uploads/${upload!.upload_id}/analyze`, { file: fileName, mapping: debounced }),
    enabled: !!upload && !!fileName && !!debounced && step >= 1,
    placeholderData: (p) => p,
  })

  const doImport = useMutation({
    mutationFn: () =>
      api.post<{ dataset_id: string; cases: number; events: number }>(`/api/uploads/${upload!.upload_id}/import`, {
        file: fileName,
        mapping,
        name: name || fileName,
        process: process || null,
        attribute_levels: levels,
        drop_duplicates: dropDup,
      }),
    onSuccess: async (r) => {
      await qc.invalidateQueries({ queryKey: ['datasets'] })
      setDatasetId(r.dataset_id)
      onDone?.()
      nav(`/data?ds=${r.dataset_id}`)
    },
  })

  const profile = analysis.data?.attributes ?? []
  const errs = analysis.data?.errors ?? []
  const quality = analysis.data?.quality
  const usedCols = useMemo(() => new Set(ROLES.map((r) => mapping?.[r]).filter(Boolean) as string[]), [mapping])

  function setRole(role: (typeof ROLES)[number], col: string | null) {
    if (!mapping || !file) return
    const next = { ...mapping, [role]: col }
    const used = new Set(ROLES.map((r) => next[r]).filter(Boolean))
    // columns freed from a role become attributes again; columns taken by a role stop being attributes
    next.attributes = file.columns.filter((c) => !used.has(c) && (mapping.attributes.includes(c) || c === mapping[role]))
    setMapping(next)
  }

  const errText = (e: string) => {
    const [code, arg] = e.split(':')
    return t(`up.err.${code}`, { role: arg ? (t(`up.role.${arg}`) !== `up.role.${arg}` ? t(`up.role.${arg}`) : arg) : '' })
  }

  const steps = [t('up.step.file'), t('up.step.map'), t('up.step.quality'), t('up.step.import')]

  return (
    <div className="flex flex-col gap-4">
      <ol className="flex flex-wrap items-center gap-2" aria-label="Steps">
        {steps.map((s, i) => (
          <li key={s} className="flex items-center gap-2">
            <span
              aria-current={i === step ? 'step' : undefined}
              className={clsx(
                'inline-flex h-7 items-center gap-1.5 rounded-full px-3 text-[0.9em]',
                i === step ? 'bg-accent text-accent-fg' : i < step ? 'bg-accent-soft text-accent' : 'bg-surface-2 text-muted',
              )}
            >
              {i < step ? <Check size={14} aria-hidden /> : <span className="tabular">{i + 1}</span>}
              {s}
            </span>
            {i < steps.length - 1 && <ChevronRight size={14} className="text-muted" aria-hidden />}
          </li>
        ))}
      </ol>

      {step === 0 && (
        <Card>
          <div
            onDragOver={(e) => { e.preventDefault(); setDrag(true) }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e) => { e.preventDefault(); setDrag(false); if (e.dataTransfer.files.length) doUpload.mutate(e.dataTransfer.files) }}
            className={clsx('flex flex-col items-center gap-3 rounded-xl border-2 border-dashed px-6 py-12 text-center', drag ? 'border-accent bg-accent-soft' : 'border-line')}
          >
            <Upload size={32} className="text-muted" aria-hidden />
            <button className="font-medium text-accent underline-offset-2 hover:underline" onClick={() => inputRef.current?.click()}>
              {t('up.drop')}
            </button>
            <p className="max-w-xl text-muted">{t('up.dropHint')}</p>
            <input ref={inputRef} type="file" multiple accept=".csv,.txt,.tsv,.xlsx,.xls" className="sr-only" onChange={(e) => e.target.files?.length && doUpload.mutate(e.target.files)} aria-label={t('up.drop')} />
            {doUpload.isPending && <Spinner label={t('up.uploading')} />}
            {doUpload.error && <ErrorBox error={doUpload.error} />}
          </div>
        </Card>
      )}

      {step >= 1 && upload && file && mapping && (
        <>
          {upload.files.length > 1 && (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-muted">{t('up.file')}:</span>
              {upload.files.map((f) => (
                <button key={f.name} onClick={() => pickFile(f)} className={clsx('inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1', f.name === fileName ? 'border-accent bg-accent-soft' : 'border-line')}>
                  <FileSpreadsheet size={14} aria-hidden /> {f.name}
                  {f.sap_table && <Badge tone="info" icon={false}>{f.sap_table}</Badge>}
                </button>
              ))}
            </div>
          )}
          {upload.errors.map((e) => (
            <ErrorBox key={e.name} error={`${e.name}: ${e.error}`} />
          ))}
          {file.sap_table && (
            <div className="flex items-start gap-2 rounded-lg border border-line bg-surface-2 p-3">
              <Info size={18} className="mt-0.5 shrink-0 text-accent" aria-hidden />
              <span className="flex-1">{t('up.sapTable', { file: file.name, table: file.sap_table })}</span>
              <Button size="sm" icon={<Table2 size={15} />} disabled={toRaw.isPending} onClick={() => toRaw.mutate()}>{t('raw.fromUpload')}</Button>
            </div>
          )}
        </>
      )}

      {step === 1 && file && mapping && (
        <>
          <Card title={t('up.preview', { n: file.preview.length, total: fmtNumber(file.rows, lang) })} bodyClass="p-0">
            <div className="max-h-72 overflow-auto">
              <table className="w-full text-left text-[0.9em]">
                <thead className="sticky top-0 bg-surface-2">
                  <tr>
                    {file.columns.map((c) => {
                      const role = ROLES.find((r) => mapping[r] === c)
                      return (
                        <th key={c} scope="col" className="whitespace-nowrap border-b border-line px-3 py-2 font-medium">
                          <div>{c}</div>
                          <div className={clsx('text-[0.85em] font-normal', role ? 'text-accent' : 'text-muted')}>
                            {role ? t(`up.role.${role}`) : mapping.attributes.includes(c) ? t('up.attributes') : '—'}
                          </div>
                        </th>
                      )
                    })}
                  </tr>
                </thead>
                <tbody>
                  {file.preview.map((r, i) => (
                    <tr key={i} className="border-b border-line last:border-0">
                      {file.columns.map((c) => (
                        <td key={c} className="whitespace-nowrap px-3 py-1 text-muted">{r[c] ?? ''}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <Card title={t('up.step.map')}>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {ROLES.map((role) => (
                <Field key={role} label={`${t(`up.role.${role}`)} (${REQUIRED.has(role) ? t('up.required') : t('up.optional')})`}>
                  <select
                    value={mapping[role] ?? ''}
                    onChange={(e) => setRole(role, e.target.value || null)}
                    className={clsx(inputCls, REQUIRED.has(role) && !mapping[role] && 'border-bad')}
                    aria-required={REQUIRED.has(role)}
                  >
                    <option value="">{t('up.notMapped')}</option>
                    {file.columns.map((c) => (
                      <option key={c} value={c} disabled={usedCols.has(c) && mapping[role] !== c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </Field>
              ))}
            </div>
            {errs.length > 0 && (
              <ul className="mt-3 flex flex-col gap-1" role="alert">
                {errs.map((e) => (
                  <li key={e}><Badge tone="bad">{errText(e)}</Badge></li>
                ))}
              </ul>
            )}
          </Card>

          <Card title={t('up.attributes')}>
            <p className="mb-3 text-muted">{t('up.attrHelp')}</p>
            {analysis.isFetching && !profile.length ? (
              <Loading />
            ) : (
              <div className="overflow-auto rounded-lg border border-line">
                <table className="w-full text-left">
                  <thead className="bg-surface-2 text-muted">
                    <tr>
                      <th scope="col" className="px-3 py-2 font-medium">{t('up.include')}</th>
                      <th scope="col" className="px-3 py-2 font-medium">{t('up.column')}</th>
                      <th scope="col" className="px-3 py-2 font-medium">{t('up.level')}</th>
                      <th scope="col" className="px-3 py-2 font-medium">{t('up.type')}</th>
                      <th scope="col" className="px-3 py-2 font-medium">{t('up.distinct')}</th>
                      <th scope="col" className="px-3 py-2 font-medium">{t('up.examples')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {file.columns
                      .filter((c) => !usedCols.has(c))
                      .map((c) => {
                        const p = profile.find((x) => x.column === c)
                        const included = mapping.attributes.includes(c)
                        const level = levels[c] ?? p?.level ?? 'case'
                        return (
                          <tr key={c} className="border-t border-line">
                            <td className="px-3 py-1.5">
                              <input
                                type="checkbox"
                                checked={included}
                                aria-label={`${t('up.include')} ${c}`}
                                className="accent-[var(--accent)]"
                                onChange={(e) => setMapping({ ...mapping, attributes: e.target.checked ? [...mapping.attributes, c] : mapping.attributes.filter((x) => x !== c) })}
                              />
                            </td>
                            <td className="px-3 py-1.5 font-medium">{c}</td>
                            <td className="px-3 py-1.5">
                              <select value={level} disabled={!included} onChange={(e) => setLevels({ ...levels, [c]: e.target.value as 'case' | 'event' })} className="h-8 rounded-md border border-line bg-surface px-1.5" aria-label={`${t('up.level')} ${c}`}>
                                <option value="case">{t('up.level.case')}</option>
                                <option value="event">{t('up.level.event')}</option>
                              </select>
                              {p && <span className="ml-2 text-[0.85em] text-muted">{t('up.constant', { p: fmtPct(p.case_constant_share, lang) })}</span>}
                            </td>
                            <td className="px-3 py-1.5 text-muted">{p ? t(`up.type.${p.type}`) : ''}</td>
                            <td className="tabular px-3 py-1.5 text-muted">{p ? fmtNumber(p.distinct, lang) : ''}</td>
                            <td className="max-w-80 truncate px-3 py-1.5 text-muted">{p?.examples.join(', ')}</td>
                          </tr>
                        )
                      })}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </>
      )}

      {step === 2 && (
        <Card title={t('data.quality')}>
          {analysis.isFetching && !quality && <Loading label={t('up.analyzing')} />}
          {analysis.error && <ErrorBox error={analysis.error} />}
          {quality && <QualityReportView q={quality} />}
        </Card>
      )}

      {step === 3 && quality && (
        <Card title={t('up.step.import')}>
          <div className="grid max-w-2xl grid-cols-1 gap-4 sm:grid-cols-2">
            <Field label={t('up.datasetName')}>
              <input value={name} onChange={(e) => setName(e.target.value)} className={inputCls} />
            </Field>
            <Field label={t('up.processLabel')}>
              <input value={process} onChange={(e) => setProcess(e.target.value)} className={inputCls} placeholder="P2P" />
            </Field>
            <label className="flex items-center gap-2 sm:col-span-2">
              <input type="checkbox" checked={dropDup} onChange={(e) => setDropDup(e.target.checked)} className="accent-[var(--accent)]" />
              {t('up.dropDup')}
            </label>
          </div>
          {doImport.error && <div className="mt-3"><ErrorBox error={doImport.error} /></div>}
        </Card>
      )}

      {step >= 1 && (
        <div className="flex items-center justify-between">
          <Button onClick={() => setStep(step - 1)} disabled={doImport.isPending}>{t('g.back')}</Button>
          {step < 3 ? (
            <Button variant="primary" disabled={errs.length > 0 || !analysis.data || (step === 2 && !quality?.importable)} onClick={() => setStep(step + 1)}>
              {t('g.next')}
            </Button>
          ) : (
            <Button variant="primary" disabled={!quality?.importable || doImport.isPending} onClick={() => doImport.mutate()} icon={doImport.isPending ? undefined : <Check size={16} />}>
              {doImport.isPending ? t('up.importing') : t('up.import', { n: fmtNumber(quality?.events ?? 0, lang) })}
            </Button>
          )}
        </div>
      )}
      {step === 2 && quality && !quality.importable && <ErrorBox error={t('up.notImportable')} />}
    </div>
  )
}
