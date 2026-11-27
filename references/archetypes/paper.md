# Archetype: `paper` (Academic / Conference / Journal Paper)

**Recommended Mode**: `full` (persist `<paper_name>.logicgraph.json` alongside manuscript).

## Core Logical Spine

Build a single, unbroken causal spine before writing prose:

1. **Context (`context`)**: Established domain trend or workload reality.
2. **Bottleneck / Gap (`problem`)**: Quantitative or structural failure of existing methods — explain *why* naive fixes fail.
3. **Core Insight / Thesis (`claim`)**: Falsifiable central thesis explaining *why* your direction resolves the gap.
4. **System / Method Design (`solution`)**: Concrete mechanisms, ideally grouped into `cluster` frames per component, each tracing back to a specific `problem` sub-node.
5. **Empirical / Formal Evidence (`evidence`, `metric`)**: Experiments, ablations, proofs, or literature citations attached to `claim` / `solution` via `text_role: "reference"` edges (so they ground claims without breaking reading flow) and ordered in Evaluation via `flow` edges.
6. **Limitations & Threats (`counter`)**: Explicit scope limits or overhead trade-offs paired with outgoing `qualify` / `solution` mitigations.

## Paper Quality Gates (Before Drafting)

- **Zero `unsupported-claim` errors**: Every `claim` must link to real measured data, a proof/derivation, or a verified citation — or be explicitly flagged `needs_evidence` for user confirmation before drafting.
- **No mystery numbers**: Any quantitative figure in a `problem` or `claim` must note its exact model/hardware/scope in `agent_notes` (slot `evidence` / `source`).
- **Explicit branch ordering**: When Introduction lists 3 challenges or Design has 3 modules, put explicit `order: 1, 2, 3` on the branching `flow` edges.
- **Draft parity**: Project with `--format skeleton --comment-style tex` (for LaTeX) or `md`, then run `check-draft` after writing each section to ensure no claim drifted or lost its evidence.
