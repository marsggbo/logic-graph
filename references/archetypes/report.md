# Archetype: `report` (Daily / Weekly / Quarterly Work Report)

**Recommended Mode**:
- **Daily / quick weekly report**: `light` mode (fast 3–8 node graph; optionally keep lightweight JSON or quick Mermaid confirmation before drafting).
- **Quarterly / executive / project milestone review**: `full` mode (persist `.logicgraph.json` + strict evidence linking).

## Core Logical Spine (Conclusion-First / Pyramid Principle)

Avoid chronological activity logs ("Monday did X, Tuesday did Y"). Structure around **outcomes + evidence + decisions**:

1. **Headline Takeaway (`conclusion`)**: 1–2 sentence bottom-line status (on-track / at-risk / shipped) and highest-impact outcome.
2. **Key Outcomes (`claim` / `solution`) + Quantified Proof (`metric` / `evidence`)**: Attach real numbers, PR/doc/dashboard links, or benchmark deltas via `text_role: "reference"` edges so every outcome is verifiable rather than vague ("optimized performance").
3. **Blockers & Root Causes (`problem`)**: Only real risks or dependencies needing awareness or escalation — never list raw symptoms without root cause.
4. **Next Plan (`action`)**: Concrete next steps linked directly from outcomes or blockers (`infer` / `sequence`), with clear target milestone or owner.

## Report Quality Gates

- Zero empty claims like "completed lots of optimizations": attach at least one `metric` or concrete deliverable `evidence`.
- Every `problem` (blocker) should connect to an `action` (next step / escalation) so the reader sees ownership.
- Respect stakeholder `constraints` (e.g., audience is management vs. engineering peers, max length, emphasize ROI/schedule).
