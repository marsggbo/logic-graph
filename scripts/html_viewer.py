#!/usr/bin/env python3
"""Self-contained, offline interactive HTML/SVG viewer for LogicGraph."""

from __future__ import annotations

import html
import json
from collections import defaultdict, deque
from typing import Any


def _effective_endpoints(edge: dict[str, Any]) -> tuple[str, str]:
    if edge.get("direction") == "reverse":
        return edge["to"], edge["from"]
    return edge["from"], edge["to"]


def compute_layout(doc: dict[str, Any], analysis: dict[str, Any]) -> dict[str, Any]:
    """Compute a clean Sugiyama-style layered layout for nodes and frame bounding boxes."""
    nodes = doc.get("nodes", [])
    frames = doc.get("frames", [])
    edges = doc.get("edges", [])

    node_ids = [n["id"] for n in nodes]
    node_map = {n["id"]: n for n in nodes}
    frame_map = {f["id"]: f for f in frames}

    # Build projected order index for deterministic vertical/horizontal ordering
    proj_index: dict[str, int] = {}
    idx_counter = 0
    for page in analysis.get("pages", []):
        for piece in page.get("pieces", []):
            if piece["node_id"] not in proj_index:
                proj_index[piece["node_id"]] = idx_counter
                idx_counter += 1
    for n in nodes:
        if n["id"] not in proj_index:
            proj_index[n["id"]] = idx_counter
            idx_counter += 1

    # Compute DAG layer rank on flow edges between nodes
    adj: dict[str, list[str]] = defaultdict(list)
    indeg: dict[str, int] = {nid: 0 for nid in node_ids}
    ref_targets: dict[str, list[str]] = defaultdict(list)

    for e in edges:
        src, dst = _effective_endpoints(e)
        if src not in node_map or dst not in node_map:
            continue
        if e.get("text_role") == "reference":
            ref_targets[src].append(dst)
        elif e.get("direction") != "both":
            adj[src].append(dst)
            indeg[dst] += 1

    flow_nodes = {nid for nid in node_ids if indeg[nid] > 0 or adj[nid]}
    rank: dict[str, int] = {}
    q = deque(sorted([nid for nid in node_ids if indeg[nid] == 0 and nid in flow_nodes], key=lambda x: proj_index[x]))
    for nid in q:
        rank[nid] = 0
    visited_in = dict(indeg)
    while q:
        u = q.popleft()
        for v in adj[u]:
            rank[v] = max(rank.get(v, 0), rank[u] + 1)
            visited_in[v] -= 1
            if visited_in[v] == 0:
                q.append(v)

    # Nodes in cycles or without flow edges
    max_flow_rank = max(rank.values(), default=0)
    for nid in sorted(node_ids, key=lambda x: proj_index[x]):
        if nid not in rank:
            if nid in ref_targets:
                # Place reference-only evidence node on the same layer as its primary target
                t_ranks = [rank[t] for t in ref_targets[nid] if t in rank]
                rank[nid] = min(t_ranks) if t_ranks else max_flow_rank
            else:
                rank[nid] = max_flow_rank + 1 if flow_nodes else 0

    # Group by layer; keep flow nodes on left columns, reference-only nodes to the right
    by_layer: dict[int, list[str]] = defaultdict(list)
    for nid in node_ids:
        by_layer[rank[nid]].append(nid)

    node_w, node_h = 232, 86
    x_gap, y_gap = 64, 58
    margin_x, margin_y = 70, 70

    # Order within each layer: flow nodes first (by projected order), ref-only nodes on right
    max_cols = 1
    for layer_ids in by_layer.values():
        layer_ids.sort(key=lambda nid: (0 if nid in flow_nodes else 1, proj_index[nid]))
        max_cols = max(max_cols, len(layer_ids))

    total_content_w = max_cols * node_w + max(0, max_cols - 1) * x_gap
    positions: dict[str, dict[str, float]] = {}

    for r in sorted(by_layer.keys()):
        layer_ids = by_layer[r]
        row_w = len(layer_ids) * node_w + max(0, len(layer_ids) - 1) * x_gap
        start_x = margin_x + (total_content_w - row_w) / 2.0
        y = margin_y + r * (node_h + y_gap)
        for col, nid in enumerate(layer_ids):
            x = start_x + col * (node_w + x_gap)
            positions[nid] = {"x": round(x, 1), "y": round(y, 1), "w": node_w, "h": node_h}

    # Compute frame bounding boxes enclosing their descendant nodes
    def frame_descendants(fid: str) -> list[str]:
        desc_frames = {fid}
        changed = True
        while changed:
            changed = False
            for f in frames:
                if f.get("parent") in desc_frames and f["id"] not in desc_frames:
                    desc_frames.add(f["id"])
                    changed = True
        return [n["id"] for n in nodes if n.get("frame") in desc_frames and n["id"] in positions]

    def frame_depth(fid: str) -> int:
        d = 0
        cur = frame_map.get(fid, {}).get("parent")
        seen = {fid}
        while cur and cur in frame_map and cur not in seen:
            seen.add(cur)
            d += 1
            cur = frame_map[cur].get("parent")
        return d

    frame_boxes: list[dict[str, Any]] = []
    for f in sorted(frames, key=lambda x: (frame_depth(x["id"]), int(x.get("order", 0)), x["id"])):
        fid = f["id"]
        members = frame_descendants(fid)
        if not members:
            continue
        depth = frame_depth(fid)
        pad = 24 - min(depth * 6, 12)
        min_x = min(positions[m]["x"] for m in members) - pad
        min_y = min(positions[m]["y"] for m in members) - (pad + 18)
        max_x = max(positions[m]["x"] + positions[m]["w"] for m in members) + pad
        max_y = max(positions[m]["y"] + positions[m]["h"] for m in members) + pad
        frame_boxes.append(
            {
                "id": fid,
                "title": f.get("title", fid),
                "kind": f.get("kind", "section"),
                "depth": depth,
                "x": round(min_x, 1),
                "y": round(min_y, 1),
                "w": round(max_x - min_x, 1),
                "h": round(max_y - min_y, 1),
            }
        )

    canvas_w = max(920, int(margin_x * 2 + total_content_w + 80))
    num_layers = (max(by_layer.keys(), default=0) + 1) if by_layer else 1
    canvas_h = max(620, int(margin_y * 2 + num_layers * (node_h + y_gap) + 60))

    return {
        "canvas": {"w": canvas_w, "h": canvas_h},
        "positions": positions,
        "frames": frame_boxes,
    }


def _is_zh_doc(doc: dict[str, Any]) -> bool:
    lang = str(doc.get("metadata", {}).get("language", "")).strip().lower()
    if lang.startswith("zh"):
        return True
    if lang.startswith("en"):
        return False
    sample = str(doc.get("title", "")) + " " + " ".join(str(n.get("caption", "")) for n in doc.get("nodes", [])[:5])
    return any("\u3000" <= ch <= "\u9fff" or "\uf900" <= ch <= "\ufaff" for ch in sample)


def render_html_viewer(doc: dict[str, Any], analysis: dict[str, Any], outline_md: str) -> str:
    layout = compute_layout(doc, analysis)
    is_zh = _is_zh_doc(doc)
    payload = {
        "doc": doc,
        "analysis": analysis,
        "layout": layout,
        "outline_md": outline_md,
        "is_zh": is_zh,
    }
    payload_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    page_title = html.escape(doc.get("title") or ("逻辑图视图" if is_zh else "LogicGraph Viewer"))
    html_lang = "zh-CN" if is_zh else "en"

    ui = (
        {
            "search": "搜索节点 ID / 标题 / 内容...",
            "all": "全部",
            "verified": "已验证",
            "needs_evidence": "缺证据",
            "weak_logic": "逻辑薄弱",
            "draft": "草稿",
            "todo": "待补",
            "fit": "自适应",
            "flow": "━━ 主线叙事",
            "ref": "╌╌▶ 证据挂载",
            "tab_inspector": "节点详情",
            "tab_lint": "逻辑体检",
            "tab_constraints": "约束追踪",
            "tab_outline": "大纲预览",
        }
        if is_zh
        else {
            "search": "Search id / caption / body...",
            "all": "All",
            "verified": "Verified",
            "needs_evidence": "Needs Evidence",
            "weak_logic": "Weak Logic",
            "draft": "Draft",
            "todo": "Todo",
            "fit": "Fit",
            "flow": "━━ flow",
            "ref": "╌╌▶ reference (evidence)",
            "tab_inspector": "Inspector",
            "tab_lint": "Lint",
            "tab_constraints": "Constraints",
            "tab_outline": "Outline",
        }
    )

    return f"""<!DOCTYPE html>
<html lang="{html_lang}">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{page_title} — LogicGraph</title>
<style>
  :root {{
    --bg: #f8fafc;
    --panel: #ffffff;
    --border: #e2e8f0;
    --text: #0f172a;
    --muted: #64748b;
    --accent: #2563eb;
    --verified-bg: #ecfdf5; --verified-bd: #10b981;
    --needs-bg: #fffbeb; --needs-bd: #f59e0b;
    --weak-bg: #fef2f2; --weak-bd: #ef4444;
    --draft-bg: #eff6ff; --draft-bd: #3b82f6;
    --todo-bg: #f5f3ff; --todo-bd: #8b5cf6;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Noto Sans SC", sans-serif;
    background: var(--bg); color: var(--text); height: 100vh; display: flex; flex-direction: column; overflow: hidden;
  }}
  header {{
    display: flex; align-items: center; gap: 12px; padding: 10px 16px;
    background: var(--panel); border-bottom: 1px solid var(--border); flex-wrap: wrap; z-index: 10;
  }}
  .brand {{ font-weight: 700; font-size: 15px; letter-spacing: -0.01em; display: flex; align-items: center; gap: 8px; }}
  .pill {{
    font-size: 11px; padding: 2px 8px; border-radius: 999px; border: 1px solid var(--border);
    background: #f1f5f9; color: #334155; font-weight: 600;
  }}
  .pill.pass {{ background: #dcfce7; border-color: #86efac; color: #166534; }}
  .pill.fail {{ background: #fee2e2; border-color: #fca5a5; color: #991b1b; }}
  .controls {{ margin-left: auto; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  input[type="search"] {{
    padding: 5px 10px; border: 1px solid var(--border); border-radius: 6px; font-size: 12px; width: 190px;
  }}
  button {{
    padding: 5px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--panel);
    color: var(--text); font-size: 12px; cursor: pointer; font-weight: 500;
  }}
  button:hover {{ background: #f1f5f9; }}
  button.active {{ background: var(--accent); color: #fff; border-color: var(--accent); }}
  main {{ display: flex; flex: 1; min-height: 0; }}
  #canvas-wrap {{ flex: 1; position: relative; overflow: hidden; background: radial-gradient(#cbd5e1 1px, transparent 1px); background-size: 20px 20px; cursor: grab; }}
  #canvas-wrap:active {{ cursor: grabbing; }}
  svg {{ width: 100%; height: 100%; display: block; }}
  .legend {{
    position: absolute; bottom: 12px; left: 12px; background: rgba(255,255,255,0.94);
    border: 1px solid var(--border); border-radius: 8px; padding: 8px 12px; font-size: 11px;
    display: flex; gap: 12px; align-items: center; box-shadow: 0 2px 8px rgba(15,23,42,0.06);
  }}
  .legend span {{ display: inline-flex; align-items: center; gap: 5px; color: var(--muted); }}
  .dot {{ width: 9px; height: 9px; border-radius: 50%; display: inline-block; }}
  aside {{
    width: 380px; max-width: 44vw; background: var(--panel); border-left: 1px solid var(--border);
    display: flex; flex-direction: column; min-height: 0;
  }}
  .tabs {{ display: flex; border-bottom: 1px solid var(--border); }}
  .tab {{
    flex: 1; text-align: center; padding: 9px 6px; font-size: 12px; font-weight: 600;
    color: var(--muted); cursor: pointer; border-bottom: 2px solid transparent;
  }}
  .tab.active {{ color: var(--accent); border-bottom-color: var(--accent); background: #f8fafc; }}
  #side-body {{ flex: 1; overflow-y: auto; padding: 14px; font-size: 13px; line-height: 1.5; }}
  .card {{
    border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; margin-bottom: 10px; background: #fff;
  }}
  .card.author {{ background: #fffbeb; border-color: #fcd34d; }}
  .card.err {{ background: #fef2f2; border-color: #fca5a5; cursor: pointer; }}
  .card.warn {{ background: #fffbeb; border-color: #fcd34d; cursor: pointer; }}
  .card.info {{ background: #eff6ff; border-color: #bfdbfe; cursor: pointer; }}
  .label {{ font-size: 11px; font-weight: 700; text-transform: uppercase; color: var(--muted); letter-spacing: 0.04em; margin-bottom: 4px; }}
  .node-link {{
    display: inline-block; padding: 2px 7px; margin: 2px 4px 2px 0; border-radius: 5px;
    background: #eff6ff; color: #1d4ed8; font-size: 12px; cursor: pointer; text-decoration: none; font-family: monospace;
  }}
  .node-link:hover {{ background: #dbeafe; }}
  pre.outline {{
    white-space: pre-wrap; font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 11.5px; background: #f8fafc; padding: 10px; border-radius: 8px; border: 1px solid var(--border);
  }}
  .node-group {{ cursor: pointer; }}
  .node-group.dim {{ opacity: 0.22; }}
  .node-group.selected rect.node-box {{ stroke: #1d4ed8 !important; stroke-width: 3px !important; filter: drop-shadow(0 4px 10px rgba(37,99,235,0.22)); }}
  .edge-label {{ font-size: 10px; fill: #475569; font-weight: 600; paint-order: stroke; stroke: #f8fafc; stroke-width: 4px; stroke-linejoin: round; }}
</style>
</head>
<body>
<header>
  <div class="brand">
    <span id="hdr-title"></span>
    <span id="hdr-meta" class="pill"></span>
    <span id="hdr-score" class="pill"></span>
  </div>
  <div class="controls">
    <input type="search" id="search" placeholder="{ui['search']}" />
    <button data-filter="all" class="active">{ui['all']}</button>
    <button data-filter="verified">{ui['verified']}</button>
    <button data-filter="needs_evidence">{ui['needs_evidence']}</button>
    <button data-filter="weak_logic">{ui['weak_logic']}</button>
    <button data-filter="draft">{ui['draft']}</button>
    <button id="btn-fit">{ui['fit']}</button>
  </div>
</header>
<main>
  <div id="canvas-wrap">
    <svg id="svg">
      <defs>
        <marker id="arrow-flow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M 0 1.5 L 10 5 L 0 8.5 z" fill="#475569" />
        </marker>
        <marker id="arrow-ref" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M 0 1.5 L 10 5 L 0 8.5 z" fill="#0d9488" />
        </marker>
      </defs>
      <g id="viewport"></g>
    </svg>
    <div class="legend">
      <span><i class="dot" style="background:#10b981"></i>{ui['verified']}</span>
      <span><i class="dot" style="background:#f59e0b"></i>{ui['needs_evidence']}</span>
      <span><i class="dot" style="background:#ef4444"></i>{ui['weak_logic']}</span>
      <span><i class="dot" style="background:#3b82f6"></i>{ui['draft']}</span>
      <span><i class="dot" style="background:#8b5cf6"></i>{ui['todo']}</span>
      <span>{ui['flow']}</span>
      <span style="color:#0d9488">{ui['ref']}</span>
    </div>
  </div>
  <aside>
    <div class="tabs">
      <div class="tab active" data-tab="inspector">{ui['tab_inspector']}</div>
      <div class="tab" data-tab="lint">{ui['tab_lint']} (<span id="lint-cnt">0</span>)</div>
      <div class="tab" data-tab="constraints">{ui['tab_constraints']} (<span id="con-cnt">0</span>)</div>
      <div class="tab" data-tab="outline">{ui['tab_outline']}</div>
    </div>
    <div id="side-body"></div>
  </aside>
</main>
<script>
const DATA = {payload_json};
const doc = DATA.doc;
const analysis = DATA.analysis;
const layout = DATA.layout;
const ZH = !!DATA.is_zh;
const nodesById = Object.fromEntries((doc.nodes || []).map(n => [n.id, n]));
const framesById = Object.fromEntries((doc.frames || []).map(f => [f.id, f]));

const KIND_LBL = ZH ? {{
  claim: '核心论点', evidence: '证据', context: '背景', problem: '核心问题',
  solution: '设计方案', counter: '反例/风险', question: '关键疑问',
  action: '行动项', metric: '量化指标', conclusion: '结论'
}} : {{}};
const STATUS_LBL = ZH ? {{
  verified: '已验证', needs_evidence: '缺证据', weak_logic: '逻辑薄弱', draft: '草稿', todo: '待补'
}} : {{}};
const EDGE_LBL = ZH ? {{
  support: '支撑', oppose: '反驳', infer: '推导', qualify: '限定',
  define: '定义', sequence: '顺承', associate: '关联'
}} : {{}};
const ROLE_LBL = ZH ? {{ flow: '主线', reference: '证据挂载' }} : {{}};
const SLOT_LBL = ZH ? {{ evidence: '证据', critique: '审稿意见', source: '来源', todo: '待办' }} : {{}};
const PRIO_LBL = ZH ? {{ must: '必须', should: '建议', avoid: '避免' }} : {{}};
const kLbl = k => KIND_LBL[k] || String(k || '').toUpperCase();
const sLbl = s => STATUS_LBL[s] || String(s || '');
const eLbl = k => EDGE_LBL[k] || String(k || 'infer');
const rLbl = r => ROLE_LBL[r] || String(r || 'flow');
const slotLbl = s => SLOT_LBL[s] || String(s || '');
const pLbl = p => PRIO_LBL[p] || String(p || '').toUpperCase();

const STATUS_STYLE = {{
  verified: {{ fill: '#ecfdf5', stroke: '#10b981', badge: '#059669' }},
  needs_evidence: {{ fill: '#fffbeb', stroke: '#f59e0b', badge: '#d97706' }},
  weak_logic: {{ fill: '#fef2f2', stroke: '#ef4444', badge: '#dc2626' }},
  draft: {{ fill: '#eff6ff', stroke: '#3b82f6', badge: '#2563eb' }},
  todo: {{ fill: '#f5f3ff', stroke: '#8b5cf6', badge: '#7c3aed' }},
}};

let selectedId = (doc.nodes && doc.nodes[0]) ? doc.nodes[0].id : null;
let activeTab = 'inspector';
let activeFilter = 'all';
let searchTerm = '';

// Pan/zoom state
let tx = 0, ty = 0, scale = 1;
const svg = document.getElementById('svg');
const viewport = document.getElementById('viewport');
const wrap = document.getElementById('canvas-wrap');

function esc(s) {{
  return String(s ?? '').replace(/[&<>"']/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c]));
}}

function applyTransform() {{
  viewport.setAttribute('transform', `translate(${{tx}},${{ty}}) scale(${{scale}})`);
}}

function fitView() {{
  const rect = wrap.getBoundingClientRect();
  const cw = layout.canvas.w, ch = layout.canvas.h;
  scale = Math.min(1.15, Math.max(0.35, Math.min((rect.width - 40) / cw, (rect.height - 60) / ch)));
  tx = (rect.width - cw * scale) / 2;
  ty = (rect.height - ch * scale) / 2;
  applyTransform();
}}

function focusNode(id) {{
  selectedId = id;
  activeTab = 'inspector';
  updateTabs();
  renderSide();
  highlightSelection();
  const pos = layout.positions[id];
  if (pos) {{
    const rect = wrap.getBoundingClientRect();
    tx = rect.width / 2 - (pos.x + pos.w / 2) * scale;
    ty = rect.height / 2 - (pos.y + pos.h / 2) * scale;
    applyTransform();
  }}
}}

function renderGraph() {{
  viewport.innerHTML = '';
  const ns = 'http://www.w3.org/2000/svg';
  const el = (tag, attrs = {{}}, parent = viewport) => {{
    const node = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    parent.appendChild(node);
    return node;
  }};

  // 1. Frames
  for (const fb of layout.frames) {{
    const g = el('g', {{ class: 'frame-group' }});
    el('rect', {{
      x: fb.x, y: fb.y, width: fb.w, height: fb.h, rx: 12,
      fill: fb.kind === 'cluster' ? 'rgba(241,245,249,0.55)' : 'rgba(255,255,255,0.65)',
      stroke: fb.kind === 'cluster' ? '#94a3b8' : '#cbd5e1',
      'stroke-width': fb.kind === 'cluster' ? 1.5 : 1.5,
      'stroke-dasharray': fb.kind === 'cluster' ? '4 3' : '7 4',
    }}, g);
    const t = el('text', {{ x: fb.x + 12, y: fb.y + 18, fill: '#475569', 'font-size': 12, 'font-weight': 700 }}, g);
    t.textContent = (fb.kind === 'cluster' ? '◎ ' : '□ ') + fb.title;
  }}

  // 2. Edges
  for (const e of (doc.edges || [])) {{
    const srcId = e.direction === 'reverse' ? e.to : e.from;
    const dstId = e.direction === 'reverse' ? e.from : e.to;
    const a = layout.positions[srcId], b = layout.positions[dstId];
    if (!a || !b) continue;
    const isRef = e.text_role === 'reference';
    let x1, y1, x2, y2, cx1, cy1, cx2, cy2;
    if (isRef && Math.abs(a.y - b.y) < 30) {{
      // Sideways curve for same-layer reference evidence
      const leftToRight = a.x < b.x;
      x1 = leftToRight ? a.x + a.w : a.x;
      y1 = a.y + a.h / 2;
      x2 = leftToRight ? b.x : b.x + b.w;
      y2 = b.y + b.h / 2;
      const dx = Math.max(40, Math.abs(x2 - x1) * 0.45);
      cx1 = leftToRight ? x1 + dx : x1 - dx; cy1 = y1;
      cx2 = leftToRight ? x2 - dx : x2 + dx; cy2 = y2;
    }} else {{
      const down = a.y <= b.y;
      x1 = a.x + a.w / 2; y1 = down ? a.y + a.h : a.y;
      x2 = b.x + b.w / 2; y2 = down ? b.y : b.y + b.h;
      const dy = Math.max(36, Math.abs(y2 - y1) * 0.48);
      cx1 = x1; cy1 = down ? y1 + dy : y1 - dy;
      cx2 = x2; cy2 = down ? y2 - dy : y2 + dy;
    }}
    const pathAttrs = {{
      d: `M ${{x1}} ${{y1}} C ${{cx1}} ${{cy1}}, ${{cx2}} ${{cy2}}, ${{x2}} ${{y2}}`,
      fill: 'none',
      stroke: isRef ? '#0d9488' : '#64748b',
      'stroke-width': isRef ? 1.8 : 2,
      'marker-end': isRef ? 'url(#arrow-ref)' : 'url(#arrow-flow)',
    }};
    if (isRef) pathAttrs['stroke-dasharray'] = '5 4';
    if (e.direction === 'both') pathAttrs['marker-start'] = pathAttrs['marker-end'];
    el('path', pathAttrs);

    const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
    const lblParts = [];
    if (e.order) lblParts.push('#' + e.order);
    lblParts.push(eLbl(e.kind || 'infer'));
    if (e.label) lblParts.push(e.label);
    const t = el('text', {{ x: mx, y: my - 4, 'text-anchor': 'middle', class: 'edge-label' }});
    t.textContent = lblParts.join(' · ').slice(0, 28);
  }}

  // 3. Nodes
  for (const n of (doc.nodes || [])) {{
    const pos = layout.positions[n.id];
    if (!pos) continue;
    const st = STATUS_STYLE[n.status] || STATUS_STYLE.draft;
    const g = el('g', {{ class: 'node-group', 'data-id': n.id }});
    el('rect', {{
      class: 'node-box', x: pos.x, y: pos.y, width: pos.w, height: pos.h, rx: 10,
      fill: st.fill, stroke: st.stroke, 'stroke-width': n.locked ? 2.8 : 1.6,
    }}, g);
    // Header pill: kind + id
    const meta = el('text', {{ x: pos.x + 10, y: pos.y + 18, fill: st.badge, 'font-size': 10.5, 'font-weight': 700 }}, g);
    meta.textContent = `${{kLbl(n.kind)}} · ${{n.id}}${{n.locked ? ' 🔒' : ''}}`;

    // Caption (2-line wrap via foreignObject)
    const fo = el('foreignObject', {{ x: pos.x + 10, y: pos.y + 24, width: pos.w - 20, height: pos.h - 30 }}, g);
    fo.innerHTML = `<div xmlns="http://www.w3.org/1999/xhtml" style="font-size:12px;font-weight:600;color:#0f172a;line-height:1.3;overflow:hidden;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;">${{esc(n.caption || n.body || n.id)}}</div>`;

    g.addEventListener('click', (ev) => {{
      ev.stopPropagation();
      selectedId = n.id;
      activeTab = 'inspector';
      updateTabs();
      highlightSelection();
      renderSide();
    }});
  }}
  highlightSelection();
}}

function highlightSelection() {{
  const term = searchTerm.trim().toLowerCase();
  for (const g of viewport.querySelectorAll('.node-group')) {{
    const id = g.getAttribute('data-id');
    const n = nodesById[id];
    const matchFilter = activeFilter === 'all' || n.status === activeFilter;
    const matchSearch = !term || `${{n.id}} ${{n.caption}} ${{n.body}} ${{(n.tags||[]).join(' ')}}`.toLowerCase().includes(term);
    g.classList.toggle('dim', !(matchFilter && matchSearch));
    g.classList.toggle('selected', id === selectedId);
  }}
}}

function renderSide() {{
  const box = document.getElementById('side-body');
  if (activeTab === 'inspector') {{
    const n = nodesById[selectedId];
    if (!n) {{
      box.innerHTML = `<div style="color:#64748b">${{ZH ? '点击左侧任意节点查看详细论证、证据与关联边。' : 'Click any node in the graph to inspect details, evidence, and relations.'}}</div>`;
      return;
    }}
    const incoming = (doc.edges || []).filter(e => (e.direction === 'reverse' ? e.from : e.to) === n.id);
    const outgoing = (doc.edges || []).filter(e => (e.direction === 'reverse' ? e.to : e.from) === n.id);
    const boundConstraints = (doc.constraints || []).filter(c => (c.satisfied_by || []).includes(n.id));
    let htmlStr = `
      <div class="card">
        <div class="label">${{esc(kLbl(n.kind))}} · ${{esc(n.id)}} · ${{esc(sLbl(n.status))}}${{n.locked ? (ZH ? ' · 🔒 已锁定' : ' · 🔒 LOCKED') : ''}}</div>
        <div style="font-size:15px;font-weight:700;margin-bottom:6px">${{esc(n.caption)}}</div>
        <div style="white-space:pre-wrap;color:#334155">${{esc(n.body || (ZH ? '（暂无详细说明）' : '(no body text)'))}}</div>
        ${{n.frame ? `<div style="margin-top:8px;font-size:11.5px;color:#64748b">${{ZH ? '所属章节' : 'Frame'}}: <code>${{esc(n.frame)}}</code>（${{esc(framesById[n.frame]?.title || '')}}）</div>` : ''}}
      </div>`;
    if (n.author_note) {{
      htmlStr += `<div class="card author"><div class="label">${{ZH ? '🔒 作者批注（只读保护）' : '🔒 Author Note (Protected)'}}</div><div>${{esc(n.author_note)}}</div></div>`;
    }}
    if (n.agent_notes && n.agent_notes.length) {{
      htmlStr += `<div class="card"><div class="label">${{ZH ? '证据与审稿笔记' : 'Agent Notes'}} (${{n.agent_notes.length}})</div>` +
        n.agent_notes.map(nt => `<div style="margin-bottom:6px"><b>[${{esc(slotLbl(nt.slot))}}]</b> ${{esc(nt.text)}}${{nt.source ? ` <span style="color:#64748b">（${{esc(nt.source)}}）</span>` : ''}}</div>`).join('') + `</div>`;
    }}
    if (incoming.length || outgoing.length) {{
      htmlStr += `<div class="card"><div class="label">${{ZH ? '逻辑关联边' : 'Relations'}}</div>`;
      if (incoming.length) {{
        htmlStr += `<div style="margin-bottom:6px"><b>${{ZH ? '上游来源（入边）：' : 'Incoming:'}}</b><br/>` + incoming.map(e => {{
          const s = e.direction === 'reverse' ? e.to : e.from;
          const cap = nodesById[s]?.caption ? ` · ${{nodesById[s].caption.slice(0, 14)}}` : '';
          return `<a class="node-link" onclick="focusNode('${{esc(s)}}')">← ${{esc(s)}}${{esc(cap)}}（${{esc(eLbl(e.kind))}}/${{esc(rLbl(e.text_role))}}）</a>`;
        }}).join('') + `</div>`;
      }}
      if (outgoing.length) {{
        htmlStr += `<div><b>${{ZH ? '下游去向（出边）：' : 'Outgoing:'}}</b><br/>` + outgoing.map(e => {{
          const d = e.direction === 'reverse' ? e.from : e.to;
          const cap = nodesById[d]?.caption ? ` · ${{nodesById[d].caption.slice(0, 14)}}` : '';
          return `<a class="node-link" onclick="focusNode('${{esc(d)}}')">→ ${{esc(d)}}${{esc(cap)}}（${{esc(eLbl(e.kind))}}/${{esc(rLbl(e.text_role))}}${{e.order ? ' #' + e.order : ''}}）</a>`;
        }}).join('') + `</div>`;
      }}
      htmlStr += `</div>`;
    }}
    if (boundConstraints.length) {{
      htmlStr += `<div class="card"><div class="label">${{ZH ? '承接的约束条件' : 'Satisfies Constraints'}}</div>` +
        boundConstraints.map(c => `<div><b>[${{esc(pLbl(c.priority))}}]</b> ${{esc(c.text)}}</div>`).join('') + `</div>`;
    }}
    box.innerHTML = htmlStr;
  }} else if (activeTab === 'lint') {{
    const issues = analysis.issues || [];
    if (!issues.length) {{
      box.innerHTML = `<div class="card" style="background:#ecfdf5;border-color:#86efac"><b>${{ZH ? '逻辑体检全部通过！' : 'All checks passed!'}}</b> ${{ZH ? '未发现环路、断层、无证据论断或未覆盖约束。' : 'No structural or evidence issues detected.'}}</div>`;
      return;
    }}
    box.innerHTML = issues.map(iss => {{
      const cls = iss.severity === 'error' ? 'err' : (iss.severity === 'warning' ? 'warn' : 'info');
      const click = iss.object_id && nodesById[iss.object_id] ? `onclick="focusNode('${{esc(iss.object_id)}}')"` : '';
      return `<div class="card ${{cls}}" ${{click}}>
        <div class="label">${{esc(iss.severity)}} · ${{esc(iss.code)}}${{iss.object_id ? ' · ' + esc(iss.object_id) : ''}}</div>
        <div>${{esc(iss.message)}}</div>
      </div>`;
    }}).join('');
  }} else if (activeTab === 'constraints') {{
    const cons = doc.constraints || [];
    if (!cons.length) {{
      box.innerHTML = `<div style="color:#64748b">${{ZH ? '暂无约束记录。' : 'No constraints recorded yet.'}}</div>`;
      return;
    }}
    box.innerHTML = cons.map(c => {{
      const links = (c.satisfied_by || []).map(id => `<a class="node-link" onclick="focusNode('${{esc(id)}}')">${{esc(id)}}${{nodesById[id]?.caption ? ' · ' + esc(nodesById[id].caption.slice(0, 12)) : ''}}</a>`).join('') || `<span style="color:#dc2626;font-weight:600">${{ZH ? '未绑定' : 'UNBOUND'}}</span>`;
      return `<div class="card">
        <div class="label">${{esc(pLbl(c.priority))}} · ${{esc(c.id)}}${{c.locked ? ' 🔒' : ''}}</div>
        <div style="margin-bottom:6px">${{esc(c.text)}}</div>
        <div style="font-size:12px">${{ZH ? '承接节点：' : 'Bound: '}}${{links}}</div>
      </div>`;
    }}).join('');
  }} else {{
    box.innerHTML = `<pre class="outline">${{esc(DATA.outline_md)}}</pre>`;
  }}
}}

function updateTabs() {{
  document.querySelectorAll('.tab').forEach(t => t.classList.toggle('active', t.dataset.tab === activeTab));
}}

// Header initialization
document.getElementById('hdr-title').textContent = doc.title || 'LogicGraph';
document.getElementById('hdr-meta').textContent = `${{doc.archetype}} · ${{doc.mode}} · v${{doc.revision}}`;
const s = analysis.summary;
const scoreEl = document.getElementById('hdr-score');
scoreEl.textContent = ZH ? `就绪度 ${{s.readiness_score}}/100（${{s.errors}}错 / ${{s.warnings}}警）` : `Readiness ${{s.readiness_score}}/100 (${{s.errors}}E / ${{s.warnings}}W)`;
scoreEl.classList.add(s.passed ? 'pass' : 'fail');
document.getElementById('lint-cnt').textContent = (analysis.issues || []).length;
document.getElementById('con-cnt').textContent = (doc.constraints || []).length;

// Events
document.querySelectorAll('.tab').forEach(t => t.addEventListener('click', () => {{
  activeTab = t.dataset.tab; updateTabs(); renderSide();
}}));
document.querySelectorAll('[data-filter]').forEach(btn => btn.addEventListener('click', () => {{
  activeFilter = btn.dataset.filter;
  document.querySelectorAll('[data-filter]').forEach(b => b.classList.toggle('active', b === btn));
  highlightSelection();
}}));
document.getElementById('search').addEventListener('input', (e) => {{ searchTerm = e.target.value; highlightSelection(); }});
document.getElementById('btn-fit').addEventListener('click', fitView);

let dragging = false, sx = 0, sy = 0;
wrap.addEventListener('mousedown', e => {{ dragging = true; sx = e.clientX - tx; sy = e.clientY - ty; }});
window.addEventListener('mousemove', e => {{ if (!dragging) return; tx = e.clientX - sx; ty = e.clientY - sy; applyTransform(); }});
window.addEventListener('mouseup', () => {{ dragging = false; }});
wrap.addEventListener('wheel', e => {{
  e.preventDefault();
  const factor = e.deltaY < 0 ? 1.1 : 0.9;
  const rect = wrap.getBoundingClientRect();
  const mx = e.clientX - rect.left, my = e.clientY - rect.top;
  const nextScale = Math.min(2.5, Math.max(0.25, scale * factor));
  tx = mx - (mx - tx) * (nextScale / scale);
  ty = my - (my - ty) * (nextScale / scale);
  scale = nextScale;
  applyTransform();
}}, {{ passive: false }});

renderGraph();
fitView();
renderSide();
window.addEventListener('resize', fitView);
</script>
</body>
</html>
"""
