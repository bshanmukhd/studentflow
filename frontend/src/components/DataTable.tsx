import { flexRender, getCoreRowModel, useReactTable, type ColumnDef, type SortingState } from '@tanstack/react-table'
import clsx from 'clsx'
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight } from 'lucide-react'
import { useI18n } from '../lib/i18n'
import { fmtNumber } from '../lib/format'
import { Button, Loading } from './ui'

type Props<T> = {
  columns: ColumnDef<T, unknown>[]
  rows: T[]
  total: number
  page: number
  size: number
  onPage: (p: number) => void
  sorting?: SortingState
  onSort?: (s: SortingState) => void
  onRowClick?: (row: T) => void
  loading?: boolean
  rowLabel?: (row: T) => string
  dense?: boolean
}

/** Server-paginated, server-sorted table. Rows are keyboard-activatable when clickable. */
export function DataTable<T>({ columns, rows, total, page, size, onPage, sorting, onSort, onRowClick, loading, rowLabel, dense }: Props<T>) {
  const { t, lang } = useI18n()
  const table = useReactTable({
    data: rows,
    columns,
    getCoreRowModel: getCoreRowModel(),
    manualSorting: true,
    manualPagination: true,
    state: { sorting: sorting ?? [] },
    onSortingChange: (u) => onSort?.(typeof u === 'function' ? u(sorting ?? []) : u),
    enableSortingRemoval: false,
  })
  const pages = Math.max(1, Math.ceil(total / size))
  return (
    <div className="flex flex-col">
      <div className="overflow-auto rounded-lg border border-line">
        <table className="w-full border-collapse text-left">
          <thead className="sticky top-0 z-10 bg-surface-2">
            {table.getHeaderGroups().map((hg) => (
              <tr key={hg.id}>
                {hg.headers.map((h) => {
                  const sortable = !!onSort && h.column.getCanSort()
                  const dir = h.column.getIsSorted()
                  return (
                    <th
                      key={h.id}
                      scope="col"
                      aria-sort={dir === 'asc' ? 'ascending' : dir === 'desc' ? 'descending' : undefined}
                      className={clsx('whitespace-nowrap border-b border-line px-3 font-medium text-muted', dense ? 'py-1.5' : 'py-2')}
                    >
                      {sortable ? (
                        <button className="inline-flex items-center gap-1 hover:text-ink" onClick={h.column.getToggleSortingHandler()}>
                          {flexRender(h.column.columnDef.header, h.getContext())}
                          {dir === 'asc' && <ArrowUp size={13} aria-hidden />}
                          {dir === 'desc' && <ArrowDown size={13} aria-hidden />}
                        </button>
                      ) : (
                        flexRender(h.column.columnDef.header, h.getContext())
                      )}
                    </th>
                  )
                })}
              </tr>
            ))}
          </thead>
          <tbody>
            {table.getRowModel().rows.map((r) => (
              <tr
                key={r.id}
                tabIndex={onRowClick ? 0 : undefined}
                aria-label={rowLabel?.(r.original)}
                onClick={() => onRowClick?.(r.original)}
                onKeyDown={(e) => {
                  if (onRowClick && (e.key === 'Enter' || e.key === ' ')) {
                    e.preventDefault()
                    onRowClick(r.original)
                  }
                }}
                className={clsx('border-b border-line last:border-0', onRowClick && 'cursor-pointer hover:bg-surface-2 focus-visible:bg-surface-2')}
              >
                {r.getVisibleCells().map((c) => (
                  <td key={c.id} className={clsx('whitespace-nowrap px-3 align-top', dense ? 'py-1' : 'py-2')}>
                    {flexRender(c.column.columnDef.cell, c.getContext())}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {loading && rows.length === 0 && <Loading />}
      </div>
      <div className="mt-2 flex items-center justify-between text-muted">
        <span className="tabular">{t('g.rows', { n: fmtNumber(total, lang) })}</span>
        <div className="flex items-center gap-2">
          <span className="tabular">{t('g.page', { p: page + 1, n: pages })}</span>
          <Button size="sm" variant="ghost" onClick={() => onPage(page - 1)} disabled={page === 0} aria-label={t('g.prev')} icon={<ChevronLeft size={16} />} />
          <Button size="sm" variant="ghost" onClick={() => onPage(page + 1)} disabled={page + 1 >= pages} aria-label={t('g.nextPage')} icon={<ChevronRight size={16} />} />
        </div>
      </div>
    </div>
  )
}
