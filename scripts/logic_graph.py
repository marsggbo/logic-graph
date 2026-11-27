#!/usr/bin/env python3
"""LogicGraph CLI — Structured argumentation & outline graph engine.

Pure Python 3 standard-library engine ported and generalized from Papergraph's
graph model, flow/reference edge separation, hierarchical DFS+Kahn projection,
structural logic linting, and author-protected co-editing protocol.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import heapq
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1

ARCHETYPES = ("paper", "rfc", "report", "article", "custom")
MODES = ("full", "light")
FRAME_KINDS = ("section", "cluster")
NODE_KINDS = (
    "claim",
    "evidence",
    "context",
    "problem",
    "solution",
    "counter",
    "question",
    "action",
    "metric",
    "conclusion",
)
NODE_STATUSES = ("draft", "verified", "needs_evidence", "weak_logic", "todo")
EDGE_KINDS = ("support", "oppose", "infer", "qualify", "define", "sequence", "associate")
TEXT_ROLES = ("flow", "reference")
DIRECTIONS = ("forward", "reverse", "both")
CONSTRAINT_PRIORITIES = ("must", "should", "avoid")
NOTE_SLOTS = ("evidence", "critique", "source", "todo")

EVIDENCE_BEARING_KINDS = {"evidence", "metric"}


class GraphError(Exception):
    """Structured error raised by LogicGraph operations."""

    def __init__(self, code: str, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


def now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def history_dir_for(graph_path: Path) -> Path:
    stem = graph_path.name
    for suffix in (".logicgraph.json", ".json"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    return graph_path.parent / ".logicgraph_history" / (stem or "graph")


def load_graph(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise GraphError("NOT_FOUND", f"Graph file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise GraphError("INVALID_JSON", f"Failed to parse JSON in {path}: {exc}") from exc
    if not isinstance(data, dict) or "nodes" not in data or "edges" not in data:
        raise GraphError("INVALID_GRAPH", f"File is not a valid LogicGraph document: {path}")
    data.setdefault("schema_version", SCHEMA_VERSION)
    data.setdefault("title", path.stem)
    data.setdefault("archetype", "custom")
    data.setdefault("mode", "full")
    data.setdefault("revision", 1)
    data.setdefault("read_only", False)
    data.setdefault("metadata", {})
    data.setdefault("constraints", [])
    data.setdefault("frames", [])
    data.setdefault("history", [])
    return data


def atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def snapshot_revision(path: Path, data: dict[str, Any]) -> Path:
    hdir = history_dir_for(path)
    hdir.mkdir(parents=True, exist_ok=True)
    rev = int(data.get("revision", 1))
    snap = hdir / f"rev_{rev:04d}.json"
    atomic_write_json(snap, data)
    return snap


def save_graph(
    path: Path,
    before: dict[str, Any] | None,
    after: dict[str, Any],
    *,
    request_id: str | None = None,
    summary: str = "Updated graph",
    bump_revision: bool = True,
) -> dict[str, Any]:
    if before is not None:
        snapshot_revision(path, before)
    if bump_revision:
        after["revision"] = int(after.get("revision", 0)) + 1
    after.setdefault("metadata", {})["updated_at"] = now_iso()
    after.setdefault("history", []).append(
        {
            "revision": after["revision"],
            "timestamp": after["metadata"]["updated_at"],
            "request_id": request_id or "",
            "summary": summary,
        }
    )
    atomic_write_json(path, after)
    return after


def make_seed_graph(
    title: str,
    archetype: str,
    mode: str,
    audience: str,
    goal: str,
    language: str,
    seed: bool,
) -> dict[str, Any]:
    ts = now_iso()
    doc: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "title": title,
        "archetype": archetype,
        "mode": mode,
        "revision": 1,
        "read_only": False,
        "metadata": {
            "audience": audience,
            "goal": goal,
            "language": language,
            "created_at": ts,
            "updated_at": ts,
        },
        "constraints": [],
        "frames": [],
        "nodes": [],
        "edges": [],
        "history": [
            {
                "revision": 1,
                "timestamp": ts,
                "request_id": "init",
                "summary": f"Initialized {archetype} graph ({mode} mode)",
            }
        ],
    }
    if not seed:
        return doc

    if archetype == "paper":
        doc["frames"] = [
            _make_frame("f_intro", "Introduction", "section", None, 1, "Motivation, gap, and thesis"),
            _make_frame("f_method", "Design", "section", None, 2, "Key insight and system design"),
            _make_frame("f_eval", "Evaluation", "section", None, 3, "Empirical validation"),
        ]
        doc["nodes"] = [
            _make_node("n_ctx", "Context & Trend", "State the domain background and why it matters.", "context", "f_intro", "draft"),
            _make_node("n_prob", "Core Bottleneck", "Identify the concrete limitation of existing approaches.", "problem", "f_intro", "needs_evidence"),
            _make_node("n_claim", "Central Thesis", "State the core insight and verifiable claim of this paper.", "claim", "f_method", "needs_evidence"),
            _make_node("n_sol", "Key Mechanism", "Describe the primary architectural mechanism realizing the thesis.", "solution", "f_method", "draft"),
            _make_node("n_ev", "Primary Evaluation Evidence", "Measured end-to-end result supporting the central thesis.", "evidence", "f_eval", "todo"),
        ]
        doc["edges"] = [
            _make_edge("e1", "n_ctx", "n_prob", "infer", "flow", "forward", 1, "exposes"),
            _make_edge("e2", "n_prob", "n_claim", "infer", "flow", "forward", 1, "motivates"),
            _make_edge("e3", "n_claim", "n_sol", "infer", "flow", "forward", 1, "realized by"),
            _make_edge("e4", "n_sol", "n_ev", "infer", "flow", "forward", 1, "validated by"),
            _make_edge("e5", "n_ev", "n_claim", "support", "reference", "forward", None, "empirical proof"),
        ]
    elif archetype == "rfc":
        doc["frames"] = [
            _make_frame("f_bg", "Context & Goals", "section", None, 1, "Why now, goals, and non-goals"),
            _make_frame("f_arch", "Proposed Architecture", "section", None, 2, "Design choices and trade-offs"),
            _make_frame("f_rollout", "Risks & Rollout", "section", None, 3, "Failure modes and migration plan"),
        ]
        doc["nodes"] = [
            _make_node("n_prob", "Current Pain Point", "Quantify the concrete operational or engineering problem.", "problem", "f_bg", "needs_evidence"),
            _make_node("n_sol", "Proposed Design", "Outline the chosen architecture and interfaces.", "solution", "f_arch", "draft"),
            _make_node("n_risk", "Key Trade-off / Risk", "Identify main failure mode or rejected alternative.", "counter", "f_rollout", "draft"),
            _make_node("n_act", "Mitigation & Rollout Plan", "Define phased rollout, monitoring, and rollback triggers.", "action", "f_rollout", "todo"),
        ]
        doc["edges"] = [
            _make_edge("e1", "n_prob", "n_sol", "infer", "flow", "forward", 1, "addressed by"),
            _make_edge("e2", "n_sol", "n_risk", "qualify", "flow", "forward", 1, "trade-off"),
            _make_edge("e3", "n_risk", "n_act", "infer", "flow", "forward", 1, "mitigated by"),
        ]
    elif archetype == "report":
        doc["frames"] = [
            _make_frame("f_summary", "Key Takeaways & Outcomes", "section", None, 1, "Headline results backed by metrics"),
            _make_frame("f_risks", "Blockers & Next Plan", "section", None, 2, "Root causes and next actions"),
        ]
        doc["nodes"] = [
            _make_node("n_tl", "Headline Summary", "One-sentence bottom-line conclusion for this period.", "conclusion", "f_summary", "draft"),
            _make_node("n_metric", "Quantified Output", "Concrete deliverable, metric delta, or PR/doc link.", "metric", "f_summary", "todo"),
            _make_node("n_blocker", "Blocker / Risk", "Specific issue blocking progress and its root cause.", "problem", "f_risks", "draft"),
            _make_node("n_next", "Next Action", "Concrete next step with owner and target milestone.", "action", "f_risks", "todo"),
        ]
        doc["edges"] = [
            _make_edge("e1", "n_tl", "n_blocker", "sequence", "flow", "forward", 1, "current risks"),
            _make_edge("e2", "n_blocker", "n_next", "infer", "flow", "forward", 1, "resolved via"),
            _make_edge("e3", "n_metric", "n_tl", "support", "reference", "forward", None, "measured result"),
        ]
    elif archetype == "article":
        doc["frames"] = [
            _make_frame("f_hook", "Hook & Thesis", "section", None, 1, "Capture attention and state core viewpoint"),
            _make_frame("f_body", "Arguments & Counterpoints", "section", None, 2, "Evidence-backed reasoning"),
            _make_frame("f_end", "Takeaway", "section", None, 3, "Actionable closing"),
        ]
        doc["nodes"] = [
            _make_node("n_hook", "Opening Hook", "Concrete observation or question that grabs the reader.", "context", "f_hook", "draft"),
            _make_node("n_thesis", "Core Viewpoint", "Clear, falsifiable thesis statement.", "claim", "f_hook", "needs_evidence"),
            _make_node("n_case", "Supporting Case / Data", "Concrete example, benchmark, or real-world anecdote.", "evidence", "f_body", "todo"),
            _make_node("n_counter", "Common Counterargument", "Strongest objection readers will raise and why it is bounded.", "counter", "f_body", "draft"),
            _make_node("n_end", "Key Takeaway", "Memorable synthesis or actionable recommendation.", "conclusion", "f_end", "draft"),
        ]
        doc["edges"] = [
            _make_edge("e1", "n_hook", "n_thesis", "infer", "flow", "forward", 1, "leads to"),
            _make_edge("e2", "n_thesis", "n_counter", "qualify", "flow", "forward", 1, "tested against"),
            _make_edge("e3", "n_counter", "n_end", "infer", "flow", "forward", 1, "synthesizes into"),
            _make_edge("e4", "n_case", "n_thesis", "support", "reference", "forward", None, "case evidence"),
        ]
    return doc


def _make_frame(
    fid: str,
    title: str,
    kind: str = "section",
    parent: str | None = None,
    order: int = 1,
    summary: str = "",
) -> dict[str, Any]:
    return {
        "id": fid,
        "title": title,
        "kind": kind,
        "parent": parent,
        "order": order,
        "summary": summary,
        "locked": False,
        "author_note": "",
        "agent_notes": [],
    }


def _make_node(
    nid: str,
    caption: str,
    body: str = "",
    kind: str = "claim",
    frame: str | None = None,
    status: str = "draft",
    tags: list[str] | None = None,
    agent_notes: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    return {
        "id": nid,
        "caption": caption,
        "body": body,
        "kind": kind,
        "frame": frame,
        "status": status,
        "locked": False,
        "author_note": "",
        "agent_notes": agent_notes or [],
        "tags": tags or [],
    }


def _make_edge(
    eid: str,
    src: str,
    dst: str,
    kind: str = "infer",
    text_role: str = "flow",
    direction: str = "forward",
    order: int | None = None,
    label: str = "",
) -> dict[str, Any]:
    return {
        "id": eid,
        "from": src,
        "to": dst,
        "kind": kind,
        "text_role": text_role,
        "direction": direction,
        "order": order,
        "label": label,
    }


def _index_graph(doc: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    frames = {f["id"]: f for f in doc.get("frames", [])}
    nodes = {n["id"]: n for n in doc.get("nodes", [])}
    edges = {e["id"]: e for e in doc.get("edges", [])}
    constraints = {c["id"]: c for c in doc.get("constraints", [])}
    return frames, nodes, edges, constraints


def _next_id(prefix: str, existing: set[str]) -> str:
    idx = 1
    while f"{prefix}{idx}" in existing:
        idx += 1
    return f"{prefix}{idx}"


def _check_writable(doc: dict[str, Any], actor: str) -> None:
    if actor != "user" and doc.get("read_only", False):
        raise GraphError(
            "GRAPH_READ_ONLY",
            "Graph is marked read_only. Agents cannot modify it unless the user unlocks it (--actor user).",
        )


def _check_item_lock(item: dict[str, Any], kind: str, actor: str) -> None:
    if actor != "user" and item.get("locked", False):
        raise GraphError(
            "ITEM_LOCKED",
            f"{kind} '{item['id']}' is locked by the author and cannot be modified by an agent.",
        )


def _check_author_note_protection(updates: dict[str, Any], actor: str, item_id: str) -> None:
    if actor != "user" and "author_note" in updates:
        raise GraphError(
            "AUTHOR_NOTE_PROTECTED",
            f"author_note on '{item_id}' is reserved exclusively for the user. Use agent_notes instead.",
        )


def apply_operations(
    doc: dict[str, Any],
    ops: list[dict[str, Any]],
    *,
    actor: str = "agent",
    expect_revision: int | None = None,
    request_id: str | None = None,
) -> tuple[dict[str, Any], bool]:
    """Validate and apply a batch of operations atomically on a deep copy.

    Returns (updated_doc, already_applied_idempotent).
    """
    if request_id:
        for entry in doc.get("history", []):
            if entry.get("request_id") == request_id:
                return copy.deepcopy(doc), True

    if expect_revision is not None and int(doc.get("revision", 1)) != expect_revision:
        raise GraphError(
            "REVISION_MISMATCH",
            f"Expected revision {expect_revision}, but graph is at revision {doc.get('revision')}.",
            {"expected": expect_revision, "actual": doc.get("revision")},
        )

    _check_writable(doc, actor)
    working = copy.deepcopy(doc)

    for idx, op in enumerate(ops):
        if not isinstance(op, dict) or "op" not in op:
            raise GraphError("INVALID_OP", f"Operation #{idx} must be an object with an 'op' field.")
        kind = op["op"]
        frames, nodes, edges, constraints = _index_graph(working)
        all_obj_ids = set(frames) | set(nodes)

        if kind == "set_metadata":
            if "title" in op:
                working["title"] = str(op["title"])
            if "archetype" in op:
                if op["archetype"] not in ARCHETYPES:
                    raise GraphError("INVALID_ARCHETYPE", f"Unsupported archetype: {op['archetype']}")
                working["archetype"] = op["archetype"]
            if "mode" in op:
                if op["mode"] not in MODES:
                    raise GraphError("INVALID_MODE", f"Unsupported mode: {op['mode']}")
                working["mode"] = op["mode"]
            if "read_only" in op:
                if actor != "user":
                    raise GraphError("PERMISSION_DENIED", "Only --actor user may change read_only.")
                working["read_only"] = bool(op["read_only"])
            meta = working.setdefault("metadata", {})
            for mk in ("audience", "goal", "language"):
                if mk in op:
                    meta[mk] = str(op[mk])

        elif kind == "add_frame":
            fid = str(op.get("id") or _next_id("f_", all_obj_ids))
            if fid in all_obj_ids:
                raise GraphError("DUPLICATE_ID", f"ID '{fid}' already exists.")
            fkind = op.get("kind", "section")
            if fkind not in FRAME_KINDS:
                raise GraphError("INVALID_FRAME_KIND", f"Frame kind must be one of {FRAME_KINDS}")
            parent = op.get("parent") or None
            if parent is not None and parent not in frames:
                raise GraphError("MISSING_PARENT", f"Parent frame '{parent}' does not exist.")
            _check_author_note_protection(op, actor, fid)
            frame = _make_frame(
                fid,
                str(op.get("title", "")).strip() or fid,
                fkind,
                parent,
                int(op.get("order", len(working["frames"]) + 1)),
                str(op.get("summary", "")),
            )
            if actor == "user" and "author_note" in op:
                frame["author_note"] = str(op["author_note"])
            if actor == "user" and "locked" in op:
                frame["locked"] = bool(op["locked"])
            working["frames"].append(frame)

        elif kind == "update_frame":
            fid = str(op.get("id", ""))
            if fid not in frames:
                raise GraphError("MISSING_FRAME", f"Frame '{fid}' not found.")
            frame = frames[fid]
            _check_author_note_protection(op, actor, fid)
            if "locked" in op and actor != "user":
                raise GraphError("PERMISSION_DENIED", "Only --actor user may lock or unlock frames.")
            if not (set(op.keys()) <= {"op", "id", "locked"} and actor == "user"):
                _check_item_lock(frame, "Frame", actor)
            if "title" in op:
                frame["title"] = str(op["title"])
            if "kind" in op:
                if op["kind"] not in FRAME_KINDS:
                    raise GraphError("INVALID_FRAME_KIND", f"Frame kind must be one of {FRAME_KINDS}")
                frame["kind"] = op["kind"]
            if "parent" in op:
                parent = op["parent"] or None
                if parent == fid:
                    raise GraphError("SELF_PARENT", f"Frame '{fid}' cannot be its own parent.")
                if parent is not None and parent not in frames:
                    raise GraphError("MISSING_PARENT", f"Parent frame '{parent}' does not exist.")
                # Check frame cycle
                cur = parent
                while cur is not None:
                    if cur == fid:
                        raise GraphError("FRAME_CYCLE", f"Setting parent '{parent}' creates a frame cycle.")
                    cur = frames[cur].get("parent")
                frame["parent"] = parent
            if "order" in op:
                frame["order"] = int(op["order"])
            if "summary" in op:
                frame["summary"] = str(op["summary"])
            if actor == "user" and "author_note" in op:
                frame["author_note"] = str(op["author_note"])
            if actor == "user" and "locked" in op:
                frame["locked"] = bool(op["locked"])

        elif kind == "remove_frame":
            fid = str(op.get("id", ""))
            if fid not in frames:
                raise GraphError("MISSING_FRAME", f"Frame '{fid}' not found.")
            frame = frames[fid]
            _check_item_lock(frame, "Frame", actor)
            parent = frame.get("parent")
            for child_f in working["frames"]:
                if child_f.get("parent") == fid:
                    child_f["parent"] = parent
            for n in working["nodes"]:
                if n.get("frame") == fid:
                    n["frame"] = parent
            working["edges"] = [e for e in working["edges"] if e["from"] != fid and e["to"] != fid]
            working["frames"] = [f for f in working["frames"] if f["id"] != fid]

        elif kind == "add_node":
            nid = str(op.get("id") or _next_id("n_", all_obj_ids))
            if nid in all_obj_ids:
                raise GraphError("DUPLICATE_ID", f"ID '{nid}' already exists.")
            nkind = op.get("kind", "claim")
            if nkind not in NODE_KINDS:
                raise GraphError("INVALID_NODE_KIND", f"Node kind must be one of {NODE_KINDS}")
            status = op.get("status", "draft")
            if status not in NODE_STATUSES:
                raise GraphError("INVALID_STATUS", f"Node status must be one of {NODE_STATUSES}")
            frame_id = op.get("frame") or None
            if frame_id is not None and frame_id not in frames:
                raise GraphError("MISSING_FRAME", f"Frame '{frame_id}' does not exist.")
            _check_author_note_protection(op, actor, nid)
            notes = _validate_agent_notes(op.get("agent_notes", []))
            node = _make_node(
                nid,
                str(op.get("caption", "")).strip(),
                str(op.get("body", "")).strip(),
                nkind,
                frame_id,
                status,
                [str(t) for t in op.get("tags", [])],
                notes,
            )
            if actor == "user" and "author_note" in op:
                node["author_note"] = str(op["author_note"])
            if actor == "user" and "locked" in op:
                node["locked"] = bool(op["locked"])
            working["nodes"].append(node)

        elif kind == "update_node":
            nid = str(op.get("id", ""))
            if nid not in nodes:
                raise GraphError("MISSING_NODE", f"Node '{nid}' not found.")
            node = nodes[nid]
            _check_author_note_protection(op, actor, nid)
            if "locked" in op and actor != "user":
                raise GraphError("PERMISSION_DENIED", "Only --actor user may lock or unlock nodes.")
            if not (set(op.keys()) <= {"op", "id", "locked"} and actor == "user"):
                _check_item_lock(node, "Node", actor)
            if "caption" in op:
                node["caption"] = str(op["caption"]).strip()
            if "body" in op:
                node["body"] = str(op["body"]).strip()
            if "kind" in op:
                if op["kind"] not in NODE_KINDS:
                    raise GraphError("INVALID_NODE_KIND", f"Node kind must be one of {NODE_KINDS}")
                node["kind"] = op["kind"]
            if "status" in op:
                if op["status"] not in NODE_STATUSES:
                    raise GraphError("INVALID_STATUS", f"Node status must be one of {NODE_STATUSES}")
                node["status"] = op["status"]
            if "frame" in op:
                frame_id = op["frame"] or None
                if frame_id is not None and frame_id not in frames:
                    raise GraphError("MISSING_FRAME", f"Frame '{frame_id}' does not exist.")
                node["frame"] = frame_id
            if "tags" in op:
                node["tags"] = [str(t) for t in op["tags"]]
            if "agent_notes" in op:
                node["agent_notes"] = _validate_agent_notes(op["agent_notes"])
            if actor == "user" and "author_note" in op:
                node["author_note"] = str(op["author_note"])
            if actor == "user" and "locked" in op:
                node["locked"] = bool(op["locked"])

        elif kind == "append_agent_note":
            nid = str(op.get("id", ""))
            target = nodes.get(nid) or frames.get(nid)
            if target is None:
                raise GraphError("MISSING_OBJECT", f"Node or frame '{nid}' not found.")
            _check_item_lock(target, "Object", actor)
            slot = str(op.get("slot", "evidence"))
            if slot not in NOTE_SLOTS:
                raise GraphError("INVALID_NOTE_SLOT", f"Note slot must be one of {NOTE_SLOTS}")
            entry = {"slot": slot, "text": str(op.get("text", "")).strip()}
            if op.get("source"):
                entry["source"] = str(op["source"]).strip()
            target.setdefault("agent_notes", []).append(entry)

        elif kind == "remove_node":
            nid = str(op.get("id", ""))
            if nid not in nodes:
                raise GraphError("MISSING_NODE", f"Node '{nid}' not found.")
            _check_item_lock(nodes[nid], "Node", actor)
            incident = [e["id"] for e in working["edges"] if e["from"] == nid or e["to"] == nid]
            if incident and not op.get("cascade_edges", True):
                raise GraphError("NODE_HAS_EDGES", f"Node '{nid}' still has incident edges: {incident}")
            working["edges"] = [e for e in working["edges"] if e["from"] != nid and e["to"] != nid]
            working["nodes"] = [n for n in working["nodes"] if n["id"] != nid]
            for c in working["constraints"]:
                c["satisfied_by"] = [x for x in c.get("satisfied_by", []) if x != nid]

        elif kind == "add_edge":
            eid = str(op.get("id") or _next_id("e_", set(edges)))
            if eid in edges:
                raise GraphError("DUPLICATE_ID", f"Edge ID '{eid}' already exists.")
            src = str(op.get("from", ""))
            dst = str(op.get("to", ""))
            if src not in all_obj_ids:
                raise GraphError("MISSING_ENDPOINT", f"Edge 'from' endpoint '{src}' not found.")
            if dst not in all_obj_ids:
                raise GraphError("MISSING_ENDPOINT", f"Edge 'to' endpoint '{dst}' not found.")
            if src == dst:
                raise GraphError("SELF_LOOP", f"Self-loop edge on '{src}' is not allowed.")
            ekind = op.get("kind", "infer")
            if ekind not in EDGE_KINDS:
                raise GraphError("INVALID_EDGE_KIND", f"Edge kind must be one of {EDGE_KINDS}")
            role = op.get("text_role", "flow")
            if role not in TEXT_ROLES:
                raise GraphError("INVALID_TEXT_ROLE", f"text_role must be one of {TEXT_ROLES}")
            direction = op.get("direction", "forward")
            if direction not in DIRECTIONS:
                raise GraphError("INVALID_DIRECTION", f"direction must be one of {DIRECTIONS}")
            order = op.get("order")
            if order is not None:
                order = int(order)
                if order <= 0:
                    raise GraphError("INVALID_ORDER", "Edge order must be a positive integer.")
            working["edges"].append(
                _make_edge(eid, src, dst, ekind, role, direction, order, str(op.get("label", "")))
            )

        elif kind == "update_edge":
            eid = str(op.get("id", ""))
            if eid not in edges:
                raise GraphError("MISSING_EDGE", f"Edge '{eid}' not found.")
            edge = edges[eid]
            if "from" in op:
                if op["from"] not in all_obj_ids:
                    raise GraphError("MISSING_ENDPOINT", f"Edge 'from' endpoint '{op['from']}' not found.")
                edge["from"] = str(op["from"])
            if "to" in op:
                if op["to"] not in all_obj_ids:
                    raise GraphError("MISSING_ENDPOINT", f"Edge 'to' endpoint '{op['to']}' not found.")
                edge["to"] = str(op["to"])
            if edge["from"] == edge["to"]:
                raise GraphError("SELF_LOOP", f"Self-loop edge on '{edge['from']}' is not allowed.")
            if "kind" in op:
                if op["kind"] not in EDGE_KINDS:
                    raise GraphError("INVALID_EDGE_KIND", f"Edge kind must be one of {EDGE_KINDS}")
                edge["kind"] = op["kind"]
            if "text_role" in op:
                if op["text_role"] not in TEXT_ROLES:
                    raise GraphError("INVALID_TEXT_ROLE", f"text_role must be one of {TEXT_ROLES}")
                edge["text_role"] = op["text_role"]
            if "direction" in op:
                if op["direction"] not in DIRECTIONS:
                    raise GraphError("INVALID_DIRECTION", f"direction must be one of {DIRECTIONS}")
                edge["direction"] = op["direction"]
            if "order" in op:
                if op["order"] is None:
                    edge["order"] = None
                else:
                    val = int(op["order"])
                    if val <= 0:
                        raise GraphError("INVALID_ORDER", "Edge order must be a positive integer.")
                    edge["order"] = val
            if "label" in op:
                edge["label"] = str(op["label"])

        elif kind == "remove_edge":
            eid = str(op.get("id", ""))
            if eid not in edges:
                raise GraphError("MISSING_EDGE", f"Edge '{eid}' not found.")
            working["edges"] = [e for e in working["edges"] if e["id"] != eid]

        elif kind == "add_constraint":
            cid = str(op.get("id") or _next_id("c_", set(constraints)))
            if cid in constraints:
                raise GraphError("DUPLICATE_ID", f"Constraint ID '{cid}' already exists.")
            prio = op.get("priority", "must")
            if prio not in CONSTRAINT_PRIORITIES:
                raise GraphError("INVALID_PRIORITY", f"Constraint priority must be one of {CONSTRAINT_PRIORITIES}")
            sat = [str(x) for x in op.get("satisfied_by", []) if str(x)]
            for target_id in sat:
                if target_id not in all_obj_ids:
                    raise GraphError("MISSING_OBJECT", f"Constraint target '{target_id}' not found.")
            working["constraints"].append(
                {
                    "id": cid,
                    "text": str(op.get("text", "")).strip(),
                    "priority": prio,
                    "owner": str(op.get("owner", "user")),
                    "satisfied_by": sat,
                    "locked": bool(op.get("locked", op.get("owner", "user") == "user")),
                }
            )

        elif kind == "update_constraint":
            cid = str(op.get("id", ""))
            if cid not in constraints:
                raise GraphError("MISSING_CONSTRAINT", f"Constraint '{cid}' not found.")
            c = constraints[cid]
            # Agents may bind satisfied_by on locked user constraints, but cannot alter text/priority/delete them.
            restricted_fields = {"text", "priority", "owner", "locked"}
            if actor != "user" and c.get("locked", False) and (restricted_fields & set(op.keys())):
                raise GraphError(
                    "CONSTRAINT_LOCKED",
                    f"Constraint '{cid}' is user-locked; agent may only update 'satisfied_by'.",
                )
            if "text" in op:
                c["text"] = str(op["text"]).strip()
            if "priority" in op:
                if op["priority"] not in CONSTRAINT_PRIORITIES:
                    raise GraphError("INVALID_PRIORITY", f"Constraint priority must be one of {CONSTRAINT_PRIORITIES}")
                c["priority"] = op["priority"]
            if "satisfied_by" in op:
                sat = [str(x) for x in op["satisfied_by"] if str(x)]
                for target_id in sat:
                    if target_id not in all_obj_ids:
                        raise GraphError("MISSING_OBJECT", f"Constraint target '{target_id}' not found.")
                c["satisfied_by"] = sat
            if actor == "user" and "locked" in op:
                c["locked"] = bool(op["locked"])

        elif kind == "remove_constraint":
            cid = str(op.get("id", ""))
            if cid not in constraints:
                raise GraphError("MISSING_CONSTRAINT", f"Constraint '{cid}' not found.")
            if actor != "user" and constraints[cid].get("locked", False):
                raise GraphError("CONSTRAINT_LOCKED", f"Constraint '{cid}' is user-locked and cannot be removed by an agent.")
            working["constraints"] = [c for c in working["constraints"] if c["id"] != cid]

        else:
            raise GraphError("UNKNOWN_OP", f"Unsupported operation type: '{kind}'")

    return working, False


def _validate_agent_notes(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        raise GraphError("INVALID_NOTES", "agent_notes must be a list of objects.")
    out: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            raise GraphError("INVALID_NOTES", "Each agent_note must be an object.")
        slot = str(item.get("slot", "evidence"))
        if slot not in NOTE_SLOTS:
            raise GraphError("INVALID_NOTE_SLOT", f"Note slot must be one of {NOTE_SLOTS}")
        rec = {"slot": slot, "text": str(item.get("text", "")).strip()}
        if item.get("source"):
            rec["source"] = str(item["source"]).strip()
        out.append(rec)
    return out


# ---------------------------------------------------------------------------
# Hierarchical DFS + Kahn Topological Projection & Logic Linter
# Ported from Papergraph's GraphFullText.cs and extended with argument checks.
# ---------------------------------------------------------------------------


def _effective_endpoints(edge: dict[str, Any]) -> tuple[str, str]:
    if edge.get("direction") == "reverse":
        return edge["to"], edge["from"]
    return edge["from"], edge["to"]


def _is_cjk_text(text: str) -> bool:
    return any("\u3000" <= ch <= "\u9fff" or "\uf900" <= ch <= "\ufaff" for ch in text)


def _is_zh_doc(doc: dict[str, Any]) -> bool:
    lang = str(doc.get("metadata", {}).get("language", "")).strip().lower()
    if lang.startswith("zh"):
        return True
    if lang.startswith("en"):
        return False
    sample = str(doc.get("title", "")) + " " + " ".join(str(n.get("caption", "")) for n in doc.get("nodes", [])[:5])
    return _is_cjk_text(sample)


ZH_NODE_KINDS = {
    "claim": "核心论点",
    "evidence": "证据",
    "context": "背景",
    "problem": "问题",
    "solution": "方案",
    "counter": "反例/风险",
    "question": "关键疑问",
    "action": "行动项",
    "metric": "量化指标",
    "conclusion": "结论",
}

ZH_STATUSES = {
    "draft": "草稿",
    "verified": "已验证",
    "needs_evidence": "缺证据",
    "weak_logic": "逻辑薄弱",
    "todo": "待补",
}

ZH_EDGE_KINDS = {
    "support": "支撑",
    "oppose": "反驳",
    "infer": "推导",
    "qualify": "限定",
    "define": "定义",
    "sequence": "顺承",
    "associate": "关联",
}

ZH_NOTE_SLOTS = {
    "evidence": "证据",
    "critique": "审稿意见",
    "source": "来源",
    "todo": "待办",
}


def analyze_and_project(doc: dict[str, Any]) -> dict[str, Any]:
    """Compute deterministic hierarchical reading order + full structural & semantic lint."""
    frames, nodes, edges, constraints = _index_graph(doc)
    archetype = doc.get("archetype", "custom")
    mode = doc.get("mode", "full")

    # Unified item index (frames + nodes) with stable declaration order
    item_meta: dict[str, dict[str, Any]] = {}
    for idx, f in enumerate(doc.get("frames", [])):
        item_meta[f["id"]] = {
            "id": f["id"],
            "obj_type": "frame",
            "frame_kind": f.get("kind", "section"),
            "name": f.get("title") or f["id"],
            "parent": f.get("parent") or "",
            "sort_key": (int(f.get("order", idx + 1)), idx, f["id"]),
            "raw": f,
        }
    for idx, n in enumerate(doc.get("nodes", [])):
        item_meta[n["id"]] = {
            "id": n["id"],
            "obj_type": "node",
            "node_kind": n.get("kind", "claim"),
            "name": n.get("caption") or n.get("body", "")[:36] or n["id"],
            "parent": n.get("frame") or "",
            "sort_key": (10_000 + idx, idx, n["id"]),
            "raw": n,
        }

    path_cache: dict[str, list[str]] = {}

    def get_path(obj_id: str) -> list[str]:
        if obj_id in path_cache:
            return path_cache[obj_id]
        path: list[str] = []
        seen: set[str] = set()
        cur = obj_id
        while cur and cur in item_meta and cur not in seen:
            seen.add(cur)
            path.append(cur)
            cur = item_meta[cur]["parent"]
        path.reverse()
        path_cache[obj_id] = path
        return path

    issues: list[dict[str, Any]] = []

    def add_issue(severity: str, code: str, message: str, obj_id: str | None = None) -> None:
        issues.append({"severity": severity, "code": code, "message": message, "object_id": obj_id})

    # 1. Node basic integrity
    for n in doc.get("nodes", []):
        if not n.get("caption", "").strip() and not n.get("body", "").strip():
            add_issue("error", "empty-node", f"Node '{n['id']}' has empty caption and body.", n["id"])
        if n.get("frame") and n["frame"] not in frames:
            add_issue("error", "missing-frame", f"Node '{n['id']}' references missing frame '{n['frame']}'.", n["id"])

    # 2. Separate flow vs reference edges
    flow_edges: list[dict[str, Any]] = []
    references_by_target: dict[str, list[dict[str, Any]]] = defaultdict(list)
    referenced_source_nodes: set[str] = set()
    support_incoming: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    outgoing_all: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)

    for e in doc.get("edges", []):
        src, dst = _effective_endpoints(e)
        if src not in item_meta or dst not in item_meta:
            add_issue("error", "broken-edge", f"Edge '{e['id']}' references missing endpoint ({src} -> {dst}).", e["id"])
            continue
        role = e.get("text_role", "flow")
        direction = e.get("direction", "forward")
        if role == "reference":
            if direction == "both":
                add_issue(
                    "error",
                    "bidirectional-reference",
                    f"Reference edge '{e['id']}' is bidirectional; reference arrows must point toward the supported node.",
                    e["id"],
                )
                continue
            if src == dst or item_meta[src]["obj_type"] != "node" or item_meta[dst]["obj_type"] != "node":
                add_issue(
                    "error",
                    "reference-endpoints",
                    f"Reference edge '{e['id']}' must connect two distinct nodes (not frames).",
                    e["id"],
                )
                continue
            src_node = nodes[src]
            ref_text = (src_node.get("body") or src_node.get("caption") or "").strip()
            if not ref_text:
                add_issue("warning", "reference-empty", f"Reference node '{src}' has no text to attach.", src)
            references_by_target[dst].append(
                {
                    "node_id": src,
                    "caption": src_node.get("caption", ""),
                    "text": ref_text,
                    "edge_id": e["id"],
                    "kind": e.get("kind", "support"),
                    "label": e.get("label", ""),
                }
            )
            referenced_source_nodes.add(src)
            support_incoming[dst].append((src, e))
            outgoing_all[src].append((dst, e))
        else:
            if direction == "both":
                add_issue(
                    "error",
                    "bidirectional-flow",
                    f"Flow edge '{e['id']}' is bidirectional and cannot determine reading order.",
                    e["id"],
                )
                continue
            flow_edges.append(e)
            outgoing_all[src].append((dst, e))
            if e.get("kind") in ("support", "infer"):
                support_incoming[dst].append((src, e))

    # 3. Connected components of flow graph (union-find, Papergraph-faithful)
    flow_endpoints: set[str] = set()
    for e in flow_edges:
        src, dst = _effective_endpoints(e)
        flow_endpoints.add(src)
        flow_endpoints.add(dst)

    uf: dict[str, str] = {oid: oid for oid in flow_endpoints}

    def uf_find(x: str) -> str:
        root = x
        while uf[root] != root:
            root = uf[root]
        while uf[x] != root:
            nxt = uf[x]
            uf[x] = root
            x = nxt
        return root

    def uf_union(a: str, b: str) -> None:
        ra, rb = uf_find(a), uf_find(b)
        if ra != rb:
            uf[rb] = ra

    for e in flow_edges:
        src, dst = _effective_endpoints(e)
        uf_union(src, dst)

    # Container unification: if a frame's internal flow endpoints form 1 component, unify container with it.
    container_members: dict[str, list[str]] = {}
    for oid in sorted(flow_endpoints, key=lambda x: -len(get_path(x))):
        if item_meta[oid]["obj_type"] == "frame":
            members = [c for c in flow_endpoints if c != oid and oid in get_path(c)]
            container_members[oid] = members
    changed = True
    while changed:
        changed = False
        for cid, members in container_members.items():
            comps = {uf_find(m) for m in members}
            if len(comps) == 1:
                only = next(iter(comps))
                if uf_find(cid) != only:
                    uf_union(cid, only)
                    changed = True

    for cid, members in container_members.items():
        comps = {uf_find(m) for m in members}
        if len(comps) > 1:
            add_issue(
                "warning",
                "container-pages",
                f"Frame '{item_meta[cid]['name']}' contains {len(comps)} disconnected flow structures; connect them internally.",
                cid,
            )

    # Group flow edges by connected component preserving insertion order
    comp_edges: dict[str, list[dict[str, Any]]] = defaultdict(list)
    comp_order: list[str] = []
    for e in flow_edges:
        src, _ = _effective_endpoints(e)
        rep = uf_find(src)
        if rep not in comp_edges:
            comp_order.append(rep)
        comp_edges[rep].append(e)

    # Check orphan nodes (neither in flow nor attached as reference)
    node_ids = [n["id"] for n in doc.get("nodes", [])]
    orphan_nodes = [
        nid for nid in node_ids if nid not in flow_endpoints and nid not in referenced_source_nodes
    ]
    if len(node_ids) > 1:
        for nid in orphan_nodes:
            add_issue(
                "warning",
                "orphan-node",
                f"Node '{nid}' ({item_meta[nid]['name']}) is disconnected from both flow and reference edges.",
                nid,
            )

    if len(comp_order) > 1:
        add_issue(
            "warning",
            "multiple-components",
            f"Narrative flow splits into {len(comp_order)} disconnected components. Connect them with flow edges unless intentional.",
            None,
        )

    # 4. Build hierarchical ordered pages (exact Papergraph LCA + DFS + Kahn algorithm)
    pages: list[dict[str, Any]] = []
    blocked_nodes_all: list[str] = []

    def project_component(comp_idx: int, page_edges: list[dict[str, Any]]) -> dict[str, Any]:
        active: set[str] = set()
        links_by_scope: dict[str, list[tuple[str, str, dict[str, Any]]]] = defaultdict(list)

        for e in page_edges:
            src, dst = _effective_endpoints(e)
            for oid in (src, dst):
                active.update(get_path(oid))
            pa, pb = get_path(src), get_path(dst)
            shared = 0
            while shared < min(len(pa), len(pb)) and pa[shared] == pb[shared]:
                shared += 1
            if shared == len(pa) or shared == len(pb):
                add_issue(
                    "warning",
                    "container-boundary",
                    f"Flow edge '{e['id']}' connects a member with its enclosing frame/cluster and cannot order siblings.",
                    e["id"],
                )
                continue
            scope = "" if shared == 0 else pa[shared - 1]
            links_by_scope[scope].append((pa[shared], pb[shared], e))

        children_by_scope: dict[str, list[str]] = defaultdict(list)
        for oid in active:
            children_by_scope[item_meta[oid]["parent"]].append(oid)

        ordered_by_scope: dict[str, list[str]] = {}
        blocked: set[str] = set()

        for scope, ids in children_by_scope.items():
            id_set = set(ids)
            local = [lnk for lnk in links_by_scope.get(scope, []) if lnk[0] in id_set and lnk[1] in id_set]
            outgoing: dict[str, dict[str, list[dict[str, Any]]]] = {i: defaultdict(list) for i in ids}
            indegree: dict[str, int] = {i: 0 for i in ids}
            for u, v, edge in local:
                if v not in outgoing[u]:
                    indegree[v] += 1
                outgoing[u][v].append(edge)

            def edge_rank(elist: list[dict[str, Any]]) -> int:
                orders = [int(e["order"]) for e in elist if e.get("order") is not None and int(e["order"]) > 0]
                return min(orders) if orders else 10**9

            def scope_label() -> str:
                return f"component #{comp_idx + 1}" if not scope else f"frame '{item_meta[scope]['name']}'"

            roots = sorted([i for i in ids if indegree[i] == 0], key=lambda x: item_meta[x]["sort_key"])
            if len(roots) > 1:
                sev = "error" if (scope == "" and mode == "full" and archetype in ("paper", "rfc")) else "warning"
                add_issue(
                    sev,
                    "multiple-starts",
                    f"{scope_label()} has {len(roots)} disconnected reading starts ({', '.join(roots)}). Connect them with flow edges.",
                    roots[0],
                )

            # Ambiguous branch check with transitive shortcut elimination (Papergraph GraphFullText.cs:173-187)
            def reaches(start: str, target: str) -> bool:
                seen: set[str] = set()
                stack = [start]
                while stack:
                    cur = stack.pop()
                    if cur in seen:
                        continue
                    seen.add(cur)
                    if cur == target:
                        return True
                    stack.extend(outgoing[cur].keys())
                return False

            for u, targets_map in outgoing.items():
                if len(targets_map) > 1:
                    targets = list(targets_map.keys())
                    ambiguous = False
                    for i in range(len(targets)):
                        for j in range(i + 1, len(targets)):
                            if not reaches(targets[i], targets[j]) and not reaches(targets[j], targets[i]):
                                ambiguous = True
                                break
                        if ambiguous:
                            break
                    ranks = [edge_rank(elist) for elist in targets_map.values()]
                    if ambiguous and (10**9 in ranks or len(set(ranks)) != len(ranks)):
                        add_issue(
                            "warning",
                            "unordered-branch",
                            f"'{item_meta[u]['name']}' ({u}) fans out to incomparable parallel branches ({', '.join(targets)}) without distinct positive edge 'order' values.",
                            u,
                        )

            # DFS priority keeps each branch coherent; Kahn delays shared joins until all predecessors finish.
            priorities: dict[str, int] = {}
            stack = list(reversed(roots))
            while stack:
                cur = stack.pop()
                if cur in priorities:
                    continue
                priorities[cur] = len(priorities)
                nxt = sorted(
                    outgoing[cur].keys(),
                    key=lambda v: (edge_rank(outgoing[cur][v]), item_meta[v]["sort_key"]),
                )
                for v in reversed(nxt):
                    stack.append(v)
            for oid in sorted(ids, key=lambda x: item_meta[x]["sort_key"]):
                if oid not in priorities:
                    priorities[oid] = len(priorities)

            heap: list[tuple[int, tuple[Any, ...], str]] = [
                (priorities[i], item_meta[i]["sort_key"], i) for i in ids if indegree[i] == 0
            ]
            heapq.heapify(heap)
            result: list[str] = []
            while heap:
                _, _, cur = heapq.heappop(heap)
                result.append(cur)
                for nxt in outgoing[cur]:
                    indegree[nxt] -= 1
                    if indegree[nxt] == 0:
                        heapq.heappush(heap, (priorities[nxt], item_meta[nxt]["sort_key"], nxt))

            if len(result) < len(ids):
                rem = sorted([i for i in ids if i not in set(result)], key=lambda x: item_meta[x]["sort_key"])
                blocked.update(rem)
                add_issue(
                    "error",
                    "cycle",
                    f"Cycle detected in {scope_label()} blocking: {', '.join(rem)}. Break or reverse one flow edge.",
                    rem[0],
                )
                # Append remaining deterministically so visualization/outline still shows everything
                result.extend(rem)

            ordered_by_scope[scope] = result

        # Flatten hierarchy recursively into ordered pieces
        pieces: list[dict[str, Any]] = []
        visited_flat: set[str] = set()

        def emit_scope(scope: str, frame_stack: list[str]) -> None:
            for oid in ordered_by_scope.get(scope, []):
                if oid in visited_flat:
                    continue
                visited_flat.add(oid)
                meta = item_meta[oid]
                if meta["obj_type"] == "frame":
                    emit_scope(oid, frame_stack + [oid])
                else:
                    raw = meta["raw"]
                    # Incoming flow edges to annotate transitions
                    in_edges = [
                        {
                            "id": e["id"],
                            "from": _effective_endpoints(e)[0],
                            "kind": e.get("kind", "infer"),
                            "label": e.get("label", ""),
                        }
                        for e in page_edges
                        if _effective_endpoints(e)[1] == oid
                    ]
                    pieces.append(
                        {
                            "node_id": oid,
                            "caption": raw.get("caption", ""),
                            "body": raw.get("body", ""),
                            "kind": raw.get("kind", "claim"),
                            "status": raw.get("status", "draft"),
                            "locked": bool(raw.get("locked", False)),
                            "frame_path": list(frame_stack),
                            "references": references_by_target.get(oid, []),
                            "incoming_flow": in_edges,
                            "agent_notes": raw.get("agent_notes", []),
                            "author_note": raw.get("author_note", ""),
                            "blocked": oid in blocked,
                        }
                    )

        emit_scope("", [])
        blocked_nodes_all.extend(sorted(blocked))
        return {
            "component_index": comp_idx + 1,
            "pieces": pieces,
            "ordered_by_scope": ordered_by_scope,
            "blocked_nodes": sorted(blocked),
        }

    for idx, rep in enumerate(comp_order):
        pages.append(project_component(idx, comp_edges[rep]))

    # Special case: single-node graph or graph with nodes but zero flow edges
    if not pages and doc.get("nodes"):
        pieces = []
        for n in doc.get("nodes", []):
            nid = n["id"]
            if nid in referenced_source_nodes:
                continue
            f_path = [p for p in get_path(nid)[:-1]]
            pieces.append(
                {
                    "node_id": nid,
                    "caption": n.get("caption", ""),
                    "body": n.get("body", ""),
                    "kind": n.get("kind", "claim"),
                    "status": n.get("status", "draft"),
                    "locked": bool(n.get("locked", False)),
                    "frame_path": f_path,
                    "references": references_by_target.get(nid, []),
                    "incoming_flow": [],
                    "agent_notes": n.get("agent_notes", []),
                    "author_note": n.get("author_note", ""),
                    "blocked": False,
                }
            )
        if pieces:
            pages.append({"component_index": 1, "pieces": pieces, "ordered_by_scope": {}, "blocked_nodes": []})

    # 5. Argumentation, Evidence & Status Checks
    for n in doc.get("nodes", []):
        nid = n["id"]
        nkind = n.get("kind", "claim")
        status = n.get("status", "draft")
        if status == "needs_evidence":
            add_issue("warning", "needs-evidence", f"Node '{nid}' ({n.get('caption')}) is explicitly flagged as needing evidence.", nid)
        elif status == "weak_logic":
            add_issue("warning", "weak-logic", f"Node '{nid}' ({n.get('caption')}) is explicitly flagged for weak logic.", nid)

        if nkind == "claim":
            has_ref = bool(references_by_target.get(nid))
            has_ev_support = any(
                (src in nodes and (nodes[src].get("kind") in EVIDENCE_BEARING_KINDS or nodes[src].get("status") == "verified"))
                for src, e in support_incoming.get(nid, [])
                if e.get("kind") == "support" or e.get("text_role") == "reference"
            )
            has_ev_note = any(
                note.get("slot") == "evidence" and (note.get("text") or note.get("source"))
                for note in n.get("agent_notes", [])
            )
            if not (has_ref or has_ev_support or has_ev_note):
                sev = "error" if (archetype == "paper" and mode == "full") else "warning"
                add_issue(
                    sev,
                    "unsupported-claim",
                    f"Claim '{nid}' ({n.get('caption')}) has no attached reference/evidence node or evidence note.",
                    nid,
                )

        if nkind in EVIDENCE_BEARING_KINDS:
            if not outgoing_all.get(nid):
                add_issue(
                    "warning",
                    "dangling-evidence",
                    f"Evidence/metric node '{nid}' ({n.get('caption')}) does not support or connect to any claim or narrative node.",
                    nid,
                )

        if nkind == "counter" and mode == "full" and archetype in ("paper", "rfc"):
            if not outgoing_all.get(nid):
                add_issue(
                    "warning",
                    "unaddressed-counter",
                    f"Counter/risk node '{nid}' ({n.get('caption')}) has no outgoing mitigation, qualification, or response.",
                    nid,
                )

    # 6. User Constraint Coverage Checks
    valid_obj_ids = set(frames) | set(nodes)
    for c in doc.get("constraints", []):
        cid = c["id"]
        prio = c.get("priority", "must")
        sat = [x for x in c.get("satisfied_by", []) if x in valid_obj_ids]
        missing_refs = [x for x in c.get("satisfied_by", []) if x not in valid_obj_ids]
        if missing_refs:
            add_issue(
                "error",
                "broken-constraint-link",
                f"Constraint '{cid}' references non-existent IDs: {', '.join(missing_refs)}.",
                cid,
            )
        if prio == "must" and not sat:
            add_issue(
                "error",
                "uncovered-constraint",
                f"MUST constraint '{cid}' (\"{c.get('text')}\") is not bound to any node or frame.",
                cid,
            )
        elif prio == "should" and not sat:
            add_issue(
                "warning",
                "uncovered-constraint",
                f"SHOULD constraint '{cid}' (\"{c.get('text')}\") is not bound to any node or frame.",
                cid,
            )

    # 7. Archetype Stage Completeness Checks (full mode only)
    present_kinds = {n.get("kind") for n in doc.get("nodes", [])}
    if mode == "full" and doc.get("nodes"):
        if archetype == "paper":
            if "problem" not in present_kinds:
                add_issue("warning", "archetype-missing-stage", "Paper graph has no 'problem' node defining the research gap.", None)
            if not ({"claim", "solution"} & present_kinds):
                add_issue("warning", "archetype-missing-stage", "Paper graph has no 'claim' or 'solution' node.", None)
            if not (EVIDENCE_BEARING_KINDS & present_kinds):
                add_issue("warning", "archetype-missing-stage", "Paper graph has no 'evidence' or 'metric' node.", None)
        elif archetype == "rfc":
            if not ({"problem", "context"} & present_kinds):
                add_issue("warning", "archetype-missing-stage", "RFC graph has no 'problem' or 'context' node.", None)
            if "solution" not in present_kinds:
                add_issue("warning", "archetype-missing-stage", "RFC graph has no 'solution' node.", None)
            if "counter" not in present_kinds:
                add_issue("warning", "archetype-missing-stage", "RFC graph has no 'counter' (trade-off/risk) node.", None)
        elif archetype == "report":
            if not ({"conclusion", "claim", "metric", "evidence"} & present_kinds):
                add_issue("warning", "archetype-missing-stage", "Report graph lacks headline outcome ('conclusion'/'claim'/'metric').", None)
            if "action" not in present_kinds:
                add_issue("info", "archetype-missing-stage", "Report graph has no 'action' (next step) node.", None)
        elif archetype == "article":
            if "claim" not in present_kinds:
                add_issue("warning", "archetype-missing-stage", "Article graph has no central 'claim' node.", None)
            if not (EVIDENCE_BEARING_KINDS & present_kinds):
                add_issue("warning", "archetype-missing-stage", "Article graph has no supporting 'evidence' or 'metric' node.", None)

    errors = [i for i in issues if i["severity"] == "error"]
    warnings = [i for i in issues if i["severity"] == "warning"]
    infos = [i for i in issues if i["severity"] == "info"]
    score = max(0, 100 - 20 * len(errors) - 6 * len(warnings) - 2 * len(infos))

    return {
        "title": doc.get("title", ""),
        "archetype": archetype,
        "mode": mode,
        "revision": doc.get("revision", 1),
        "pages": pages,
        "issues": issues,
        "summary": {
            "frames": len(frames),
            "nodes": len(nodes),
            "edges": len(edges),
            "flow_edges": len(flow_edges),
            "reference_edges": sum(len(v) for v in references_by_target.values()),
            "constraints": len(constraints),
            "orphan_nodes": orphan_nodes,
            "blocked_nodes": sorted(set(blocked_nodes_all)),
            "errors": len(errors),
            "warnings": len(warnings),
            "infos": len(infos),
            "readiness_score": score,
            "passed": len(errors) == 0,
        },
    }


# ---------------------------------------------------------------------------
# Projections: outline / skeleton / prose
# ---------------------------------------------------------------------------


def render_projection(
    doc: dict[str, Any],
    analysis: dict[str, Any],
    *,
    fmt: str = "outline",
    comment_style: str = "md",
) -> str:
    frames = {f["id"]: f for f in doc.get("frames", [])}
    lines: list[str] = []
    title = doc.get("title") or "Untitled LogicGraph"

    if fmt == "prose":
        page_blocks: list[str] = []
        for page in analysis["pages"]:
            cur_frames: list[str] = []
            parts: list[str] = []
            for piece in page["pieces"]:
                fp = piece["frame_path"]
                # Emit heading when entering a new section frame
                if fp != cur_frames:
                    common = 0
                    while common < min(len(fp), len(cur_frames)) and fp[common] == cur_frames[common]:
                        common += 1
                    for depth in range(common, len(fp)):
                        fobj = frames.get(fp[depth], {})
                        if fobj.get("kind", "section") == "section":
                            hashes = "#" * min(depth + 2, 6)
                            parts.append(f"\n{hashes} {fobj.get('title', fp[depth])}\n")
                    cur_frames = fp
                body = (piece["body"] or piece["caption"]).strip()
                refs = piece.get("references", [])
                if refs:
                    cjk = _is_cjk_text(body)
                    op, sep, cl = ("（", "；", "）") if cjk else (" (", "; ", ")")
                    ref_str = op + sep.join(r["text"] for r in refs if r.get("text")) + cl
                    body = body + ref_str
                parts.append(body)
            page_blocks.append("\n\n".join(p.strip() for p in parts if p.strip()))
        return f"# {title}\n\n" + "\n\n---\n\n".join(page_blocks) + "\n"

    # outline or skeleton
    zh = _is_zh_doc(doc)
    lines.append(f"# {title}")
    meta = doc.get("metadata", {})
    if zh:
        meta_bits = [f"文体: `{doc.get('archetype')}`", f"模式: `{doc.get('mode')}`", f"版本: `v{doc.get('revision')}`"]
        if meta.get("audience"):
            meta_bits.append(f"目标读者: {meta['audience']}")
        if meta.get("goal"):
            meta_bits.append(f"核心目标: {meta['goal']}")
    else:
        meta_bits = [f"Archetype: `{doc.get('archetype')}`", f"Mode: `{doc.get('mode')}`", f"Rev: `v{doc.get('revision')}`"]
        if meta.get("audience"):
            meta_bits.append(f"Audience: {meta['audience']}")
        if meta.get("goal"):
            meta_bits.append(f"Goal: {meta['goal']}")
    lines.append("> " + " | ".join(meta_bits))
    lines.append("")

    # Constraints header
    constraints = doc.get("constraints", [])
    if constraints:
        lines.append("## 生效约束清单" if zh else "## Active Constraints")
        for c in constraints:
            sat = ", ".join(c.get("satisfied_by", [])) or ("未绑定" if zh else "UNBOUND")
            prio_lbl = {"must": "必须", "should": "建议", "avoid": "避免"}.get(c.get("priority", "must"), c.get("priority", "must")) if zh else c.get("priority", "must").upper()
            bound_lbl = "已承接节点" if zh else "bound"
            lines.append(f"- **[{prio_lbl}]** `{c['id']}`: {c.get('text')} _({bound_lbl}: {sat})_")
        lines.append("")

    def anchor(nid: str) -> str:
        return f"% lg:node {nid}" if comment_style == "tex" else f"<!-- lg:node {nid} -->"

    for p_idx, page in enumerate(analysis["pages"]):
        if len(analysis["pages"]) > 1:
            lines.append(f"## 独立分支 {p_idx + 1}" if zh else f"## Component {p_idx + 1}")
            lines.append("")
        cur_frames: list[str] = []
        for step_idx, piece in enumerate(page["pieces"], 1):
            fp = piece["frame_path"]
            if fp != cur_frames:
                common = 0
                while common < min(len(fp), len(cur_frames)) and fp[common] == cur_frames[common]:
                    common += 1
                for depth in range(common, len(fp)):
                    fid = fp[depth]
                    fobj = frames.get(fid, {})
                    hashes = "#" * min(depth + 2, 6)
                    badge = (" [论证组]" if zh else " [cluster]") if fobj.get("kind") == "cluster" else ""
                    lines.append(f"{hashes} {fobj.get('title', fid)}{badge} (`{fid}`)")
                    if fobj.get("summary"):
                        lines.append(f"_{fobj['summary']}_")
                    lines.append("")
                cur_frames = fp

            nid = piece["node_id"]
            kind_lbl = ZH_NODE_KINDS.get(piece["kind"], piece["kind"]) if zh else piece["kind"]
            status_tag = ZH_STATUSES.get(piece["status"], piece["status"]) if zh else piece["status"]
            lock_tag = " 🔒" if piece["locked"] else ""
            if fmt == "skeleton":
                lines.append(anchor(nid))
                lines.append(f"### {piece['caption'] or nid} (`{nid}` · {kind_lbl} · {status_tag}{lock_tag})")
                if piece["incoming_flow"]:
                    trans = ", ".join(
                        f"← `{e['from']}` ({(ZH_EDGE_KINDS.get(e['kind'], e['kind']) if zh else e['kind'])}{': ' + e['label'] if e['label'] else ''})"
                        for e in piece["incoming_flow"]
                    )
                    lines.append(f"- **{'逻辑衔接' if zh else 'Transition'}**: {trans}")
                lines.append(f"- **{'核心论点/内容' if zh else 'Core Claim / Point'}**: {piece['body'] or ('(在此展开)' if zh else '(expand here)')}")
                for r in piece.get("references", []):
                    lines.append(f"- **[{'证据' if zh else 'EVIDENCE'} `{r['node_id']}`]**: {r['text']}")
                for note in piece.get("agent_notes", []):
                    src = f" _({'来源' if zh else 'source'}: {note['source']})_" if note.get("source") else ""
                    slot_lbl = ZH_NOTE_SLOTS.get(note["slot"], note["slot"]) if zh else note["slot"].upper()
                    lines.append(f"- **[{slot_lbl}]**: {note['text']}{src}")
                if piece.get("author_note"):
                    lines.append(f"- **[{'作者批注 🔒' if zh else 'AUTHOR NOTE 🔒'}]**: {piece['author_note']}")
                lines.append("")
            else:
                trans = ""
                if piece["incoming_flow"]:
                    trans_bits = [
                        f"`{e['from']}` --{(ZH_EDGE_KINDS.get(e['kind'], e['kind']) if zh else e['kind'])}{':' + e['label'] if e['label'] else ''}-->"
                        for e in piece["incoming_flow"]
                    ]
                    trans = (" | 承接自 " if zh else " | from ") + ", ".join(trans_bits)
                lines.append(
                    f"{step_idx}. **`{nid}` [{kind_lbl}/{status_tag}{lock_tag}] {piece['caption']}**{trans}"
                )
                if piece["body"]:
                    lines.append(f"   - {piece['body']}")
                for r in piece.get("references", []):
                    lbl = f"（{r['label']}）" if (zh and r.get("label")) else (f" ({r['label']})" if r.get("label") else "")
                    lines.append(f"   - 📎 {'证据' if zh else 'Evidence'} `{r['node_id']}`{lbl}: {r['text']}")
                for note in piece.get("agent_notes", []):
                    src = f" [{note['source']}]" if note.get("source") else ""
                    slot_lbl = ZH_NOTE_SLOTS.get(note["slot"], note["slot"]) if zh else note["slot"]
                    lines.append(f"   - 📝 {slot_lbl}: {note['text']}{src}")
                if piece.get("author_note"):
                    lines.append(f"   - 🔒 {'作者批注' if zh else 'Author note'}: {piece['author_note']}")
        lines.append("")

    # Lint summary footer
    s = analysis["summary"]
    if zh:
        lines.append(
            f"---\n**逻辑体检就绪度**: `{s['readiness_score']}/100` "
            f"（错误: {s['errors']}，警告: {s['warnings']}，提示: {s['infos']}）"
        )
    else:
        lines.append(
            f"---\n**Lint Readiness**: `{s['readiness_score']}/100` "
            f"(errors: {s['errors']}, warnings: {s['warnings']}, infos: {s['infos']})"
        )
    if analysis["issues"]:
        for iss in analysis["issues"]:
            oid = f" `{iss['object_id']}`" if iss.get("object_id") else ""
            lines.append(f"- [{iss['severity'].upper()}] `{iss['code']}`{oid}: {iss['message']}")
    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------------
# Mermaid Renderer
# ---------------------------------------------------------------------------


def _mermaid_escape(text: str, max_len: int = 44) -> str:
    clean = " ".join(text.replace('"', "'").replace("\n", " ").split())
    if len(clean) > max_len:
        clean = clean[: max_len - 1] + "…"
    return clean


def _mermaid_node_decl(node: dict[str, Any]) -> str:
    nid = node["id"]
    nkind = node.get("kind", "claim")
    lock = " 🔒" if node.get("locked") else ""
    label = _mermaid_escape(node.get("caption") or node.get("body") or nid)
    txt = f'"{nid}: {label}{lock}"'
    if nkind in ("evidence", "metric"):
        return f"{nid}([{txt}])"
    if nkind == "question":
        return f"{nid}{{{txt}}}"
    if nkind == "problem":
        return f"{nid}[[{txt}]]"
    if nkind == "action":
        return f"{nid}[/{txt}/]"
    if nkind == "counter":
        return f"{nid}{{{{{txt}}}}}"
    return f"{nid}[{txt}]"


def render_mermaid(doc: dict[str, Any], direction: str = "TD") -> str:
    zh = _is_zh_doc(doc)
    lines: list[str] = [f"flowchart {direction}"]
    frames = doc.get("frames", [])
    nodes = doc.get("nodes", [])
    edges = doc.get("edges", [])

    children_frames: dict[str | None, list[dict[str, Any]]] = defaultdict(list)
    for f in sorted(frames, key=lambda x: (int(x.get("order", 0)), x["id"])):
        children_frames[f.get("parent") or None].append(f)

    nodes_by_frame: dict[str | None, list[dict[str, Any]]] = defaultdict(list)
    for n in nodes:
        nodes_by_frame[n.get("frame") or None].append(n)

    def emit_frame(frame: dict[str, Any], indent: str) -> None:
        fid = frame["id"]
        badge = "◎ " if frame.get("kind") == "cluster" else "□ "
        title = _mermaid_escape(frame.get("title") or fid, 48)
        lines.append(f'{indent}subgraph {fid}["{badge}{title}"]')
        for n in nodes_by_frame.get(fid, []):
            lines.append(f"{indent}    {_mermaid_node_decl(n)}")
        for sub in children_frames.get(fid, []):
            emit_frame(sub, indent + "    ")
        lines.append(f"{indent}end")

    for n in nodes_by_frame.get(None, []):
        lines.append(f"    {_mermaid_node_decl(n)}")
    for f in children_frames.get(None, []):
        emit_frame(f, "    ")

    lines.append("")
    for e in edges:
        src, dst = _effective_endpoints(e)
        role = e.get("text_role", "flow")
        ekind = e.get("kind", "infer")
        ekind_lbl = ZH_EDGE_KINDS.get(ekind, ekind) if zh else ekind
        lbl_parts: list[str] = []
        if e.get("order"):
            lbl_parts.append(f"#{e['order']}")
        lbl_parts.append(ekind_lbl)
        if e.get("label"):
            lbl_parts.append(_mermaid_escape(e["label"], 24))
        lbl = " ".join(lbl_parts)
        if e.get("direction") == "both":
            arrow = "<-->" if role == "flow" else "<-.->"
        elif role == "reference":
            arrow = "-.->"
        else:
            arrow = "-->"
        lines.append(f'    {src} {arrow}|"{lbl}"| {dst}')

    # Status styling
    lines.extend(
        [
            "",
            "    classDef verified fill:#e6f4ea,stroke:#1e8e3e,color:#0d3d1a,stroke-width:1.5px;",
            "    classDef needs_evidence fill:#fef3c7,stroke:#d97706,color:#78350f,stroke-width:2px;",
            "    classDef weak_logic fill:#fee2e2,stroke:#dc2626,color:#7f1d1d,stroke-width:2px;",
            "    classDef draft fill:#eff6ff,stroke:#3b82f6,color:#1e3a8a,stroke-width:1.5px;",
            "    classDef todo fill:#f3e8ff,stroke:#7c3aed,color:#4c1d95,stroke-dasharray: 4 2;",
            "    classDef locked stroke-width:3px;",
        ]
    )
    for n in nodes:
        st = n.get("status", "draft")
        if st in NODE_STATUSES:
            lines.append(f"    class {n['id']} {st};")
        if n.get("locked"):
            lines.append(f"    class {n['id']} locked;")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Draft Parity Checker
# ---------------------------------------------------------------------------


def check_draft_parity(doc: dict[str, Any], analysis: dict[str, Any], draft_text: str) -> dict[str, Any]:
    projected_ids = [p["node_id"] for page in analysis["pages"] for p in page["pieces"]]
    anchor_matches = re.findall(r"(?:<!--\s*lg:node\s+([A-Za-z0-9_.-]+)\s*-->|%\s*lg:node\s+([A-Za-z0-9_.-]+))", draft_text)
    found_anchors = [a or b for a, b in anchor_matches]

    nodes = {n["id"]: n for n in doc.get("nodes", [])}
    missing_nodes: list[str] = []
    out_of_order: list[dict[str, Any]] = []
    extra_anchors: list[str] = []
    mode_used = "anchor" if found_anchors else "heuristic"

    if found_anchors:
        found_set = set(found_anchors)
        missing_nodes = [nid for nid in projected_ids if nid not in found_set]
        extra_anchors = [nid for nid in found_anchors if nid not in nodes]
        # Check relative order of common nodes
        pos_in_draft = {nid: idx for idx, nid in enumerate(found_anchors)}
        last_pos = -1
        last_id = None
        for nid in projected_ids:
            if nid in pos_in_draft:
                if pos_in_draft[nid] < last_pos:
                    out_of_order.append({"node_id": nid, "expected_after": last_id})
                else:
                    last_pos = pos_in_draft[nid]
                    last_id = nid
    else:
        lower_draft = draft_text.lower()
        for nid in projected_ids:
            node = nodes[nid]
            caption = (node.get("caption") or "").strip()
            # Match either caption substring or >=50% of meaningful tokens
            tokens = [t for t in re.findall(r"[\w\u4e00-\u9fff]{2,}", caption.lower()) if len(t) >= 2]
            if caption and caption.lower() in lower_draft:
                continue
            if tokens:
                hits = sum(1 for t in tokens if t in lower_draft)
                if hits / len(tokens) >= 0.5:
                    continue
            missing_nodes.append(nid)

    unresolved_markers = re.findall(r"(?:\[EVIDENCE[^\]]*\]|TODO|TBD|NEEDS_EVIDENCE)", draft_text)
    avoid_constraints = [c for c in doc.get("constraints", []) if c.get("priority") == "avoid"]
    must_constraints = [c for c in doc.get("constraints", []) if c.get("priority") == "must"]

    return {
        "mode": mode_used,
        "projected_nodes": len(projected_ids),
        "covered_nodes": len(projected_ids) - len(missing_nodes),
        "coverage_ratio": round((len(projected_ids) - len(missing_nodes)) / max(1, len(projected_ids)), 3),
        "missing_nodes": missing_nodes,
        "out_of_order": out_of_order,
        "extra_anchors": extra_anchors,
        "unresolved_markers": unresolved_markers,
        "must_constraints_count": len(must_constraints),
        "avoid_constraints": [{"id": c["id"], "text": c["text"]} for c in avoid_constraints],
        "passed": len(missing_nodes) == 0 and len(out_of_order) == 0 and len(unresolved_markers) == 0,
    }


# ---------------------------------------------------------------------------
# Diff & Undo
# ---------------------------------------------------------------------------


def diff_graphs(old_doc: dict[str, Any], new_doc: dict[str, Any]) -> dict[str, Any]:
    def section_diff(key: str) -> dict[str, Any]:
        old_map = {x["id"]: x for x in old_doc.get(key, [])}
        new_map = {x["id"]: x for x in new_doc.get(key, [])}
        added = sorted(set(new_map) - set(old_map))
        removed = sorted(set(old_map) - set(new_map))
        modified = sorted(i for i in (set(old_map) & set(new_map)) if old_map[i] != new_map[i])
        return {"added": added, "removed": removed, "modified": modified}

    return {
        "from_revision": old_doc.get("revision"),
        "to_revision": new_doc.get("revision"),
        "frames": section_diff("frames"),
        "nodes": section_diff("nodes"),
        "edges": section_diff("edges"),
        "constraints": section_diff("constraints"),
    }


def list_snapshots(graph_path: Path) -> list[tuple[int, Path]]:
    hdir = history_dir_for(graph_path)
    if not hdir.exists():
        return []
    snaps: list[tuple[int, Path]] = []
    for p in sorted(hdir.glob("rev_*.json")):
        m = re.match(r"rev_(\d+)\.json$", p.name)
        if m:
            snaps.append((int(m.group(1)), p))
    return sorted(snaps, key=lambda x: x[0])


# ---------------------------------------------------------------------------
# CLI Implementation
# ---------------------------------------------------------------------------


def _parse_bool(val: str) -> bool:
    low = val.strip().lower()
    if low in ("true", "1", "yes", "on"):
        return True
    if low in ("false", "0", "no", "off"):
        return False
    raise GraphError("INVALID_BOOL", f"Expected true/false, got: {val}")


def _print_result(obj: Any, as_json: bool) -> None:
    if as_json:
        print(json.dumps(obj, ensure_ascii=False, indent=2))
    else:
        print(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, indent=2))


def cmd_init(args: argparse.Namespace) -> None:
    path = Path(args.file)
    if path.exists() and not args.force:
        raise GraphError("ALREADY_EXISTS", f"Graph file already exists: {path} (use --force to overwrite)")
    mode = args.mode or ("light" if args.archetype == "report" else "full")
    doc = make_seed_graph(
        title=args.title,
        archetype=args.archetype,
        mode=mode,
        audience=args.audience or "",
        goal=args.goal or "",
        language=args.language or "zh",
        seed=args.seed,
    )
    atomic_write_json(path, doc)
    _print_result(
        {"ok": True, "path": str(path), "revision": doc["revision"], "archetype": doc["archetype"], "mode": doc["mode"]}
        if args.json
        else f"Initialized LogicGraph at {path} (archetype={doc['archetype']}, mode={doc['mode']}, rev=1)",
        args.json,
    )


def cmd_show(args: argparse.Namespace) -> None:
    doc = load_graph(Path(args.file))
    analysis = analyze_and_project(doc)
    if args.json:
        _print_result({"graph": doc, "summary": analysis["summary"], "issues": analysis["issues"]}, True)
        return
    s = analysis["summary"]
    lock_str = " [READ-ONLY]" if doc.get("read_only") else ""
    lines = [
        f"Title: {doc.get('title')}{lock_str}",
        f"Archetype: {doc.get('archetype')} | Mode: {doc.get('mode')} | Revision: v{doc.get('revision')}",
        f"Counts: {s['frames']} frames, {s['nodes']} nodes, {s['edges']} edges ({s['flow_edges']} flow, {s['reference_edges']} reference), {s['constraints']} constraints",
        f"Lint Readiness: {s['readiness_score']}/100 (errors={s['errors']}, warnings={s['warnings']}, infos={s['infos']})",
    ]
    if doc.get("constraints"):
        lines.append("\nConstraints:")
        for c in doc["constraints"]:
            sat = ", ".join(c.get("satisfied_by", [])) or "UNBOUND"
            lines.append(f"  - [{c['priority'].upper()}] {c['id']}: {c['text']} -> [{sat}]")
    if doc.get("nodes"):
        lines.append("\nNodes:")
        for n in doc["nodes"]:
            lk = " 🔒" if n.get("locked") else ""
            fr = f" @{n['frame']}" if n.get("frame") else ""
            lines.append(f"  - {n['id']} [{n['kind']}/{n['status']}{lk}]{fr}: {n.get('caption')}")
    print("\n".join(lines))


def _run_single_or_batch(
    path: Path,
    ops: list[dict[str, Any]],
    *,
    actor: str,
    summary: str,
    expect_revision: int | None = None,
    request_id: str | None = None,
    as_json: bool = False,
) -> None:
    before = load_graph(path)
    after, idempotent = apply_operations(
        before,
        ops,
        actor=actor,
        expect_revision=expect_revision,
        request_id=request_id,
    )
    if not idempotent:
        save_graph(path, before, after, request_id=request_id, summary=summary)
    res = {
        "ok": True,
        "path": str(path),
        "revision": after["revision"],
        "idempotent_replay": idempotent,
        "ops_applied": 0 if idempotent else len(ops),
    }
    _print_result(
        res if as_json else f"Applied {res['ops_applied']} op(s) to {path} -> rev v{after['revision']}",
        as_json,
    )


def cmd_edit(args: argparse.Namespace) -> None:
    if args.ops_file:
        raw = sys.stdin.read() if args.ops_file == "-" else Path(args.ops_file).read_text(encoding="utf-8")
    elif args.ops:
        raw = args.ops
    else:
        raise GraphError("MISSING_OPS", "Provide either --ops '<json>' or --ops-file <path|->.")
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise GraphError("INVALID_OPS_JSON", f"Failed to parse operations JSON: {exc}") from exc
    ops = parsed["ops"] if isinstance(parsed, dict) and "ops" in parsed else parsed
    if not isinstance(ops, list):
        raise GraphError("INVALID_OPS", "Operations payload must be a JSON array or {\"ops\": [...]}.")
    _run_single_or_batch(
        Path(args.file),
        ops,
        actor=args.actor,
        summary=args.summary or f"Batch edit ({len(ops)} ops)",
        expect_revision=args.expect_revision,
        request_id=args.request_id,
        as_json=args.json,
    )


def cmd_add_frame(args: argparse.Namespace) -> None:
    op: dict[str, Any] = {
        "op": "add_frame",
        "id": args.id,
        "title": args.title,
        "kind": args.kind,
        "parent": args.parent,
        "summary": args.summary or "",
    }
    if args.order is not None:
        op["order"] = args.order
    _run_single_or_batch(Path(args.file), [op], actor=args.actor, summary=f"Add frame {args.id or args.title}", as_json=args.json)


def cmd_add_node(args: argparse.Namespace) -> None:
    notes: list[dict[str, str]] = []
    if args.evidence or args.source:
        rec = {"slot": "evidence", "text": args.evidence or ""}
        if args.source:
            rec["source"] = args.source
        notes.append(rec)
    op: dict[str, Any] = {
        "op": "add_node",
        "id": args.id,
        "caption": args.caption,
        "body": args.body or "",
        "kind": args.kind,
        "frame": args.frame,
        "status": args.status,
        "tags": args.tag or [],
        "agent_notes": notes,
    }
    _run_single_or_batch(Path(args.file), [op], actor=args.actor, summary=f"Add node {args.id or args.caption}", as_json=args.json)


def cmd_update_node(args: argparse.Namespace) -> None:
    ops: list[dict[str, Any]] = []
    upd: dict[str, Any] = {"op": "update_node", "id": args.id}
    for field in ("caption", "body", "kind", "frame", "status"):
        val = getattr(args, field, None)
        if val is not None:
            upd[field] = None if (field == "frame" and val == "") else val
    if args.author_note is not None:
        upd["author_note"] = args.author_note
    if args.locked is not None:
        upd["locked"] = _parse_bool(args.locked)
    if len(upd) > 2:
        ops.append(upd)
    if args.add_note_text is not None:
        note_op: dict[str, Any] = {
            "op": "append_agent_note",
            "id": args.id,
            "slot": args.add_note_slot or "evidence",
            "text": args.add_note_text,
        }
        if args.add_note_source:
            note_op["source"] = args.add_note_source
        ops.append(note_op)
    if not ops:
        raise GraphError("NO_CHANGES", "No update fields provided.")
    _run_single_or_batch(Path(args.file), ops, actor=args.actor, summary=f"Update node {args.id}", as_json=args.json)


def cmd_remove_node(args: argparse.Namespace) -> None:
    op = {"op": "remove_node", "id": args.id, "cascade_edges": not args.no_cascade}
    _run_single_or_batch(Path(args.file), [op], actor=args.actor, summary=f"Remove node {args.id}", as_json=args.json)


def cmd_add_edge(args: argparse.Namespace) -> None:
    op: dict[str, Any] = {
        "op": "add_edge",
        "id": args.id,
        "from": args.src,
        "to": args.dst,
        "kind": args.kind,
        "text_role": args.role,
        "direction": args.direction,
        "label": args.label or "",
    }
    if args.order is not None:
        op["order"] = args.order
    _run_single_or_batch(Path(args.file), [op], actor=args.actor, summary=f"Add edge {args.src}->{args.dst}", as_json=args.json)


def cmd_remove_edge(args: argparse.Namespace) -> None:
    op = {"op": "remove_edge", "id": args.id}
    _run_single_or_batch(Path(args.file), [op], actor=args.actor, summary=f"Remove edge {args.id}", as_json=args.json)


def cmd_add_constraint(args: argparse.Namespace) -> None:
    sat = [x.strip() for x in (args.satisfied_by or "").split(",") if x.strip()]
    op = {
        "op": "add_constraint",
        "id": args.id,
        "text": args.text,
        "priority": args.priority,
        "owner": args.owner,
        "satisfied_by": sat,
    }
    _run_single_or_batch(Path(args.file), [op], actor=args.actor, summary=f"Add constraint {args.id or ''}", as_json=args.json)


def cmd_bind_constraint(args: argparse.Namespace) -> None:
    path = Path(args.file)
    doc = load_graph(path)
    cmap = {c["id"]: c for c in doc.get("constraints", [])}
    if args.id not in cmap:
        raise GraphError("MISSING_CONSTRAINT", f"Constraint '{args.id}' not found.")
    cur = list(cmap[args.id].get("satisfied_by", []))
    incoming = [x.strip() for x in args.nodes.split(",") if x.strip()]
    if args.mode == "set":
        new_sat = incoming
    elif args.mode == "remove":
        rem = set(incoming)
        new_sat = [x for x in cur if x not in rem]
    else:
        new_sat = cur + [x for x in incoming if x not in cur]
    op = {"op": "update_constraint", "id": args.id, "satisfied_by": new_sat}
    _run_single_or_batch(path, [op], actor=args.actor, summary=f"Bind constraint {args.id}", as_json=args.json)


def cmd_set_protection(args: argparse.Namespace) -> None:
    ops: list[dict[str, Any]] = []
    if args.read_only is not None:
        ops.append({"op": "set_metadata", "read_only": _parse_bool(args.read_only)})
    for nid in args.lock_node or []:
        ops.append({"op": "update_node", "id": nid, "locked": True})
    for nid in args.unlock_node or []:
        ops.append({"op": "update_node", "id": nid, "locked": False})
    for fid in args.lock_frame or []:
        ops.append({"op": "update_frame", "id": fid, "locked": True})
    for fid in args.unlock_frame or []:
        ops.append({"op": "update_frame", "id": fid, "locked": False})
    if not ops:
        raise GraphError("NO_CHANGES", "Provide --read-only or --lock-*/--unlock-* options.")
    _run_single_or_batch(Path(args.file), ops, actor=args.actor, summary="Update protection locks", as_json=args.json)


def cmd_lint(args: argparse.Namespace) -> None:
    doc = load_graph(Path(args.file))
    analysis = analyze_and_project(doc)
    s = analysis["summary"]
    if args.json:
        _print_result({"summary": s, "issues": analysis["issues"]}, True)
    else:
        status = "PASS" if s["passed"] else "FAIL"
        print(
            f"[{status}] Readiness {s['readiness_score']}/100 | "
            f"errors={s['errors']}, warnings={s['warnings']}, infos={s['infos']} "
            f"({s['nodes']} nodes, {s['edges']} edges, {s['constraints']} constraints)"
        )
        for iss in analysis["issues"]:
            oid = f" ({iss['object_id']})" if iss.get("object_id") else ""
            print(f"  - [{iss['severity'].upper()}] {iss['code']}{oid}: {iss['message']}")
    if args.strict and not s["passed"]:
        sys.exit(2)


def cmd_project(args: argparse.Namespace) -> None:
    doc = load_graph(Path(args.file))
    analysis = analyze_and_project(doc)
    text = render_projection(doc, analysis, fmt=args.format, comment_style=args.comment_style)
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        _print_result({"ok": True, "output": str(out), "format": args.format} if args.json else f"Projected {args.format} to {out}", args.json)
    else:
        print(text, end="")


def cmd_render(args: argparse.Namespace) -> None:
    doc = load_graph(Path(args.file))
    analysis = analyze_and_project(doc)
    if args.format == "mermaid":
        content = render_mermaid(doc, direction=args.direction)
    else:
        script_dir = Path(__file__).resolve().parent
        if str(script_dir) not in sys.path:
            sys.path.insert(0, str(script_dir))
        from html_viewer import render_html_viewer  # type: ignore

        outline_md = render_projection(doc, analysis, fmt="outline")
        content = render_html_viewer(doc, analysis, outline_md)

    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(content, encoding="utf-8")
        _print_result({"ok": True, "output": str(out), "format": args.format} if args.json else f"Rendered {args.format} to {out}", args.json)
    else:
        print(content, end="")


def cmd_check_draft(args: argparse.Namespace) -> None:
    doc = load_graph(Path(args.file))
    analysis = analyze_and_project(doc)
    draft_path = Path(args.draft)
    if not draft_path.exists():
        raise GraphError("NOT_FOUND", f"Draft file not found: {draft_path}")
    report = check_draft_parity(doc, analysis, draft_path.read_text(encoding="utf-8"))
    if args.json:
        _print_result(report, True)
    else:
        status = "PASS" if report["passed"] else "GAPS"
        print(
            f"[{status}] Draft parity ({report['mode']} mode): "
            f"{report['covered_nodes']}/{report['projected_nodes']} nodes covered ({report['coverage_ratio']*100:.1f}%)"
        )
        if report["missing_nodes"]:
            print(f"  - Missing nodes: {', '.join(report['missing_nodes'])}")
        if report["out_of_order"]:
            print(f"  - Out-of-order nodes: {report['out_of_order']}")
        if report["unresolved_markers"]:
            print(f"  - Unresolved placeholders ({len(report['unresolved_markers'])}): {', '.join(report['unresolved_markers'][:8])}")
        if report["avoid_constraints"]:
            print("  - Remember AVOID constraints:")
            for c in report["avoid_constraints"]:
                print(f"      * {c['id']}: {c['text']}")
    if args.strict and not report["passed"]:
        sys.exit(2)


def cmd_diff(args: argparse.Namespace) -> None:
    path = Path(args.file)
    cur = load_graph(path)
    snaps = dict(list_snapshots(path))
    if not snaps:
        raise GraphError("NO_HISTORY", "No historical snapshots found yet.")
    from_rev = args.from_rev if args.from_rev is not None else max(snaps.keys())
    if from_rev not in snaps:
        raise GraphError("MISSING_SNAPSHOT", f"Snapshot for revision {from_rev} not found. Available: {sorted(snaps)}")
    old_doc = load_graph(snaps[from_rev])
    if args.to_rev is not None and args.to_rev != cur.get("revision"):
        if args.to_rev not in snaps:
            raise GraphError("MISSING_SNAPSHOT", f"Snapshot for revision {args.to_rev} not found.")
        new_doc = load_graph(snaps[args.to_rev])
    else:
        new_doc = cur
    d = diff_graphs(old_doc, new_doc)
    if args.json:
        _print_result(d, True)
        return
    print(f"Diff v{d['from_revision']} -> v{d['to_revision']}:")
    for sec in ("frames", "nodes", "edges", "constraints"):
        part = d[sec]
        if part["added"] or part["removed"] or part["modified"]:
            print(f"  {sec}: +{part['added']} -{part['removed']} ~{part['modified']}")


def cmd_undo(args: argparse.Namespace) -> None:
    path = Path(args.file)
    cur = load_graph(path)
    _check_writable(cur, args.actor)
    snaps = list_snapshots(path)
    if not snaps:
        raise GraphError("NO_HISTORY", "No snapshots available to undo.")
    steps = max(1, int(args.steps))
    if steps > len(snaps):
        raise GraphError("INVALID_STEPS", f"Cannot undo {steps} steps; only {len(snaps)} snapshot(s) exist.")
    target_rev, target_path = snaps[-steps]
    restored = load_graph(target_path)
    # Remove popped snapshots? Keep immutable history by restoring content as a new revision or exact rollback.
    # Exact rollback to target_rev and archive undone snapshots so repeated undo works cleanly.
    for _, p in snaps[-steps:]:
        p.unlink(missing_ok=True)
    atomic_write_json(path, restored)
    _print_result(
        {"ok": True, "restored_revision": target_rev, "path": str(path)}
        if args.json
        else f"Restored {path} to revision v{target_rev}",
        args.json,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="logic_graph", description="LogicGraph CLI engine")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="Initialize a new LogicGraph JSON file")
    p.add_argument("file")
    p.add_argument("--title", required=True)
    p.add_argument("--archetype", choices=ARCHETYPES, default="custom")
    p.add_argument("--mode", choices=MODES, default=None)
    p.add_argument("--audience", default="")
    p.add_argument("--goal", default="")
    p.add_argument("--language", default="zh")
    p.add_argument("--seed", action="store_true", help="Seed starter skeleton nodes for the archetype")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("show", help="Display graph summary")
    p.add_argument("file")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("edit", help="Apply atomic batch JSON operations")
    p.add_argument("file")
    p.add_argument("--ops", help="JSON array (or {\"ops\": [...]}) of operations")
    p.add_argument("--ops-file", help="Path to JSON file or '-' for stdin")
    p.add_argument("--expect-revision", type=int, default=None)
    p.add_argument("--request-id", default=None)
    p.add_argument("--summary", default=None)
    p.add_argument("--actor", choices=("agent", "user"), default="agent")
    p.set_defaults(func=cmd_edit)

    p = sub.add_parser("add-frame", help="Add a section or cluster frame")
    p.add_argument("file")
    p.add_argument("--id", default=None)
    p.add_argument("--title", required=True)
    p.add_argument("--kind", choices=FRAME_KINDS, default="section")
    p.add_argument("--parent", default=None)
    p.add_argument("--order", type=int, default=None)
    p.add_argument("--summary", default="")
    p.add_argument("--actor", choices=("agent", "user"), default="agent")
    p.set_defaults(func=cmd_add_frame)

    p = sub.add_parser("add-node", help="Add a proposition/evidence node")
    p.add_argument("file")
    p.add_argument("--id", default=None)
    p.add_argument("--caption", required=True)
    p.add_argument("--body", default="")
    p.add_argument("--kind", choices=NODE_KINDS, default="claim")
    p.add_argument("--frame", default=None)
    p.add_argument("--status", choices=NODE_STATUSES, default="draft")
    p.add_argument("--tag", action="append", default=[])
    p.add_argument("--evidence", default=None, help="Shortcut to attach an inline evidence agent_note")
    p.add_argument("--source", default=None, help="Source/citation for --evidence")
    p.add_argument("--actor", choices=("agent", "user"), default="agent")
    p.set_defaults(func=cmd_add_node)

    p = sub.add_parser("update-node", help="Update an existing node")
    p.add_argument("file")
    p.add_argument("--id", required=True)
    p.add_argument("--caption", default=None)
    p.add_argument("--body", default=None)
    p.add_argument("--kind", choices=NODE_KINDS, default=None)
    p.add_argument("--frame", default=None)
    p.add_argument("--status", choices=NODE_STATUSES, default=None)
    p.add_argument("--add-note-slot", choices=NOTE_SLOTS, default="evidence")
    p.add_argument("--add-note-text", default=None)
    p.add_argument("--add-note-source", default=None)
    p.add_argument("--author-note", default=None)
    p.add_argument("--locked", default=None)
    p.add_argument("--actor", choices=("agent", "user"), default="agent")
    p.set_defaults(func=cmd_update_node)

    p = sub.add_parser("remove-node", help="Remove a node")
    p.add_argument("file")
    p.add_argument("--id", required=True)
    p.add_argument("--no-cascade", action="store_true")
    p.add_argument("--actor", choices=("agent", "user"), default="agent")
    p.set_defaults(func=cmd_remove_node)

    p = sub.add_parser("add-edge", help="Add a typed flow or reference edge")
    p.add_argument("file")
    p.add_argument("--id", default=None)
    p.add_argument("--from", dest="src", required=True)
    p.add_argument("--to", dest="dst", required=True)
    p.add_argument("--kind", choices=EDGE_KINDS, default="infer")
    p.add_argument("--role", choices=TEXT_ROLES, default="flow")
    p.add_argument("--direction", choices=DIRECTIONS, default="forward")
    p.add_argument("--order", type=int, default=None)
    p.add_argument("--label", default="")
    p.add_argument("--actor", choices=("agent", "user"), default="agent")
    p.set_defaults(func=cmd_add_edge)

    p = sub.add_parser("remove-edge", help="Remove an edge")
    p.add_argument("file")
    p.add_argument("--id", required=True)
    p.add_argument("--actor", choices=("agent", "user"), default="agent")
    p.set_defaults(func=cmd_remove_edge)

    p = sub.add_parser("add-constraint", help="Add a user or writing constraint")
    p.add_argument("file")
    p.add_argument("--id", default=None)
    p.add_argument("--text", required=True)
    p.add_argument("--priority", choices=CONSTRAINT_PRIORITIES, default="must")
    p.add_argument("--owner", choices=("user", "agent"), default="user")
    p.add_argument("--satisfied-by", default="")
    p.add_argument("--actor", choices=("agent", "user"), default="agent")
    p.set_defaults(func=cmd_add_constraint)

    p = sub.add_parser("bind-constraint", help="Bind a constraint to node/frame IDs")
    p.add_argument("file")
    p.add_argument("--id", required=True)
    p.add_argument("--nodes", required=True, help="Comma-separated node/frame IDs")
    p.add_argument("--mode", choices=("add", "set", "remove"), default="add")
    p.add_argument("--actor", choices=("agent", "user"), default="agent")
    p.set_defaults(func=cmd_bind_constraint)

    p = sub.add_parser("set-protection", help="Lock/unlock graph, nodes, or frames (user only)")
    p.add_argument("file")
    p.add_argument("--read-only", default=None)
    p.add_argument("--lock-node", action="append", default=[])
    p.add_argument("--unlock-node", action="append", default=[])
    p.add_argument("--lock-frame", action="append", default=[])
    p.add_argument("--unlock-frame", action="append", default=[])
    p.add_argument("--actor", choices=("agent", "user"), default="user")
    p.set_defaults(func=cmd_set_protection)

    p = sub.add_parser("lint", help="Run structural, evidence, and constraint checks")
    p.add_argument("file")
    p.add_argument("--strict", action="store_true", help="Exit with code 2 if any errors exist")
    p.set_defaults(func=cmd_lint)

    p = sub.add_parser("project", help="Project graph to deterministic outline, skeleton, or prose")
    p.add_argument("file")
    p.add_argument("--format", choices=("outline", "skeleton", "prose"), default="outline")
    p.add_argument("--comment-style", choices=("md", "tex"), default="md")
    p.add_argument("--output", "-o", default=None)
    p.set_defaults(func=cmd_project)

    p = sub.add_parser("render", help="Render Mermaid diagram or offline interactive HTML viewer")
    p.add_argument("file")
    p.add_argument("--format", choices=("mermaid", "html"), default="mermaid")
    p.add_argument("--direction", choices=("TD", "LR"), default="TD")
    p.add_argument("--output", "-o", default=None)
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("check-draft", help="Verify written draft coverage and order against graph")
    p.add_argument("file")
    p.add_argument("draft")
    p.add_argument("--strict", action="store_true")
    p.set_defaults(func=cmd_check_draft)

    p = sub.add_parser("diff", help="Diff graph against an earlier snapshot revision")
    p.add_argument("file")
    p.add_argument("--from-rev", type=int, default=None)
    p.add_argument("--to-rev", type=int, default=None)
    p.set_defaults(func=cmd_diff)

    p = sub.add_parser("undo", help="Rollback graph to an earlier snapshot")
    p.add_argument("file")
    p.add_argument("--steps", type=int, default=1)
    p.add_argument("--actor", choices=("agent", "user"), default="agent")
    p.set_defaults(func=cmd_undo)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    # Allow --json to appear either before or after the subcommand
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    json_flag = False
    if "--json" in raw_argv:
        json_flag = True
        raw_argv = [a for a in raw_argv if a != "--json"]
    args = parser.parse_args(raw_argv)
    args.json = json_flag
    try:
        args.func(args)
        return 0
    except GraphError as exc:
        if args.json:
            print(
                json.dumps(
                    {"ok": False, "code": exc.code, "message": exc.message, "details": exc.details},
                    ensure_ascii=False,
                ),
                file=sys.stderr,
            )
        else:
            print(f"Error [{exc.code}]: {exc.message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
