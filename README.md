# LogicGraph

**LogicGraph** is a cross-agent Skill and zero-dependency Python CLI for structuring, linting, visualizing, and globally optimizing the logical architecture of any document **before** drafting prose.

Inspired by [Papergraph](https://github.com/wangyuer1-lang/papergraph)'s typed proposition graph, orthogonal `flow` vs. `reference` edge model, hierarchical DFS+Kahn manuscript projection, and author-protected co-editing protocol — redesigned as a lightweight, cross-platform CLI + Agent Skill spanning **academic papers**, **technical RFCs**, **daily/weekly/quarterly reports**, and **articles/essays**.

## Key Features

- **Orthogonal `flow` vs. `reference` Edges**: Separate linear reading order (`flow`, with explicit branch `order`) from supporting evidence/data/citations (`reference`).
- **Deterministic Hierarchical Projection**: Port of Papergraph's LCA + DFS-priority + Kahn topological sort to project DAGs into coherent `outline`, `skeleton` (with `md` / `tex` anchors), or `prose` formats.
- **Pre-Writing Logic Linter (`lint`)**: Catches cycles, bidirectional flow/reference ambiguity, orphan nodes, disconnected starts, unordered parallel branches (ignoring harmless transitive shortcuts), unsupported claims, dangling evidence, unaddressed counterarguments, and uncovered user `constraints`.
- **User Constraints as First-Class Citizens**: Record user requirements (`must` / `should` / `avoid`), bind them to graph nodes, and optimize the entire graph globally on every feedback round.
- **Human-Agent Safety**: Enforces graph-level `read_only`, item-level `locked`, protected `author_note` vs. `agent_notes`, optimistic revision checking (`--expect-revision`), idempotent `request_id`, automatic revision snapshots, `diff`, and `undo`.
- **Dual Visualization**: Instant inline **Mermaid** diagrams + 100% offline, zero-CDN **interactive HTML/SVG viewer** (pan/zoom, search, status filters, inspector, lint drawer, constraints tracker, outline preview).
- **Post-Draft Parity Check (`check-draft`)**: Mechanically verifies that written Markdown or LaTeX drafts cover every projected node in order with no leftover evidence placeholders.

## Quickstart

```bash
# 1. Initialize a paper or report graph
python3 scripts/logic_graph.py init demo.logicgraph.json \
  --title "Q4 Inference Optimization Summary" \
  --archetype report --mode light --seed

# 2. Run logic lint
python3 scripts/logic_graph.py lint demo.logicgraph.json

# 3. Project structured outline or drafting skeleton
python3 scripts/logic_graph.py project demo.logicgraph.json --format outline
python3 scripts/logic_graph.py project demo.logicgraph.json --format skeleton

# 4. Render Mermaid diagram or offline interactive HTML viewer
python3 scripts/logic_graph.py render demo.logicgraph.json --format mermaid
python3 scripts/logic_graph.py render demo.logicgraph.json --format html -o demo.logicgraph.html

# 5. Inspect history diff or rollback
python3 scripts/logic_graph.py diff demo.logicgraph.json
python3 scripts/logic_graph.py undo demo.logicgraph.json
```

## Repository Structure

```text
logic-graph/
├── SKILL.md                          # Cross-agent Skill definition & 5-step workflow
├── scripts/
│   ├── logic_graph.py                # Zero-dependency Python 3 CLI engine
│   └── html_viewer.py                # Self-contained offline HTML/SVG viewer
├── references/
│   ├── schema.md                     # JSON schema, atomic ops & lint rule catalog
│   └── archetypes/                   # paper, rfc, report, article playbooks
└── tests/
    └── test_logic_graph.py           # End-to-end automated test suite
```

## Running Tests

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
```
