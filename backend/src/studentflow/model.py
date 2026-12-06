"""Target process models: BPMN 2.0 import/export, the simple sequence editor, and structure analysis.

A model is kept as BPMN XML (the format people exchange) plus, for editor-built models, the step list.
For display and analysis it is reduced to a small graph:
    {"nodes": [{"id", "type", "name"}], "flows": [{"id", "source", "target", "name"}]}
with node types start | end | event | task | xor | and | or.
"""

from __future__ import annotations

import os
import tempfile
import xml.etree.ElementTree as ET
from collections import deque
from copy import deepcopy
from functools import lru_cache
from typing import Any
from xml.sax.saxutils import escape


class ModelError(ValueError):
    """Problem with a model, phrased for the person who uploaded it."""


TASK_TAGS = {"task", "userTask", "serviceTask", "manualTask", "scriptTask", "businessRuleTask", "sendTask", "receiveTask", "callActivity"}
GATEWAY_TAGS = {"exclusiveGateway": "xor", "eventBasedGateway": "xor", "parallelGateway": "and", "inclusiveGateway": "or", "complexGateway": "or"}
EVENT_TAGS = {"startEvent": "start", "endEvent": "end", "intermediateCatchEvent": "event", "intermediateThrowEvent": "event"}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def norm(s: str) -> str:
    """Name comparison between model and log: case and whitespace do not matter."""
    return " ".join(str(s).lower().split())


# --------------------------------------------------------------------------- BPMN -> graph

def parse_bpmn(xml: str | bytes) -> dict[str, Any]:
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        raise ModelError(f"This file is not valid XML ({e}). Export the model as BPMN 2.0 XML.") from None
    if _local(root.tag) != "definitions":
        raise ModelError("This is not a BPMN 2.0 file: the root element must be <definitions>.")
    processes = [el for el in root if _local(el.tag) == "process"]
    if not processes:
        raise ModelError("The file contains no <process>. Export the model as BPMN 2.0 XML.")

    def n_tasks(p: ET.Element) -> int:
        return sum(1 for el in p if _local(el.tag) in TASK_TAGS)

    proc = max(processes, key=n_tasks)  # a collaboration may have empty pools
    nodes: list[dict[str, Any]] = []
    flows: list[dict[str, Any]] = []
    for el in proc:
        tag = _local(el.tag)
        nid = el.get("id")
        name = (el.get("name") or "").strip()
        if tag == "subProcess":
            raise ModelError(f"Sub-process “{name or nid}” is not supported yet. Expand it into the main process and upload again.")
        if tag == "boundaryEvent":
            raise ModelError(f"Boundary event “{name or nid}” is not supported. Model the exception path with a gateway instead.")
        if tag in TASK_TAGS:
            if not name:
                raise ModelError(f"Task {nid} has no name. Every task needs the activity name used in the event log.")
            nodes.append({"id": nid, "type": "task", "name": name})
        elif tag in GATEWAY_TAGS:
            nodes.append({"id": nid, "type": GATEWAY_TAGS[tag], "name": name})
        elif tag in EVENT_TAGS:
            nodes.append({"id": nid, "type": EVENT_TAGS[tag], "name": name})
        elif tag == "sequenceFlow":
            flows.append({"id": nid, "source": el.get("sourceRef"), "target": el.get("targetRef"), "name": (el.get("name") or "").strip()})
    ids = {n["id"] for n in nodes}
    flows = [f for f in flows if f["source"] in ids and f["target"] in ids]
    if not any(n["type"] == "task" for n in nodes):
        raise ModelError("The model has no tasks.")
    if not any(n["type"] == "start" for n in nodes):
        raise ModelError("The model has no start event.")
    if not any(n["type"] == "end" for n in nodes):
        raise ModelError("The model has no end event.")
    return {"name": proc.get("name") or "", "nodes": nodes, "flows": flows}


# --------------------------------------------------------------------------- sequence -> graph -> BPMN

def sequence_graph(steps: list[dict[str, Any]]) -> dict[str, Any]:
    """Steps [{activity, optional}] -> start → step … → end; optional steps get an XOR bypass."""
    if not steps:
        raise ModelError("Add at least one step.")
    nodes = [{"id": "start", "type": "start", "name": "Start"}]
    flows: list[dict[str, Any]] = []
    prev = "start"
    seen: set[str] = set()

    def flow(a: str, b: str, name: str = "") -> None:
        flows.append({"id": f"f{len(flows)}", "source": a, "target": b, "name": name})

    for i, s in enumerate(steps, 1):
        act = str(s.get("activity") or "").strip()
        if not act:
            raise ModelError(f"Step {i} has no activity.")
        if norm(act) in seen:
            raise ModelError(f"“{act}” appears twice. Use “allowed times” for repetitions instead.")
        seen.add(norm(act))
        tid = f"t{i}"
        if s.get("optional"):
            nodes += [{"id": f"g{i}s", "type": "xor", "name": ""}, {"id": tid, "type": "task", "name": act}, {"id": f"g{i}j", "type": "xor", "name": ""}]
            flow(prev, f"g{i}s")
            flow(f"g{i}s", tid)
            flow(tid, f"g{i}j")
            flow(f"g{i}s", f"g{i}j", "skip")
            prev = f"g{i}j"
        else:
            nodes.append({"id": tid, "type": "task", "name": act})
            flow(prev, tid)
            prev = tid
    nodes.append({"id": "end", "type": "end", "name": "End"})
    flow(prev, "end")
    return {"name": "", "nodes": nodes, "flows": flows}


_BPMN_TAG = {"start": "startEvent", "end": "endEvent", "event": "intermediateThrowEvent", "task": "task", "xor": "exclusiveGateway", "and": "parallelGateway", "or": "inclusiveGateway"}
_SIZE = {"task": (110, 80), "start": (36, 36), "end": (36, 36), "event": (36, 36)}


def graph_to_bpmn(g: dict[str, Any], name: str) -> str:
    """BPMN 2.0 XML with a simple left-to-right diagram, readable by bpmn.io, Signavio, Camunda."""
    order = {n: i for i, n in enumerate(topo_order(g))}
    inc: dict[str, list[str]] = {n["id"]: [] for n in g["nodes"]}
    out: dict[str, list[str]] = {n["id"]: [] for n in g["nodes"]}
    for f in g["flows"]:
        out[f["source"]].append(f["id"])
        inc[f["target"]].append(f["id"])
    pos: dict[str, tuple[int, int, int, int]] = {}
    x = 80
    for nid in sorted(order, key=order.get):
        node = next(n for n in g["nodes"] if n["id"] == nid)
        w, h = _SIZE.get(node["type"], (50, 50))
        pos[nid] = (x, 140 - h // 2, w, h)
        x += w + 45
    q = lambda s: escape(s, {'"': "&quot;"})  # noqa: E731
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<bpmn2:definitions xmlns:bpmn2="http://www.omg.org/spec/BPMN/20100524/MODEL" '
        'xmlns:bpmndi="http://www.omg.org/spec/BPMN/20100524/DI" xmlns:dc="http://www.omg.org/spec/DD/20100524/DC" '
        'xmlns:di="http://www.omg.org/spec/DD/20100524/DI" id="defs" targetNamespace="http://studentflow.local/bpmn">',
        f'<bpmn2:process id="target" name="{q(name)}" isExecutable="false">',
    ]
    for n in g["nodes"]:
        tag = _BPMN_TAG[n["type"]]
        body = "".join(f"<bpmn2:incoming>{f}</bpmn2:incoming>" for f in inc[n["id"]]) + "".join(f"<bpmn2:outgoing>{f}</bpmn2:outgoing>" for f in out[n["id"]])
        lines.append(f'<bpmn2:{tag} id="{q(n["id"])}" name="{q(n["name"])}">{body}</bpmn2:{tag}>')
    for f in g["flows"]:
        lines.append(f'<bpmn2:sequenceFlow id="{q(f["id"])}" name="{q(f["name"])}" sourceRef="{q(f["source"])}" targetRef="{q(f["target"])}"/>')
    lines.append("</bpmn2:process>")
    lines.append('<bpmndi:BPMNDiagram id="dia"><bpmndi:BPMNPlane id="plane" bpmnElement="target">')
    for n in g["nodes"]:
        x0, y0, w, h = pos[n["id"]]
        lines.append(f'<bpmndi:BPMNShape id="{q(n["id"])}_di" bpmnElement="{q(n["id"])}"><dc:Bounds x="{x0}" y="{y0}" width="{w}" height="{h}"/></bpmndi:BPMNShape>')
    for f in g["flows"]:
        sx, sy, sw, sh = pos[f["source"]]
        tx, ty, tw, th = pos[f["target"]]
        if tx > sx + sw:  # forward and adjacent or a bypass: straight, or routed underneath
            if order[f["target"]] - order[f["source"]] == 1:
                pts = [(sx + sw, 140), (tx, 140)]
            else:
                pts = [(sx + sw // 2, sy + sh), (sx + sw // 2, 230), (tx + tw // 2, 230), (tx + tw // 2, ty + th)]
        else:  # back edge (loop): routed above
            pts = [(sx + sw // 2, sy), (sx + sw // 2, 50), (tx + tw // 2, 50), (tx + tw // 2, ty)]
        wp = "".join(f'<di:waypoint x="{a}" y="{b}"/>' for a, b in pts)
        lines.append(f'<bpmndi:BPMNEdge id="{q(f["id"])}_di" bpmnElement="{q(f["id"])}">{wp}</bpmndi:BPMNEdge>')
    lines.append("</bpmndi:BPMNPlane></bpmndi:BPMNDiagram>")
    lines.append("</bpmn2:definitions>")
    return "\n".join(lines)


# --------------------------------------------------------------------------- structure

def _adj(g: dict[str, Any]) -> dict[str, list[str]]:
    adj: dict[str, list[str]] = {n["id"]: [] for n in g["nodes"]}
    for f in g["flows"]:
        adj[f["source"]].append(f["target"])
    return adj


def topo_order(g: dict[str, Any]) -> list[str]:
    """Node ids in flow order from the start event(s); loop-back edges are ignored."""
    adj = _adj(g)
    starts = [n["id"] for n in g["nodes"] if n["type"] == "start"]
    seen: set[str] = set()
    on_stack: set[str] = set()
    post: list[str] = []

    def dfs(v: str) -> None:
        seen.add(v)
        on_stack.add(v)
        for w in adj[v]:
            if w not in seen:
                dfs(w)
        on_stack.discard(v)
        post.append(v)

    for s in starts + [n["id"] for n in g["nodes"]]:
        if s not in seen:
            dfs(s)
    return post[::-1]


def in_loop(g: dict[str, Any]) -> set[str]:
    """Nodes that lie on a cycle (can be executed more than once)."""
    adj = _adj(g)
    res = set()
    for v in adj:
        q, seen = deque(adj[v]), set()
        while q:
            w = q.popleft()
            if w == v:
                res.add(v)
                break
            if w not in seen:
                seen.add(w)
                q.extend(adj[w])
    return res


# --------------------------------------------------------------------------- Petri net (pm4py)

@lru_cache(maxsize=32)
def petri(bpmn_xml: str) -> dict[str, Any]:
    """BPMN -> accepting Petri net, plus facts about it. Cached by the XML text."""
    import pm4py
    from pm4py.algo.conformance.alignments.petri_net import algorithm as al
    from pm4py.objects.log.obj import Trace
    from pm4py.objects.petri_net.utils import petri_utils

    fd, path = tempfile.mkstemp(suffix=".bpmn")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(bpmn_xml)
        try:
            bpmn = pm4py.read_bpmn(path)
            net, im, fm = pm4py.convert_to_petri_net(bpmn)
        except Exception as e:  # pm4py raises many kinds
            raise ModelError(f"The model could not be turned into an executable net: {e}") from None
    finally:
        os.unlink(path)

    labels = sorted({t.label for t in net.transitions if t.label})
    empty = al.apply_trace(Trace(), net, im, fm)
    if empty is None:
        raise ModelError("The end event cannot be reached from the start event. Check the sequence flows.")
    shortest = sum(1 for _, m in empty["alignment"] if m not in (None, ">>"))

    optional = set()
    for lab in labels:  # can the end be reached without this activity?
        n2 = deepcopy((net, im, fm))
        net2, im2, fm2 = n2
        for t in [t for t in net2.transitions if t.label == lab]:
            petri_utils.remove_transition(net2, t)
        if al.apply_trace(Trace(), net2, im2, fm2) is not None:
            optional.add(lab)
    return {"net": net, "im": im, "fm": fm, "labels": labels, "shortest": shortest, "optional": optional}


def tasks(g: dict[str, Any], bpmn_xml: str) -> list[dict[str, Any]]:
    """Expected steps in flow order with optional / loop flags (the checklist for the student view)."""
    info = petri(bpmn_xml)
    loop = in_loop(g)
    order = topo_order(g)
    by_id = {n["id"]: n for n in g["nodes"]}
    out, seen = [], set()
    for nid in order:
        n = by_id[nid]
        if n["type"] != "task" or n["name"] in seen:
            continue
        seen.add(n["name"])
        out.append({"label": n["name"], "optional": n["name"] in info["optional"], "loop": nid in loop})
    return out
