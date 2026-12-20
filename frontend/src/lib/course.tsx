import { useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { AlertTriangle, CheckCircle2, CircleDashed, CircleHelp, CircleSlash, Hourglass, Package, type LucideIcon } from 'lucide-react'
import { useCallback, useState } from 'react'
import { api } from './api'
import { useI18n } from './i18n'

// ---------- types (backend: studentflow/course.py) ----------

export type RunId = 'tutorial' | 'project'
export type CStatus = 'not_started' | 'master_data' | 'in_progress' | 'stuck' | 'complete' | 'complete_issues' | 'unconfirmed'
export type CellState = 'done' | 'issue' | 'missing' | 'partial' | 'not_reached'
export type RunStatus = {
  status: CStatus; done?: number; total?: number; next?: string | null; issues?: number; issue_kinds?: string[]
  last_activity?: string | null; attempts?: number; sales_order?: string; cells?: CellState[]; panels?: Record<PanelId, [number | null, number | null]>; materials?: number; boms?: number
}
export type PanelId = 'movements' | 'operations'
export type MissingTable = { table: string; denied: boolean }
export type StudentRow = { student: string; sid: string | null; label: string | null; group: string; on_roster: boolean | null; runs: Record<RunId, RunStatus> }
export type RunSummary = { confirmed: false } | {
  confirmed: true; pattern: string; counts: Record<string, number>; last_activity: string | null
  most_common_issue: { kind: string; step: string; students: number } | null
}
export type Group = { id: string; name: string; students: StudentRow[]; runs: Record<RunId, RunSummary> }
export type Step = { id: string; label: { en: string; de: string }; short: { en: string; de: string }; tcode: string }
export type Prefix = { prefix: string; materials: number; users: number; sales_orders: number; examples: string[]; run: RunId | null; suggested: RunId | null; tutorial_like: boolean; pattern: string }
export type Discovery = {
  groups: { id: string; name: string; prefixes: Prefix[]; open_runs: RunId[]; unclaimed: string[] }[]
  unknown_users: { prefix: string; users: number; records: number; examples: string[] }[]
  mismatches: { user: string; sales_order: string; material: string; material_sid: string; run: RunId }[]
  unassigned_sales_orders: { group: string; user: string; sales_order: string; material: string | null }[]
  attention: boolean
}
export type Overview = { groups: Group[]; discovery: Discovery; steps: Step[]; stuck_days: number; as_of: string; statuses: CStatus[]; missing_tables: MissingTable[] }
export type Source = { id: string; name: string; created_at: string; live: boolean; sample: boolean; bom: boolean }
export type Issue = { kind: string; step: string; tcode: string; n?: number; before?: string; material?: string; msid?: string; user?: string }
export type Attempt = {
  sales_order: string; material: string; number: number; current: boolean; status: CStatus; done: number; total: number; next: string | null
  created: string | null; last_activity: string | null; mismatch: boolean; bom_known: boolean
  steps: { id: string; state: CellState; n: number; first: string | null; last: string | null; docs: string[] }[]
  issues: Issue[]; timeline: { ts: string | null; kind: string; document: string; material: string | null; ref?: string }[]
  movements: { items: Movement[]; done: number; total: number } | null
  operations: { orders: Order[]; done: number | null; total: number | null }
  tree: { material: string; role: 'finished' | 'assembly' | 'purchased'; level: number; parent: string | null; text: string | null }[]
  map: OrderMap
}
// process map of one sales order (backend: studentflow/ordermap.py)
export type MapDoc = {
  kind: 'so' | 'pr' | 'po' | 'prod' | 'confirm' | 'movement' | 'delivery' | 'billing'; number: string; material: string | null; ts: string | null; user: string | null
  qty?: number | null; unit?: string | null; match?: 'account' | 'material'; date?: string | null; by_mrp?: boolean; po?: string | null
  vendor?: string | null; net?: number | null; gr?: 'received' | 'reversed' | 'open'; delivered?: number | null; status?: string[]
  ops_done?: number | null; ops_total?: number | null; item?: string | null; counter?: string | null; final?: boolean
  state?: 'posted' | 'cancelled' | 'cancellation' | Movement['state']; id?: string; type?: string | null; label?: { en: string; de: string }; ref?: Ref
}
export type OrderMap = { docs: Partial<Record<string, MapDoc[]>>; tcode: Record<string, string> }
// goods movement and operation panels (backend: studentflow/panels.py)
export type Ref = { kind: 'po' | 'order' | 'delivery' | 'so' | 'none'; number: string | null; item: string | null }
export type Movement = {
  id?: string; state: 'posted' | 'initial' | 'reversed' | 'reversal' | 'missing'; type: string; label: { en: string; de: string }; material: string | null
  ref: Ref; step: string | null; tcode?: string; qty?: number | null; unit?: string | null; sloc?: string | null; posted?: string | null; ts?: string | null
  document?: string; user?: string | null; pair?: string | null; duplicate?: boolean
}
export type Operation = {
  id: string; key: string; vornr: string; text: string | null; center: string | null; state: 'confirmed' | 'partial' | 'reversed' | 'open' | 'unknown'
  yield: number; scrap: number; unit: string | null; ts: string | null; user: string | null; late: 'receipt' | 'delivery' | null
  history: { counter: string; final: boolean; cancels: string | null; cancelled: boolean; ts: string | null; user: string | null }[]
}
export type Order = { order: string; material: string | null; qty: number | null; unit: string | null; status: string[]; done: number; total: number; ops: Operation[] }
export type StudentDetail = {
  missing_tables: MissingTable[]
  dataset: string | null
  student: string; label: string | null; group: string; steps: Step[]
  runs: Record<RunId, { summary: RunStatus; attempts: Attempt[]; master: { prefix: string | null; materials: { material: string; text: string | null; beskz: string | null; components: string[] }[]; boms: number } }>
}

export const RUNS: RunId[] = ['tutorial', 'project']
export const STATUSES: CStatus[] = ['not_started', 'master_data', 'in_progress', 'stuck', 'complete', 'complete_issues']

/** One look per status: icon + text + colour, never colour alone. `bar` is the solid fill of the stacked bars. */
export const STATUS: Record<CStatus, { icon: LucideIcon; pill: string; bar: string }> = {
  not_started: { icon: CircleSlash, pill: 'bg-none-soft text-none', bar: 'bg-none-soft ring-1 ring-inset ring-line' },
  master_data: { icon: Package, pill: 'bg-surface-2 text-muted', bar: 'bg-none' },
  in_progress: { icon: CircleDashed, pill: 'bg-accent-soft text-accent', bar: 'bg-accent' },
  stuck: { icon: Hourglass, pill: 'bg-bad-soft text-bad', bar: 'bg-bad' },
  complete: { icon: CheckCircle2, pill: 'bg-ok-soft text-ok', bar: 'bg-ok' },
  complete_issues: { icon: AlertTriangle, pill: 'bg-warn-soft text-warn', bar: 'bg-warn' },
  unconfirmed: { icon: CircleHelp, pill: 'bg-surface-2 text-muted', bar: 'bg-surface-2' },
}

export const CELL: Record<CellState, { glyph: string; cls: string }> = {
  done: { glyph: '✓', cls: 'bg-ok-soft text-ok' },
  issue: { glyph: '⚠', cls: 'bg-warn-soft text-warn' },
  missing: { glyph: '✗', cls: 'bg-bad-soft text-bad' },
  partial: { glyph: '◐', cls: 'bg-accent-soft text-accent' },
  not_reached: { glyph: '–', cls: 'bg-surface-2 text-muted' },
}

// ---------- texts ----------

const T: Record<string, { en: string; de: string }> = {
  'nav': { en: 'Course', de: 'Kurs' },
  'title': { en: 'Course overview', de: 'Kursübersicht' },
  'source': { en: 'Data', de: 'Daten' },
  'noSource': { en: 'No make-to-order data yet', de: 'Noch keine Make-to-Order-Daten' },
  'noSourceBody': { en: 'Load client 101 live (Data → SAP connections, Make-to-Order template) or try the synthetic sample with three groups.', de: 'Lade Mandant 101 live (Daten → SAP-Verbindungen, Vorlage Make-to-Order) oder probiere das synthetische Beispiel mit drei Gruppen.' },
  'loadSample': { en: 'Load synthetic sample', de: 'Synthetisches Beispiel laden' },
  'reloadSample': { en: 'Recreate sample', de: 'Beispiel neu erzeugen' },
  'semester': { en: 'Semester', de: 'Semester' },
  'semesterCurrent': { en: 'Current semester', de: 'Aktuelles Semester' },
  'semesterNote': { en: 'Only the current semester: archiving earlier semesters is not built yet.', de: 'Nur das aktuelle Semester: Archivierung früherer Semester ist noch nicht gebaut.' },
  'allGroups': { en: 'All groups', de: 'Alle Gruppen' },
  'both': { en: 'Both', de: 'Beide' },
  'run.tutorial': { en: 'Tutorial', de: 'Tutorial' },
  'run.project': { en: 'Project', de: 'Projekt' },
  'students': { en: '{n} students', de: '{n} Studierende' },
  'lastActivity': { en: 'Last activity', de: 'Letzte Aktivität' },
  'commonIssue': { en: 'Most common issue', de: 'Häufigstes Problem' },
  'noIssues': { en: 'No issues', de: 'Keine Probleme' },
  'unconfirmed': { en: 'Not analysed: material prefix not confirmed yet', de: 'Nicht ausgewertet: Materialpräfix noch nicht bestätigt' },
  'confirmNow': { en: 'Confirm in Groups & discovery', de: 'Unter Gruppen & Erkennung bestätigen' },
  'banner': { en: 'Some data is not assigned yet: unconfirmed material prefixes, unknown user groups or creator/material mismatches.', de: 'Einige Daten sind noch nicht zugeordnet: unbestätigte Materialpräfixe, unbekannte Benutzergruppen oder Abweichungen zwischen Ersteller und Material.' },
  'openSetup': { en: 'Open Groups & discovery', de: 'Gruppen & Erkennung öffnen' },
  'setup': { en: 'Groups & discovery', de: 'Gruppen & Erkennung' },
  's.not_started': { en: 'Not started', de: 'Nicht begonnen' },
  's.master_data': { en: 'Master data only', de: 'Nur Stammdaten' },
  's.in_progress': { en: 'In progress', de: 'In Bearbeitung' },
  's.stuck': { en: 'Stuck', de: 'Hängt fest' },
  's.complete': { en: 'Complete', de: 'Abgeschlossen' },
  's.complete_issues': { en: 'Complete with issues', de: 'Abgeschlossen mit Problemen' },
  's.unconfirmed': { en: 'Not confirmed', de: 'Nicht bestätigt' },
  'i.wrong_order': { en: 'Wrong order', de: 'Falsche Reihenfolge' },
  'i.repeated': { en: 'Repeated', de: 'Wiederholt' },
  'i.reversed': { en: 'Reversed', de: 'Storniert' },
  'i.cancelled': { en: 'Cancelled confirmation', de: 'Stornierte Rückmeldung' },
  'i.mismatch': { en: 'Creator/material mismatch', de: 'Ersteller/Material passen nicht' },
  'it.wrong_order': { en: '{step} was started before {before}.', de: '{step} wurde vor {before} begonnen.' },
  'it.repeated': { en: '{step}: {n} documents where one was needed.', de: '{step}: {n} Belege, wo einer nötig war.' },
  'it.reversed': { en: '{step}: a posting was reversed or cancelled.', de: '{step}: eine Buchung wurde storniert.' },
  'it.cancelled': { en: '{step}: a confirmation was cancelled.', de: '{step}: eine Rückmeldung wurde storniert.' },
  'it.mismatch': { en: 'Material {material} carries student number {msid}, but {user} created the sales order. It stays with {user}.', de: 'Material {material} trägt die Studierendennummer {msid}, den Kundenauftrag hat aber {user} angelegt. Er bleibt bei {user}.' },
  'fixWith': { en: 'Fix with', de: 'Beheben mit' },
  'back': { en: 'Course overview', de: 'Kursübersicht' },
  'search': { en: 'Search student ID', de: 'Matrikel/ID suchen' },
  'qf.notStartedProject': { en: 'Not started project', de: 'Projekt nicht begonnen' },
  'qf.stuck': { en: 'Stuck', de: 'Hängt fest' },
  'qf.issues': { en: 'Complete with issues', de: 'Abgeschlossen mit Problemen' },
  'qf.clear': { en: 'All students', de: 'Alle Studierenden' },
  'statusFilter': { en: 'Status', de: 'Status' },
  'anyStatus': { en: 'Any status', de: 'Jeder Status' },
  'col.student': { en: 'Student', de: 'Studierende:r' },
  'col.issues': { en: 'Issues', de: 'Probleme' },
  'col.next': { en: 'Next step', de: 'Nächster Schritt' },
  'col.attempts': { en: 'Attempts', de: 'Versuche' },
  'csv': { en: 'Export CSV', de: 'CSV exportieren' },
  'heatmap': { en: 'Where the group stands', de: 'Wo die Gruppe steht' },
  'heatmapHint': { en: 'Students × steps of the current attempt. ✓ done · ⚠ done with an issue · ✗ missing (a later step is done) · ◐ started · – not reached', de: 'Studierende × Schritte des aktuellen Versuchs. ✓ erledigt · ⚠ erledigt mit Problem · ✗ fehlt (ein späterer Schritt ist erledigt) · ◐ begonnen · – nicht erreicht' },
  'noRows': { en: 'No students match.', de: 'Keine Studierenden gefunden.' },
  'notOnRoster': { en: 'not on roster', de: 'nicht auf der Liste' },
  'stepsOf': { en: '{done} of {total} steps', de: '{done} von {total} Schritten' },
  'attempt': { en: 'Attempt {n} · sales order {so}', de: 'Versuch {n} · Kundenauftrag {so}' },
  'current': { en: 'current', de: 'aktuell' },
  'checklist': { en: 'Steps', de: 'Schritte' },
  'timeline': { en: 'Timeline', de: 'Zeitverlauf' },
  'issues': { en: 'Issues', de: 'Probleme' },
  'materials': { en: 'Materials and BOM', de: 'Materialien und Stückliste' },
  'role.finished': { en: 'finished product', de: 'Fertigerzeugnis' },
  'role.assembly': { en: 'in-house assembly', de: 'Eigenfertigung' },
  'role.purchased': { en: 'purchased part', de: 'Kaufteil' },
  'noBom': { en: 'No BOM found for {m}: purchased parts and assemblies are matched by student and time only.', de: 'Keine Stückliste zu {m}: Kaufteile und Baugruppen werden nur über Studierende und Zeit zugeordnet.' },
  'emptyNotStarted': { en: '{run} not started: no sales order with a {prefix} material yet, and no materials.', de: '{run} nicht begonnen: noch kein Kundenauftrag mit einem {prefix}-Material und keine Materialien.' },
  'emptyMaster': { en: '{run} not started: no sales order with a {prefix} material yet. Master data found: {m} materials, {b} BOMs.', de: '{run} nicht begonnen: noch kein Kundenauftrag mit einem {prefix}-Material. Gefundene Stammdaten: {m} Materialien, {b} Stücklisten.' },
  'emptyUnconfirmed': { en: 'The {run} material prefix of this group is not confirmed yet, so nothing is analysed.', de: 'Das {run}-Materialpräfix dieser Gruppe ist noch nicht bestätigt, daher wird nichts ausgewertet.' },
  'docs': { en: 'Documents', de: 'Belege' },
  // goods movement and operation panels
  'p.moves': { en: 'Goods movements', de: 'Warenbewegungen' },
  'p.ops': { en: 'Operations', de: 'Vorgänge' },
  'p.pick': { en: 'Click a material to highlight it in the process map and filter the goods movements and operations.', de: 'Klicke auf ein Material, um es in der Prozesslandkarte hervorzuheben und Warenbewegungen und Vorgänge zu filtern.' },
  'p.clear': { en: 'Remove filter {m}', de: 'Filter {m} entfernen' },
  'p.noMoves': { en: 'No goods movements – first expected: {what} {doc} ({tcode}, {t})', de: 'Keine Warenbewegungen – als Erstes erwartet: {what} {doc} ({tcode}, {t})' },
  'p.noMovesDoc': { en: 'No goods movements – first expected: {what} for {m}, once that document exists ({tcode}, {t})', de: 'Keine Warenbewegungen – als Erstes erwartet: {what} für {m}, sobald der Beleg existiert ({tcode}, {t})' },
  'p.noMovesAtAll': { en: 'No goods movements in this run yet.', de: 'Noch keine Warenbewegungen in diesem Lauf.' },
  'p.noneFor': { en: 'No goods movements for {m}.', de: 'Keine Warenbewegungen zu {m}.' },
  'p.noOrders': { en: 'No production orders in this run yet.', de: 'Noch keine Fertigungsaufträge in diesem Lauf.' },
  'p.noOrderFor': { en: 'No production order for {m} in this run.', de: 'Kein Fertigungsauftrag für {m} in diesem Lauf.' },
  'p.noOps': { en: 'no operations', de: 'keine Vorgänge' },
  'p.opsOf': { en: '{done} of {total} operations confirmed', de: '{done} von {total} Vorgängen rückgemeldet' },
  'p.sloc': { en: 'SLoc', de: 'LOrt' },
  'p.item': { en: 'item', de: 'Pos.' },
  'p.posted': { en: 'posting date {d}', de: 'Buchungsdatum {d}' },
  'p.yield': { en: 'Yield', de: 'Gutmenge' },
  'p.scrap': { en: 'scrap', de: 'Ausschuss' },
  'p.denied': { en: 'No read access to {t} – ask admin for S_TABU_NAM.', de: 'Kein Lesezugriff auf {t} – Admin um S_TABU_NAM bitten.' },
  'p.notLoaded': { en: '{t} is not in this data yet – press “Refresh now” for the SAP connection, or upload the table.', de: '{t} ist noch nicht in diesen Daten – die SAP-Verbindung aktualisieren oder die Tabelle hochladen.' },
  'p.tables': { en: 'Tables missing for the process map, goods movement and operation panels', de: 'Fehlende Tabellen für Prozesslandkarte, Warenbewegungen und Vorgänge' },
  // process map per sales order
  'map.title': { en: 'Process map of sales order {so}', de: 'Prozesslandkarte zu Kundenauftrag {so}' },
  'map.hint': { en: 'Event log of this sales order. Click an activity to see its SAP documents.', de: 'Ereignisprotokoll dieses Kundenauftrags. Klicke auf eine Aktivität, um ihre SAP-Belege zu sehen.' },
  'map.noLog': { en: 'No event log built from this data yet – build one under Data (template Make-to-Order).', de: 'Aus diesen Daten wurde noch kein Ereignisprotokoll erstellt – unter Daten anlegen (Vorlage Make-to-Order).' },
  'map.noCase': { en: 'This sales order is not in the event log yet – refresh the SAP connection.', de: 'Dieser Kundenauftrag ist noch nicht im Ereignisprotokoll – SAP-Verbindung aktualisieren.' },
  'map.emptyAct': { en: 'No documents found for “{a}” in this sales order.', de: 'Keine Belege zu „{a}“ in diesem Kundenauftrag gefunden.' },
  'map.fit': { en: 'Fit to view', de: 'Ganz anzeigen' },
  'map.docs': { en: '{n} documents', de: '{n} Belege' },
  'map.empty': { en: 'No documents for “{step}” in this sales order yet – expected with {tcode}.', de: 'Noch keine Belege für „{step}“ in diesem Kundenauftrag – erwartet mit {tcode}.' },
  'map.empty.pr': { en: 'No purchase requisitions for this sales order yet – expected after MRP (MD04).', de: 'Noch keine Bestellanforderungen zu diesem Kundenauftrag – erwartet nach der Disposition (MD04).' },
  'map.close': { en: 'Close documents', de: 'Belege schließen' },
  'map.show': { en: 'Display in SAP with {t}', de: 'In SAP anzeigen mit {t}' },
  'map.copy': { en: 'Copy {d}', de: '{d} kopieren' },
  'map.copied': { en: 'Copied', de: 'Kopiert' },
  'map.byMaterial': { en: 'matched by material', de: 'über Material zugeordnet' },
  'map.byMaterialTip': { en: 'No account assignment to this sales order: found by the student’s BOM material, user and time.', de: 'Keine Kontierung auf diesen Kundenauftrag: über Stücklistenmaterial, Benutzer und Zeit gefunden.' },
  'map.tableMissing': { en: '{t} not readable – shown with less detail', de: '{t} nicht lesbar – mit weniger Details angezeigt' },
  'map.edge': { en: '{n}× · median {d}', de: '{n}× · Median {d}' },
  'k.so': { en: 'Sales order', de: 'Kundenauftrag' },
  'k.pr': { en: 'Purchase requisitions', de: 'Bestellanforderungen' },
  'k.po': { en: 'Purchase orders', de: 'Bestellungen' },
  'k.prod': { en: 'Production orders', de: 'Fertigungsaufträge' },
  'k.confirm': { en: 'Confirmations', de: 'Rückmeldungen' },
  'k.movement': { en: 'Goods movements', de: 'Warenbewegungen' },
  'k.delivery': { en: 'Deliveries', de: 'Lieferungen' },
  'k.billing': { en: 'Billing documents', de: 'Fakturen' },
  'd.created': { en: 'created {t} by {u}', de: 'angelegt {t} von {u}' },
  'd.converted': { en: 'converted to PO {d}', de: 'umgesetzt in Bestellung {d}' },
  'd.notConverted': { en: 'not converted to a PO', de: 'nicht in Bestellung umgesetzt' },
  'd.byMrp': { en: 'from MRP', de: 'aus Disposition' },
  'd.vendor': { en: 'vendor {v}', de: 'Lieferant {v}' },
  'd.net': { en: 'net value {v}', de: 'Nettowert {v}' },
  'gr.received': { en: 'Goods received', de: 'Ware eingegangen' },
  'gr.reversed': { en: 'Goods receipt reversed', de: 'Wareneingang storniert' },
  'gr.open': { en: 'No goods receipt yet', de: 'Noch kein Wareneingang' },
  'd.planned': { en: '{p} planned · {d} delivered {u}', de: '{p} geplant · {d} geliefert {u}' },
  'd.final': { en: 'final', de: 'Endrückmeldung' },
  'd.partial': { en: 'partial', de: 'Teilrückmeldung' },
  'd.cancelled': { en: 'cancelled', de: 'storniert' },
  'd.cancellation': { en: 'cancellation', de: 'Storno' },
  'd.op': { en: 'operation {v}', de: 'Vorgang {v}' },
  'p.heat': { en: 'Goods movements and operations', de: 'Warenbewegungen und Vorgänge' },
  'p.heat.movements': { en: 'Goods movements complete', de: 'Warenbewegungen vollständig' },
  'p.heat.operations': { en: 'Operations confirmed', de: 'Vorgänge rückgemeldet' },
  'ref.po': { en: 'Purchase order {d}', de: 'Bestellung {d}' },
  'ref.order': { en: 'Production order {d}', de: 'Fertigungsauftrag {d}' },
  'ref.delivery': { en: 'Delivery {d}', de: 'Lieferung {d}' },
  'ref.so': { en: 'Sales order {d}', de: 'Kundenauftrag {d}' },
  'ref.none': { en: 'No linked document', de: 'Ohne Bezugsbeleg' },
  'ref.no.po': { en: 'No purchase order yet', de: 'Noch keine Bestellung' },
  'ref.no.order': { en: 'No production order yet', de: 'Noch kein Fertigungsauftrag' },
  'ref.no.delivery': { en: 'No delivery yet', de: 'Noch keine Lieferung' },
  'm.initial': { en: 'initial stock', de: 'Anfangsbestand' },
  'm.reversed': { en: 'reversed', de: 'storniert' },
  'm.reversal': { en: 'reversal', de: 'Storno' },
  'm.missing': { en: 'missing', de: 'fehlt' },
  'm.duplicate': { en: 'duplicate', de: 'doppelt' },
  'm.reverses': { en: 'reverses {d}', de: 'storniert {d}' },
  'm.reversedBy': { en: 'reversed by {d}', de: 'storniert durch {d}' },
  'op.confirmed': { en: 'Confirmed', de: 'Rückgemeldet' },
  'op.partial': { en: 'Partially confirmed', de: 'Teilrückgemeldet' },
  'op.open': { en: 'Not confirmed', de: 'Nicht rückgemeldet' },
  'op.reversed': { en: 'Reversed', de: 'Storniert' },
  'op.unknown': { en: 'Unknown', de: 'Unbekannt' },
  'h.final': { en: 'Final confirmation {n}', de: 'Endrückmeldung {n}' },
  'h.partial': { en: 'Partial confirmation {n}', de: 'Teilrückmeldung {n}' },
  'h.reversal': { en: 'Reversal {n} of confirmation {of}', de: 'Storno {n} zu Rückmeldung {of}' },
  'late.receipt': { en: 'Goods receipt from this order is already posted', de: 'Wareneingang zu diesem Auftrag ist schon gebucht' },
  'late.delivery': { en: 'The delivery already exists', de: 'Die Lieferung existiert schon' },
  'when': { en: 'When', de: 'Wann' },
  'noStudent': { en: 'Student not found in this data.', de: 'Studierende:r nicht in diesen Daten.' },
  // setup
  'groups': { en: 'Groups', de: 'Gruppen' },
  'addGroup': { en: 'Add group', de: 'Gruppe hinzufügen' },
  'remove': { en: 'Remove', de: 'Entfernen' },
  'save': { en: 'Save', de: 'Speichern' },
  'saved': { en: 'Saved', de: 'Gespeichert' },
  'g.id': { en: 'ID', de: 'ID' },
  'g.name': { en: 'Name', de: 'Name' },
  'g.user': { en: 'User ID pattern', de: 'Muster der Benutzer-ID' },
  'g.userHint': { en: 'Regular expression; (?P<sid>..) is the student number, e.g. ^BPRO-(?P<sid>[A-Z0-9]{2})$', de: 'Regulärer Ausdruck; (?P<sid>..) ist die Studierendennummer, z. B. ^BPRO-(?P<sid>[A-Z0-9]{2})$' },
  'g.run': { en: '{run} material pattern', de: '{run}-Materialmuster' },
  'g.runHint': { en: 'Empty = not confirmed (not analysed).', de: 'Leer = nicht bestätigt (wird nicht ausgewertet).' },
  'g.roster': { en: 'Roster', de: 'Teilnehmerliste' },
  'g.rosterHint': { en: 'One user ID per line, optionally ",label". Ranges like BPRO-01..40 work. Without a roster, every user seen in the data counts.', de: 'Eine Benutzer-ID pro Zeile, optional ",Bezeichnung". Bereiche wie BPRO-01..40 gehen. Ohne Liste zählt jede Benutzer:in aus den Daten.' },
  'g.upload': { en: 'Upload CSV', de: 'CSV hochladen' },
  'stuckDays': { en: '"Stuck" after days without activity', de: '„Hängt fest" nach Tagen ohne Aktivität' },
  'discovered': { en: 'Discovered material prefixes', de: 'Gefundene Materialpräfixe' },
  'discoveredHint': { en: 'From the materials (MARA creator) and sales orders of each group. Confirm a prefix to analyse that run.', de: 'Aus den Materialien (MARA-Ersteller) und Kundenaufträgen jeder Gruppe. Bestätige ein Präfix, um diesen Lauf auszuwerten.' },
  'd.prefix': { en: 'Prefix', de: 'Präfix' },
  'd.materials': { en: 'Materials', de: 'Materialien' },
  'd.users': { en: 'Users', de: 'Benutzer' },
  'd.sos': { en: 'Sales orders', de: 'Kundenaufträge' },
  'd.examples': { en: 'Examples', de: 'Beispiele' },
  'd.assigned': { en: 'Assigned to', de: 'Zugeordnet zu' },
  'd.suggested': { en: 'suggested', de: 'Vorschlag' },
  'd.confirmAs': { en: 'Confirm as {run}', de: 'Als {run} bestätigen' },
  'd.none': { en: 'No materials from this group in the data.', de: 'Keine Materialien dieser Gruppe in den Daten.' },
  'unassigned': { en: 'Not assigned', de: 'Nicht zugeordnet' },
  'u.users': { en: 'User IDs that match no group', de: 'Benutzer-IDs ohne Gruppe' },
  'u.mismatch': { en: 'Creator and material number disagree (kept with the creator)', de: 'Ersteller und Materialnummer passen nicht (bleibt bei Ersteller:in)' },
  'u.sos': { en: 'Sales orders with a material of no confirmed run', de: 'Kundenaufträge mit einem Material ohne bestätigten Lauf' },
  'u.nothing': { en: 'Everything is assigned.', de: 'Alles ist zugeordnet.' },
  'u.addGroup': { en: 'Add as group', de: 'Als Gruppe anlegen' },
}

export function useCt() {
  const { lang } = useI18n()
  return useCallback(
    (key: string, vars?: Record<string, string | number>) => {
      let s = T[key]?.[lang] ?? key
      if (vars) for (const [k, v] of Object.entries(vars)) s = s.replaceAll(`{${k}}`, String(v))
      return s
    },
    [lang],
  )
}

export function useStepLabel() {
  const { lang } = useI18n()
  return useCallback((steps: Step[], id: string | null | undefined) => steps.find((s) => s.id === id)?.label[lang] ?? id ?? '', [lang])
}

// ---------- source (which raw table set the course view reads) ----------

export function useCourseSource() {
  const sources = useQuery({ queryKey: ['course-sources'], queryFn: () => api.get<Source[]>('/api/course/sources'), refetchInterval: 30_000 })
  const [picked, setPicked] = useState<string | null>(() => localStorage.getItem('sf-course-source'))
  const list = sources.data ?? []
  // default: a live source, else the sample
  const source = list.find((s) => s.id === picked)?.id ?? list.find((s) => s.live)?.id ?? list[0]?.id ?? null
  const setSource = (id: string) => {
    localStorage.setItem('sf-course-source', id)
    setPicked(id)
  }
  return { sources, list, source, setSource }
}

export function useOverview(source: string | null) {
  return useQuery({
    queryKey: ['course', source],
    queryFn: () => api.get<Overview>('/api/course', { source }),
    enabled: !!source,
    refetchInterval: 60_000,
  })
}

// ---------- small pieces ----------

export function StatusPill({ s, className }: { s: CStatus; className?: string }) {
  const ct = useCt()
  const { icon: Icon, pill } = STATUS[s]
  return (
    <span className={clsx('inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-[0.85em] font-medium', pill, className)}>
      <Icon size={13} aria-hidden />
      {ct(`s.${s}`)}
    </span>
  )
}

/** Stacked status bar with counts; every segment has a title and the legend repeats icon + label + count. */
export function StatusBar({ counts, label }: { counts: Record<string, number>; label: string }) {
  const ct = useCt()
  const total = STATUSES.reduce((a, s) => a + (counts[s] ?? 0), 0)
  if (!total) return <div className="text-[0.9em] text-muted">–</div>
  return (
    <div>
      <div className="flex h-5 w-full gap-[2px] overflow-hidden rounded" role="img" aria-label={`${label}: ${STATUSES.filter((s) => counts[s]).map((s) => `${ct(`s.${s}`)} ${counts[s]}`).join(', ')}`}>
        {STATUSES.filter((s) => counts[s]).map((s) => (
          <div key={s} title={`${ct(`s.${s}`)}: ${counts[s]}`} className={clsx('h-full first:rounded-l last:rounded-r', STATUS[s].bar)} style={{ width: `${(100 * counts[s]) / total}%` }} />
        ))}
      </div>
      <ul className="mt-1.5 flex flex-wrap gap-x-3 gap-y-0.5 text-[0.85em] text-muted">
        {STATUSES.filter((s) => counts[s]).map((s) => {
          const Icon = STATUS[s].icon
          return (
            <li key={s} className="inline-flex items-center gap-1">
              <span className={clsx('inline-block h-2.5 w-2.5 rounded-sm', STATUS[s].bar)} aria-hidden />
              <Icon size={12} aria-hidden />
              {ct(`s.${s}`)} <span className="font-semibold text-ink tabular-nums">{counts[s]}</span>
            </li>
          )
        })}
      </ul>
    </div>
  )
}

export function Progress({ done, total }: { done: number; total: number }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className="h-1.5 w-16 overflow-hidden rounded-full bg-surface-2" aria-hidden>
        <span className="block h-full rounded-full bg-accent" style={{ width: `${(100 * done) / total}%` }} />
      </span>
      <span className="tabular-nums text-[0.85em] text-muted">{done}/{total}</span>
    </span>
  )
}

export function fmtTs(iso: string | null | undefined, lang: string) {
  if (!iso) return '–'
  return new Date(iso).toLocaleString(lang === 'de' ? 'de-DE' : 'en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })
}
