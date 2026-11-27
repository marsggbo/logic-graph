# Archetype: `rfc` (Technical Design Doc / Architecture RFC)

**Recommended Mode**: `full` (persist `<rfc_name>.logicgraph.json`).

## Core Logical Spine

1. **Context & Pain Point (`context` → `problem`)**: What is broken or scaling poorly today, quantified with latency, cost, error rate, or maintenance burden (`metric` via `reference`).
2. **Goals & Non-Goals (`claim` + `constraints`)**: Explicit success criteria (`must`) and out-of-scope boundaries (`avoid`).
3. **Proposed Design (`solution`)**: Interfaces, data flow, state ownership, and failure handling. Group tightly coupled subsystems in `cluster` frames.
4. **Alternatives & Trade-offs (`counter` → `solution` / `claim`)**: Why rejected options fail under stated constraints; what downsides the chosen design accepts.
5. **Rollout, Observability & Rollback (`action`)**: Phased launch milestones, key alerts/metrics, and concrete rollback triggers.

## RFC Quality Gates

- Every `counter` (risk / trade-off) must have an outgoing mitigation or explicit acceptance rationale (`unaddressed-counter` = 0).
- Every `must` constraint from stakeholders must bind to at least one design or rollout node.
- Separate *what changes* (`solution`) from *how we prove it works safely* (`metric` + `action`).
