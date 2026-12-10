# Diagrams (Mermaid)

All architecture, flow, and agent-orchestration diagrams for
**Adaptive Food Recognition and Nutritional Estimation Using Multimodal AI**,
written as [Mermaid](https://mermaid.js.org) source so they stay diff-able,
render on GitHub, and can be re-exported as images for the report/slides.

| File | Contents | Figures |
|---|---|---|
| [01-architecture-diagrams.md](01-architecture-diagrams.md) | System context (C4 L1), container architecture (C4 L2, as-built), module map M0–M12, deployment topology | Figs. 1–4 |
| [02-flow-diagrams.md](02-flow-diagrams.md) | Grounded end-to-end flow, direct-VLM end-to-end flow, sequence diagram, analysis lifecycle, routing T0/T1/T2, dual-index RAG, portion estimation, confidence & clarification | Figs. 5–12 |
| [03-agent-orchestration-diagrams.md](03-agent-orchestration-diagrams.md) | **As-built** LangGraph orchestration (both graphs + revision path), direct & grounded graph detail, state/Checkpoint flow, retry policy — plus the **spec** 7-agent target graph, clearly labelled | Figs. 13–16 |

## How to view / export

- **GitHub / VS Code:** open any file — Mermaid blocks render in preview.
- **Browser:** paste a block into <https://mermaid.live>.
- **Export PNG/SVG for the report or PPT:**

  ```bash
  npx -y @mermaid-js/mermaid-cli -i 02-flow-diagrams.md -o out/
  ```

## Conventions used in the diagrams

- 🟪 Purple = a VLM call happens here (the only places a model sees the image).
- 🟩 Teal/green = pure-Python deterministic stage (no LLM in the calculation path).
- 🟨 Amber = a decision, cap, or clarification point.
- Every number in a grounded report traces to a `food_nutrient` row via M7 —
  the VLM emits names and regions only, never kcal/grams (invariant P1).

## Honesty note (important for the report & viva)

The spec (`docs/02-modules.md §14`) describes a 7-agent graph with clarification
as a graph edge looping back to `portion`. The **implementation**
(`app/agents/graph.py`) instead runs two selectable graphs — `direct_vlm`
(default, Wang et al. 2026 baseline) and `grounded` (this project's method) —
with clarification handled by an out-of-graph revision path resuming from a
persisted `Checkpoint`. Fig. 16 draws the spec graph as the design target;
Figs. 13–15 draw what exists. Present them exactly that way.

Sources checked against: `app/agents/graph.py`, `app/agents/state.py`,
`app/agents/nodes/{perception,router,verify,assessment,estimate,reporting,revise}.py`,
`app/core/{assessment,constants}.py`, `app/rag/retriever.py`, `app/api/routes.py`,
`app/config.py`, `docs/01-architecture.md`, `docs/02-modules.md`, `docs/03-knowledge-base-and-rag.md`.
