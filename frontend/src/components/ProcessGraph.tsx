import {
  BaseEdge, Controls, EdgeLabelRenderer, Handle, Position, ReactFlow, ReactFlowProvider, useReactFlow,
  type Edge, type EdgeProps, type Node, type NodeProps,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import clsx from 'clsx'
import { Play, Repeat, Square } from 'lucide-react'
import { memo, useEffect, useMemo } from 'react'
import type { Dfg } from '../lib/api'
import { durationColor, layout, smoothPath, strokeWidth, type LaidEdge, type LaidNode } from '../lib/dfgLayout'
import { fmtDuration, fmtNumber } from '../lib/format'
import { useI18n, type Lang } from '../lib/i18n'
import { useDark } from '../lib/useDark'

export type MapMode = 'frequency' | 'performance'
export type Selection = { kind: 'node'; id: string } | { kind: 'edge'; source: string; target: string } | null

type NodeData = { n: LaidNode; mode: MapMode; happyOn: boolean; inHappy: boolean; selected: boolean; lang: Lang; t: (k: string, v?: Record<string, string | number>) => string }
type EdgeData = { e: LaidEdge; markerId: string; mode: MapMode; color: string; width: number; happyOn: boolean; selected: boolean; lang: Lang; t: NodeData['t'] }

const ActivityNode = memo(function ActivityNode({ data }: NodeProps<Node<NodeData>>) {
  const { n, mode, happyOn, inHappy, selected, lang, t } = data
  if (n.kind !== 'activity') {
    return (
      <div className="flex h-[30px] w-[30px] items-center justify-center rounded-full border-2 border-muted bg-surface text-muted" title={n.kind === 'start' ? t('map.start') : t('map.end')}>
        <Handle type="target" position={Position.Top} className="!opacity-0" />
        {n.kind === 'start' ? <Play size={12} aria-hidden /> : <Square size={11} aria-hidden />}
        <span className="sr-only">{n.kind === 'start' ? t('map.start') : t('map.end')}</span>
        <Handle type="source" position={Position.Bottom} className="!opacity-0" />
      </div>
    )
  }
  const dim = happyOn && !inHappy
  return (
    <div
      style={{ width: n.w, height: n.h }}
      className={clsx(
        'relative flex flex-col justify-center rounded-lg border bg-surface px-2.5 text-left text-[13px] shadow-sm transition-opacity',
        selected ? 'border-accent ring-2 ring-accent/40' : happyOn && inHappy ? 'border-accent border-2' : 'border-line',
        dim && 'opacity-45',
      )}
      title={`${n.id}\n${t('map.tipNode', { events: fmtNumber(n.events, lang), cases: fmtNumber(n.cases, lang) })}`}
    >
      <Handle type="target" position={Position.Top} className="!opacity-0" />
      <div className="truncate font-medium leading-tight text-ink">{n.id}</div>
      <div className="tabular text-[0.85em] text-muted">
        {mode === 'frequency' ? t('map.nodeFreq', { n: fmtNumber(n.events, lang) }) : t('map.nodeCases', { n: fmtNumber(n.cases, lang) })}
      </div>
      {n.selfLoop && (
        <span
          className="tabular absolute -right-2 -top-2.5 inline-flex items-center gap-0.5 rounded-full border border-line bg-surface-2 px-1.5 text-[0.75em] text-muted"
          title={t('map.loop', { n: fmtNumber(n.selfLoop.count, lang), d: fmtDuration(n.selfLoop.median_s, lang) })}
        >
          <Repeat size={10} aria-hidden />
          {mode === 'frequency' ? fmtNumber(n.selfLoop.count, lang) : fmtDuration(n.selfLoop.median_s, lang)}
        </span>
      )}
      <Handle type="source" position={Position.Bottom} className="!opacity-0" />
    </div>
  )
})

const DfgEdgeView = memo(function DfgEdgeView({ id, data }: EdgeProps<Edge<EdgeData>>) {
  if (!data) return null
  const { e, markerId, mode, color, width, happyOn, selected, lang, t } = data
  const dim = happyOn && !e.happy
  const terminal = e.source === '__start__' || e.target === '__end__'
  const label = mode === 'frequency' ? fmtNumber(e.count, lang) : terminal ? '' : fmtDuration(e.median_s, lang)
  const tip = t('map.tipEdge', {
    s: e.source === '__start__' ? t('map.start') : e.source,
    t: e.target === '__end__' ? t('map.end') : e.target,
    n: fmtNumber(e.count, lang),
    c: fmtNumber(e.cases, lang),
    d: terminal ? '–' : fmtDuration(e.median_s, lang),
  })
  return (
    <>
      {/* own marker per edge: React Flow's generated marker ids contain '#' from the colour */}
      <defs>
        <marker id={markerId} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="11" markerHeight="11" markerUnits="userSpaceOnUse" orient="auto-start-reverse">
          <path d="M0,0 L10,5 L0,10 z" fill={color} opacity={dim ? 0.25 : 1} />
        </marker>
      </defs>
      <BaseEdge
        id={id}
        path={smoothPath(e.points)}
        markerEnd={`url(#${markerId})`}
        interactionWidth={Math.max(14, width + 8)}
        style={{
          stroke: color,
          strokeWidth: selected ? width + 1.5 : width,
          opacity: dim ? 0.25 : 1,
          strokeDasharray: terminal ? '4 4' : undefined,
        }}
      />
      {label && (
        <EdgeLabelRenderer>
          <div
            title={tip}
            style={{ transform: `translate(-50%, -50%) translate(${e.label.x}px, ${e.label.y}px)`, opacity: dim ? 0.35 : 1 }}
            className={clsx(
              'nodrag nopan tabular pointer-events-auto absolute cursor-pointer rounded-md border bg-surface px-1.5 text-[11px] leading-[18px]',
              selected ? 'border-accent font-semibold text-ink' : e.happy && happyOn ? 'border-accent text-ink' : 'border-line text-muted',
            )}
          >
            {label}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  )
})

const MIN_READABLE = 0.72
const nodeTypes = { activity: ActivityNode }
const edgeTypes = { dfg: DfgEdgeView }

/** `highlight`: activities to emphasise (the rest is dimmed, like outside the happy path). */
type Props = { dfg: Dfg; mode: MapMode; pathPct: number; happyOn: boolean; selection: Selection; onSelect: (s: Selection) => void; highlight?: Set<string> | null }

function Inner({ dfg, mode, pathPct, happyOn, selection, onSelect, highlight }: Props) {
  const { t, lang } = useI18n()
  const dark = useDark()
  const rf = useReactFlow()
  const laid = useMemo(() => layout(dfg, pathPct), [dfg, pathPct])
  const happySet = useMemo(() => new Set(dfg.happy_path), [dfg.happy_path])

  const { nodes, edges } = useMemo(() => {
    const real = laid.edges.filter((e) => e.median_s !== null)
    const min = Math.min(...real.map((e) => e.median_s as number), Infinity)
    const max = Math.max(...real.map((e) => e.median_s as number), 0)
    const maxCount = Math.max(...laid.edges.map((e) => e.count), 1)
    const nodes: Node<NodeData>[] = laid.nodes.map((n) => ({
      id: n.id,
      type: 'activity',
      position: { x: n.x - n.w / 2, y: n.y - n.h / 2 },
      width: n.w,
      height: n.h,
      data: {
        n, mode, lang, t, happyOn: happyOn || !!highlight,
        inHappy: (highlight ? highlight.has(n.id) : happySet.has(n.id)) || n.kind !== 'activity',
        selected: selection?.kind === 'node' && selection.id === n.id,
      },
      draggable: false,
      selectable: n.kind === 'activity',
    }))
    const edges: Edge<EdgeData>[] = laid.edges.map((e, i) => {
      const terminal = e.source === '__start__' || e.target === '__end__'
      const color = terminal ? (dark ? '#6b7785' : '#9aa5b1') : durationColor(e.median_s, min, max, dark)
      return {
        id: e.id,
        source: e.source,
        target: e.target,
        type: 'dfg',
        data: {
          e: highlight ? { ...e, happy: highlight.has(e.source) && highlight.has(e.target) } : e,
          markerId: `sf-arrow-${i}`, mode, color, happyOn: happyOn || !!highlight, lang, t,
          width: strokeWidth(e.count, maxCount),
          selected: selection?.kind === 'edge' && selection.source === e.source && selection.target === e.target,
        },
        selectable: !terminal,
      }
    })
    return { nodes, edges }
  }, [laid, mode, happyOn, selection, dark, lang, t, happySet, highlight])

  // Fit the whole map if it stays readable; otherwise keep a readable zoom, anchored at the
  // process start, and let the user scroll down (mouse wheel pans vertically).
  useEffect(() => {
    const id = requestAnimationFrame(() => {
      const el = document.querySelector('.react-flow') as HTMLElement | null
      if (!el || !laid.width) return
      const W = el.clientWidth
      const H = el.clientHeight
      const fit = Math.min(W / (laid.width + 40), H / (laid.height + 40), 1.1)
      const zoom = Math.max(fit, MIN_READABLE)
      const x = (W - laid.width * zoom) / 2
      const y = fit >= MIN_READABLE ? (H - laid.height * zoom) / 2 : 12
      rf.setViewport({ x, y, zoom }, { duration: 200 })
    })
    return () => cancelAnimationFrame(id)
  }, [laid, rf])

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      edgeTypes={edgeTypes}
      forceColorMode={dark ? 'dark' : 'light'}
      panOnScroll
      zoomOnPinch
      minZoom={0.15}
      maxZoom={2.5}
      nodesConnectable={false}
      nodesDraggable={false}
      elementsSelectable
      onNodeClick={(_, n) => n.id !== '__start__' && n.id !== '__end__' && onSelect({ kind: 'node', id: n.id })}
      onEdgeClick={(_, e) => e.source !== '__start__' && e.target !== '__end__' && onSelect({ kind: 'edge', source: e.source, target: e.target })}
      onPaneClick={() => onSelect(null)}
      style={{ background: 'var(--surface)' }}
    >
      <Controls showInteractive={false} position="bottom-right" />
    </ReactFlow>
  )
}

export function ProcessGraph(props: Props) {
  return (
    <ReactFlowProvider>
      <Inner {...props} />
    </ReactFlowProvider>
  )
}
