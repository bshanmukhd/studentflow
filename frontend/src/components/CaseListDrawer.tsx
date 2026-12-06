import { Filter, X } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { useI18n } from '../lib/i18n'
import { mergeFilters, useApp, type Filters } from '../lib/state'
import { CaseTable } from '../pages/DataPage'
import { Button } from './ui'

export type CaseList = { title: string; filter: Filters } | null

/** Side panel listing the cases behind a number; any chart or tile can open it. */
export function CaseListDrawer({ list, onClose }: { list: CaseList; onClose: () => void }) {
  const { t } = useI18n()
  const { dataset, setFilters, caseId } = useApp()
  const closeRef = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!list) return
    closeRef.current?.focus()
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && !caseId && onClose()
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [list, onClose, caseId])
  if (!list || !dataset) return null
  return (
    <>
      <div className="fixed inset-0 z-30 bg-black/20" onClick={onClose} aria-hidden />
      <aside role="dialog" aria-modal="true" aria-label={list.title} className="fixed inset-y-0 right-0 z-30 flex w-[min(60rem,94vw)] flex-col border-l border-line bg-bg shadow-2xl">
        <header className="flex items-center gap-3 border-b border-line bg-surface px-5 py-3">
          <h2 className="text-lg font-semibold">{list.title}</h2>
          <div className="ml-auto flex items-center gap-2">
            <Button size="sm" icon={<Filter size={14} />} onClick={() => { setFilters((f) => mergeFilters(f, list.filter)); onClose() }}>
              {t('map.apply')}
            </Button>
            <button ref={closeRef} onClick={onClose} className="rounded-lg p-1.5 hover:bg-surface-2" aria-label={t('g.close')}>
              <X size={18} aria-hidden />
            </button>
          </div>
        </header>
        <div className="flex-1 overflow-auto p-4">
          <CaseTable ds={dataset} extra={list.filter} size={25} />
        </div>
      </aside>
    </>
  )
}
