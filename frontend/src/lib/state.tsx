import { useQuery, useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, type Dataset, type Options } from './api'

/** Global filter spec; mirrors backend/src/studentflow/filters.py. */
export type Filters = {
  from?: string
  to?: string
  semesters?: string[]
  students?: string[]
  variants?: number[]
  has?: string[]
  not_has?: string[]
  attrs?: Record<string, string[]>
  cases?: string[]
  edge?: [string, string]
  instructor?: 'exclude' | 'only' | 'include'
  status?: 'complete' | 'incomplete'
  conformance?: 'fit' | 'deviating'
  conds?: { label: string; cond: unknown }[]
}

type Ctx = {
  datasets: Dataset[]
  datasetsLoading: boolean
  dataset: Dataset | null
  setDatasetId: (id: string | null) => void
  options: Options | undefined
  filters: Filters
  setFilters: (f: Filters | ((prev: Filters) => Filters)) => void
  openCase: (id: string | null) => void
  caseId: string | null
}

const AppState = createContext<Ctx | null>(null)

export function AppStateProvider({ children }: { children: ReactNode }) {
  const [params, setParams] = useSearchParams()
  const [dsId, setDsId] = useState<string | null>(() => params.get('ds') || localStorage.getItem('sf-dataset'))
  const qc = useQueryClient()

  // polled: live SAP loads (manual or scheduled) add datasets while the app is open
  const dsQuery = useQuery({ queryKey: ['datasets'], queryFn: () => api.get<Dataset[]>('/api/datasets'), refetchInterval: 30_000 })
  const datasets = useMemo(() => dsQuery.data ?? [], [dsQuery.data])
  const dataset = datasets.find((d) => d.id === dsId) ?? datasets[0] ?? null

  useEffect(() => {
    if (dataset && dataset.id !== dsId) setDsId(dataset.id)
  }, [dataset, dsId])

  const options = useQuery({
    queryKey: ['options', dataset?.id],
    queryFn: () => api.get<Options>(`/api/datasets/${dataset!.id}/options`),
    enabled: !!dataset,
    staleTime: 60_000,
  }).data

  const filters: Filters = useMemo(() => {
    try {
      return JSON.parse(params.get('f') || '{}')
    } catch {
      return {}
    }
  }, [params])

  const setFilters = useCallback(
    (f: Filters | ((prev: Filters) => Filters)) => {
      setParams(
        (prev) => {
          const cur = (() => {
            try {
              return JSON.parse(prev.get('f') || '{}')
            } catch {
              return {}
            }
          })()
          const next = typeof f === 'function' ? f(cur) : f
          const p = new URLSearchParams(prev)
          const clean = Object.fromEntries(Object.entries(next).filter(([, v]) => v !== undefined && !(Array.isArray(v) && !v.length)))
          if (Object.keys(clean).length) p.set('f', JSON.stringify(clean))
          else p.delete('f')
          return p
        },
        { replace: false },
      )
    },
    [setParams],
  )

  const setDatasetId = useCallback(
    (id: string | null) => {
      if (id) localStorage.setItem('sf-dataset', id)
      else localStorage.removeItem('sf-dataset')
      setDsId(id)
      setParams((prev) => {
        const p = new URLSearchParams(prev)
        p.delete('f')
        p.delete('case')
        if (id) p.set('ds', id)
        else p.delete('ds')
        return p
      })
      qc.invalidateQueries({ queryKey: ['options'] })
    },
    [qc, setParams],
  )

  const caseId = params.get('case')
  const openCase = useCallback(
    (id: string | null) =>
      setParams((prev) => {
        const p = new URLSearchParams(prev)
        if (id) p.set('case', id)
        else p.delete('case')
        return p
      }),
    [setParams],
  )

  const value = useMemo(
    () => ({ datasets, datasetsLoading: dsQuery.isLoading, dataset, setDatasetId, options, filters, setFilters, openCase, caseId }),
    [datasets, dsQuery.isLoading, dataset, setDatasetId, options, filters, setFilters, openCase, caseId],
  )
  return <AppState.Provider value={value}>{children}</AppState.Provider>
}

// eslint-disable-next-line react-refresh/only-export-components
export function useApp(): Ctx {
  const c = useContext(AppState)
  if (!c) throw new Error('AppStateProvider missing')
  return c
}

/** Number of active filter conditions (for badges). */
// eslint-disable-next-line react-refresh/only-export-components
export function countFilters(f: Filters): number {
  let n = 0
  for (const [k, v] of Object.entries(f)) {
    if (v === undefined || v === null || v === '') continue
    if (k === 'attrs') n += Object.values(v as Record<string, string[]>).filter((x) => x.length).length
    else if (Array.isArray(v)) n += v.length ? 1 : 0
    else n += 1
  }
  return n
}

/** Combine global filters with a drill-down filter; list conditions are added, not replaced. */
// eslint-disable-next-line react-refresh/only-export-components
export function mergeFilters(a: Filters, b: Filters): Filters {
  const out: Filters = { ...a, ...b }
  for (const k of ['has', 'not_has'] as const) {
    if (a[k] || b[k]) out[k] = Array.from(new Set([...(a[k] ?? []), ...(b[k] ?? [])]))
  }
  if (a.attrs || b.attrs) out.attrs = { ...(a.attrs ?? {}), ...(b.attrs ?? {}) }
  if (a.conds || b.conds) out.conds = [...(a.conds ?? []), ...(b.conds ?? []).filter((c) => !(a.conds ?? []).some((x) => x.label === c.label))]
  return out
}
