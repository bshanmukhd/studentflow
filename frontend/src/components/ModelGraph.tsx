import dagre from '@dagrejs/dagre'
import {
  Controls, Handle, MarkerType, Position, ReactFlow, ReactFlowProvider, useReactFlow,
  type Edge, type Node, type NodeProps,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import clsx from 'clsx'
import { Check, X } from 'lucide-react'
import { memo, useEffect, useMemo, useRef } from 'react'
import type { ModelFlow, ModelNode } from '../lib/api'
import { fmtNumber } from '../lib/format'
import { useI18n, type Lang } from '../lib/i18n'
import { useDark } from '../lib/useDark'

export type StepStat = { done: number; missing: number }
type Data = { n: ModelNode; stat?: StepStat; lang: Lang; t: (k: string, v?: Record<string, string | number>) => string; onClick?: (label: string) => void }

const SIZE: Record<string, [number, number]> = { task: [156, 64], start: [30, 30], end: [30, 30], event: [30, 30] }
const size = (type: string) => SIZE[type] ?? [42, 42]

const ModelNodeView = memo(function ModelNodeView({ data }: NodeProps<Node<Data>>) {
  const { n, stat, lang, t, onClick } = data
  const handles = (
    <>
      <Handle type="target" position={Position.Left} className="!opacity-0" />
      <Handle type="source" position={Position.Right} className="!opacity-0" />
    </>
  )
  if (n.type === 'task') {
    const label = stat ? t('cf.nodeLabel', { name: n.name, done: stat.done, missing: stat.missing }) : n.name
    return (
      <button
        type="button"
        onClick={() => onClick?.(n.name)}
        aria-label={label}
        title={label}
        className={clsx('flex h-[64px] w-[156px] flex-col justify-center rounded-lg border bg-surface px-2 text-left shadow-sm hover:border-accent',
          stat && stat.missing > 0 ? 'border-bad/60' : 'border-line')}
      >
        {handles}
        <span className="line-clamp-2 text-[12px] font-medium leading-tight text-ink">{n.name}</span>
        {stat && (
          <span className="tabular mt-1 flex items-center gap-2 text-[11px]">
            <span className="inline-flex items-center gap-0.5 text-ok"><Check size={11} aria-hidden />{fmtNumber(stat.done, lang)}</span>
            {stat.missing > 0 && <span className="inline-flex items-center gap-0.5 text-bad"><X size={11} aria-hidden />{fmtNumber(stat.missing, lang)}</span>}
          </span>
        )}
      </button>
    )
  }
  if (n.type === 'start' || n.type === 'end' || n.type === 'event') {
    return (
      <div title={n.name || n.type} className={clsx('h-[30px] w-[30px] rounded-full bg-surface', n.type === 'end' ? 'border-[3px] border-ink' : 'border-2 border-muted')}>
        {handles}
        <span className="sr-only">{n.name || n.type}</span>
      </div>
    )
  }
  const sym = n.type === 'and' ? '+' : n.type === 'or' ? '○' : '×'
  return (
    <div className="relative h-[42px] w-[42px]" title={n.name || undefined}>
      {handles}
      <div className="absolute inset-[6px] rotate-45 rounded-[3px] border-2 border-muted bg-surface" />
      <span className="absolute inset-0 flex items-center justify-center text-[15px] font-semibold text-muted" aria-hidden>{sym}</span>
      <span className="sr-only">{n.name || n.type}</span>
    </div>
  )
})

const nodeTypes = { model: ModelNodeView }
const MIN_READABLE = 0.8

type Props = { nodes: ModelNode[]; flows: ModelFlow[]; stats?: Record<string, StepStat>; onTask?: (label: string) => void; height?: number }

function Inner({ nodes, flows, stats, onTask, height: maxH = 300 }: Props) {
  const { t, lang } = useI18n()
  const dark = useDark()
  const rf = useReactFlow()
  const box = useRef<HTMLDivElement>(null)

  const laid = useMemo(() => {
    const g = new dagre.graphlib.Graph()
    g.setGraph({ rankdir: 'LR', nodesep: 26, ranksep: 34, marginx: 10, marginy: 10 })
    g.setDefaultEdgeLabel(() => ({}))
    for (const n of nodes) {
      const [w, h] = size(n.type)
      g.setNode(n.id, { width: w, height: h })
    }
    for (const f of flows) g.setEdge(f.source, f.target)
    dagre.layout(g)
    const gi = g.graph()
    return { g, width: gi.width ?? 0, height: gi.height ?? 0 }
  }, [nodes, flows])
  // as tall as the drawing at a readable zoom, plus room for the zoom buttons
  const height = Math.min(maxH, Math.max(150, Math.round(laid.height * MIN_READABLE) + 70))

  const rfNodes = useMemo<Node<Data>[]>(
    () =>
      nodes.map((n) => {
        const p = laid.g.node(n.id)
        const [w, h] = size(n.type)
        return {
          id: n.id, type: 'model', position: { x: p.x - w / 2, y: p.y - h / 2 }, width: w, height: h,
          draggable: false, selectable: false,
          data: { n, stat: n.type === 'task' ? stats?.[n.name] : undefined, lang, t, onClick: onTask },
        }
      }),
    [nodes, laid, stats, lang, t, onTask],
  )
  const rfEdges = useMemo<Edge[]>(
    () =>
      flows.map((f) => ({
        id: f.id, source: f.source, target: f.target, type: 'smoothstep', label: f.name || undefined,
        markerEnd: { type: MarkerType.ArrowClosed, width: 16, height: 16 },
        style: { strokeWidth: 1.5 },
        labelBgPadding: [4, 2] as [number, number],
        labelStyle: { fontSize: 11 },
      })),
    [flows],
  )

  useEffect(() => {
    const id = requestAnimationFrame(() => {
      const W = box.current?.clientWidth ?? 800
      const H = height
      const fit = Math.min(W / (laid.width + 20), H / (laid.height + 20), 1.1)
      const zoom = Math.max(fit, MIN_READABLE)
      const x = fit >= MIN_READABLE ? (W - laid.width * zoom) / 2 : 8
      rf.setViewport({ x, y: Math.max(8, (H - 44 - laid.height * zoom) / 2), zoom })
    })
    return () => cancelAnimationFrame(id)
  }, [laid, rf, height])

  return (
    <div ref={box} style={{ height }} className="rounded-lg border border-line bg-bg">
      <ReactFlow
        nodes={rfNodes}
        edges={rfEdges}
        nodeTypes={nodeTypes}
        forceColorMode={dark ? 'dark' : 'light'}
        nodesConnectable={false}
        panOnScroll
        zoomOnPinch
        minZoom={0.3}
        maxZoom={2}
      >
        <Controls showInteractive={false} position="bottom-left" orientation="horizontal" />
      </ReactFlow>
    </div>
  )
}

export function ModelGraph(props: Props) {
  return (
    <ReactFlowProvider>
      <Inner {...props} />
    </ReactFlowProvider>
  )
}
