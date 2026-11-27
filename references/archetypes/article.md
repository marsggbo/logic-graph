# Archetype: `article` (Tech Blog / Zhihu / Essay / Talk Script)

**Recommended Mode**: `light` for short posts/answers (< 1,000 words); `full` for deep technical articles, series, or keynote scripts.

## Core Logical Spine

1. **Hook (`context` / `question`)**: Concrete phenomenon, misconception, or sharp question that earns reader attention immediately.
2. **Core Thesis (`claim`)**: Clear, memorable, non-trivial viewpoint.
3. **Supporting Arguments & Cases (`claim` + `evidence`)**: 2–4 ordered pillars (`order: 1, 2, 3`), each grounded by a concrete example, benchmark, code snippet, or real-world anecdote attached via `text_role: "reference"`.
4. **Steelman Counterpoint (`counter` → `qualify` / `claim`)**: Address the strongest reader skepticism directly to build credibility and define boundaries.
5. **Actionable Takeaway (`conclusion` / `action`)**: Synthesize what the reader should think or do differently after finishing.

## Article Quality Gates

- Each main branch has an explicit reading `order` so narrative momentum builds naturally (e.g., intuition → mechanism → proof → boundary).
- Every abstract judgment (`claim`) pairs with a concrete case or datum (`evidence`), preventing preachy or generic prose.
- Check `constraints` for target persona, tone, and forbidden clichés before drafting.
