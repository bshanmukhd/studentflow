import dagre from '@dagrejs/dagre'
import type { Dfg, DfgEdge, DfgNode } from './api'

export const START = '__start__'
export const END = '__end__'

export type Pt = { x: number; y: number }
export type LaidNode = DfgNode & { x: number; y: number; w: number; h: number; selfLoop: DfgEdge | null; kind: 'activity' | 'start' | 'end' }
export type LaidEdge = DfgEdge & { id: string; points: Pt[]; label: Pt; happy: boolean }

export const happyPairs = (path: string[]): Set<string> => {
  const full = path.length ? [START, ...path, END] : []
  const s = new Set<string>()
  for (let i = 0; i + 1 < full.length; i++) s.add(`${full[i]}\u0000${full[i + 1]}`)
  return s
}
const key = (e: { source: string; target: string }) => `${e.source}\u0000${e.target}`

/**
 * Path coverage: keep the most frequent edges until `pct` of all transitions are shown.
 * So the map never falls apart, each activity also keeps its strongest incoming and
 * outgoing edge, and the happy path is always kept.
 */
export function selectEdges(edges: DfgEdge[], pct: number, happy: Set<string>): DfgEdge[] {
  const sorted = [...edges].sort((a, b) => b.count - a.count)
  const total = sorted.reduce((s, e) => s + e.count, 0) || 1
  const keep = new Set<string>()
  let cum = 0
  for (const e of sorted) {
    if (cum / total >= pct - 1e-9) break
    keep.add(key(e))
    cum += e.count
  }
  const bestIn = new Map<string, DfgEdge>()
  const bestOut = new Map<string, DfgEdge>()
  for (const e of sorted) {
    if (e.source === e.target) continue
    if (!bestOut.has(e.source)) bestOut.set(e.source, e)
    if (!bestIn.has(e.target)) bestIn.set(e.target, e)
  }
  for (const e of [...bestIn.values(), ...bestOut.values()]) keep.add(key(e))
  for (const k of happy) keep.add(k)
  return edges.filter((e) => keep.has(key(e)))
}

const charW = 7.2
export function nodeSize(label: string): { w: number; h: number } {
  return { w: Math.min(250, Math.max(150, label.length * charW + 30)), h: 44 }
}

export function layout(dfg: Dfg, pathPct: number): { nodes: LaidNode[]; edges: LaidEdge[]; width: number; height: number } {
  const happy = happyPairs(dfg.happy_path)
  const shown = selectEdges(dfg.edges, pathPct, happy)
  const g = new dagre.graphlib.Graph({ multigraph: false })
  g.setGraph({ rankdir: 'TB', nodesep: 34, ranksep: 34, edgesep: 16, marginx: 20, marginy: 20 })
  g.setDefaultEdgeLabel(() => ({}))

  const hasStart = shown.some((e) => e.source === START)
  const hasEnd = shown.some((e) => e.target === END)
  if (hasStart) g.setNode(START, { width: 30, height: 30 })
  if (hasEnd) g.setNode(END, { width: 30, height: 30 })
  for (const n of dfg.nodes) {
    const { w, h } = nodeSize(n.id)
    g.setNode(n.id, { width: w, height: h })
  }

  for (const e of shown) {
    if (e.source === e.target) continue
    // weight pulls frequent edges straight; happy path strongest of all
    g.setEdge(e.source, e.target, { weight: happy.has(key(e)) ? 8 : 1 + Math.log10(e.count + 1), minlen: 1 })
  }
  dagre.layout(g)

  const loops = new Map(shown.filter((e) => e.source === e.target).map((e) => [e.source, e]))
  const nodes: LaidNode[] = []
  for (const id of g.nodes()) {
    const p = g.node(id)
    const base = dfg.nodes.find((n) => n.id === id)
    nodes.push({
      ...(base ?? { id, events: 0, cases: 0, starts: 0, ends: 0 }),
      x: p.x, y: p.y, w: p.width, h: p.height,
      selfLoop: loops.get(id) ?? null,
      kind: id === START ? 'start' : id === END ? 'end' : 'activity',
    })
  }
  const edges: LaidEdge[] = []
  for (const e of shown) {
    if (e.source === e.target) continue
    const le = g.edge(e.source, e.target) as { points: Pt[] }
    edges.push({ ...e, id: key(e), points: le.points, label: midpoint(le.points), happy: happy.has(key(e)) })
  }
  const gg = g.graph() as { width?: number; height?: number }
  return { nodes, edges, width: gg.width ?? 0, height: gg.height ?? 0 }
}

/** Point halfway along a polyline (where the edge label goes). */
function midpoint(pts: Pt[]): Pt {
  const seg = pts.slice(1).map((p, i) => Math.hypot(p.x - pts[i].x, p.y - pts[i].y))
  let half = seg.reduce((a, b) => a + b, 0) / 2
  for (let i = 0; i < seg.length; i++) {
    if (half <= seg[i] && seg[i] > 0) {
      const r = half / seg[i]
      return { x: pts[i].x + (pts[i + 1].x - pts[i].x) * r, y: pts[i].y + (pts[i + 1].y - pts[i].y) * r }
    }
    half -= seg[i]
  }
  return pts[0]
}

/** Smooth path through dagre's control points (Catmull-Rom converted to cubic Béziers). */
export function smoothPath(pts: Pt[]): string {
  if (pts.length < 2) return ''
  if (pts.length === 2) return `M${pts[0].x},${pts[0].y}L${pts[1].x},${pts[1].y}`
  let d = `M${pts[0].x},${pts[0].y}`
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[i - 1] ?? pts[i]
    const p1 = pts[i]
    const p2 = pts[i + 1]
    const p3 = pts[i + 2] ?? p2
    const c1 = { x: p1.x + (p2.x - p0.x) / 6, y: p1.y + (p2.y - p0.y) / 6 }
    const c2 = { x: p2.x - (p3.x - p1.x) / 6, y: p2.y - (p3.y - p1.y) / 6 }
    d += `C${c1.x},${c1.y} ${c2.x},${c2.y} ${p2.x},${p2.y}`
  }
  return d
}

/**
 * Duration -> green (fast) ... red (slow), on a log scale between the fastest and slowest
 * visible edge. Steps also darken (light mode) / lighten (dark mode) so order survives
 * colour-vision deficiency; labels and tooltips always carry the actual duration.
 */
const RAMP_LIGHT = ['#2b8a3e', '#74a31c', '#c98a00', '#d9480f', '#b02525']
const RAMP_DARK = ['#69db7c', '#b5e04b', '#ffd43b', '#ff922b', '#ff6b6b']
export function durationColor(s: number | null, min: number, max: number, dark: boolean): string {
  const ramp = dark ? RAMP_DARK : RAMP_LIGHT
  if (s === null || !Number.isFinite(s)) return dark ? '#6b7785' : '#9aa5b1'
  const lo = Math.log10(Math.max(min, 1))
  const hi = Math.log10(Math.max(max, 1))
  const t = hi > lo ? (Math.log10(Math.max(s, 1)) - lo) / (hi - lo) : 0
  return ramp[Math.min(ramp.length - 1, Math.max(0, Math.round(t * (ramp.length - 1))))]
}
export const durationRamp = (dark: boolean) => (dark ? RAMP_DARK : RAMP_LIGHT)

export function strokeWidth(count: number, max: number): number {
  return 1.25 + 6 * (Math.log10(count + 1) / Math.log10(max + 1 || 2))
}
