# Architecture Diagrams (Mermaid)

> **Adaptive Food Recognition and Nutritional Estimation Using Multimodal AI** — Team The Invincibles, GVPCE (CSE)
>
> All diagrams are [Mermaid](https://mermaid.js.org) source. They render natively on GitHub,
> in VS Code (Markdown Preview + Mermaid extension), and at <https://mermaid.live>.
> To export images: `npx -y @mermaid-js/mermaid-cli -i 01-architecture-diagrams.md -o out/`
>
> **Source of truth:** as-built code in `app/`, `frontend/`, `server.mjs`, plus the binding
> spec in `docs/01-architecture.md` and `docs/02-modules.md`. Where the spec and the code
> diverge (agent orchestration), both are drawn and labelled — see
> [03-agent-orchestration-diagrams.md](03-agent-orchestration-diagrams.md).

---

## Figure 1 — System context (C4 Level 1)

```mermaid
flowchart LR
    U["User<br/>student · dietician · demo judge"]
    S["Adaptive Food Recognition<br/>&amp; Nutritional Estimation<br/><br/>FastAPI + LangGraph pipeline<br/>M1–M11 · local KB + RAG<br/>confidence + clarification"]
    V["Vision provider<br/>OpenCode Hy4 Flash (live)<br/>or deterministic mock<br/>keyed by image SHA-256"]
    K["Local knowledge base<br/>IFCT 2017 + USDA snapshot<br/>SQLite + ChromaDB<br/>foods_v1 · dishes_v1"]
    F["USDA FoodData Central API<br/>cache-miss fallback only"]

    U -->|"meal photo + optional context"| S
    S -->|"report: components, masses,<br/>kcal, macros, confidence, questions"| U
    S -->|"image + JSON schema"| V
    V -->|"structured JSON<br/>(names/regions only — no kcal)"| S
    S <-->|"hybrid retrieval · per-100 g records"| K
    S -->|"cache miss only"| F
    F -->|"per-100 g nutrients"| S

    classDef sys fill:#E6F2F0,stroke:#0F766E,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#475569
    class S sys
    class V,K,F ext
```

**Reading it:** the system boundary is the only shaded box. Everything outside it is
replaceable: swap the VLM provider, lose the network entirely, and the demo still runs
(`MOCK_MODE=1` + local KB). The VLM is never trusted with a number.

| External dependency | If unavailable |
|---|---|
| VLM provider | `MOCK_MODE=1` deterministic fixtures keyed by image hash |
| USDA API | local index only, `stale_kb` flag |
| Chroma index | rebuild via `python -m app.rag.build_index`; else live USDA lookup, then `matched=False` |
| Network entirely | full pipeline still works (mock provider + local KB) |

---

## Figure 2 — Container architecture (C4 Level 2, as-built)

```mermaid
flowchart TB
    subgraph FE["Presentation — frontend/ + server.mjs"]
        UI["React 19 + shadcn/ui<br/>upload · report · clarify · correct"]
        EX["Express (server.mjs)<br/>serves built UI · proxies API calls"]
        UI --- EX
    end

    subgraph APP["Application — app/api · app/agents · app/eval"]
        API["FastAPI /v1<br/>POST /analyses · GET /{id}<br/>POST /{id}/clarify · PATCH component<br/>POST component · DELETE · /foods/search"]
        ORCH["LangGraph orchestrator<br/>app/agents/graph.py · analyze()<br/>2 graphs: direct_vlm · grounded<br/>typed state + Checkpoint"]
        EVAL["Evaluation harness<br/>app/eval · batch metrics<br/>calibration · baselines"]
        API --> ORCH
        EVAL --> ORCH
    end

    subgraph CORE["Domain core — app/core · app/rag · app/providers<br/>(pure Python — no FastAPI / UI / LangGraph imports)"]
        M1["M1 Intake"]
        M2["M2 Router"]
        M3["M3 Perception"]
        M4["M4 Matcher"]
        M5["M5 Portion"]
        M6["M6 Retrieval (RAG)"]
        M7["M7 Nutrition"]
        M8["M8 Critic"]
        M9["M9 Confidence + Clarify"]
        M10["M10 Report"]
        M11["M11 Persistence"]
        M1 --> M2 --> M3 --> M4 --> M5 --> M6 --> M7 --> M8 --> M9 --> M10 --> M11
    end

    subgraph DATA["Data — data/ (generated state, never hand-edited)"]
        DB[("SQLite — data/app.db<br/>foods · nutrients · analyses · llm_calls")]
        CH[("ChromaDB — data/chroma/<br/>foods_v1 · dishes_v1")]
        AR[("Artifacts — data/artifacts/{id}/<br/>input.jpg · crops · raw JSON · report.json")]
    end

    subgraph EXT["External (optional)"]
        VLM["VLM provider<br/>mock (default) · opencode<br/>openai · gemini · groq"]
        USDA["USDA FDC API<br/>cache miss only"]
    end

    EX -->|"HTTP / JSON"| API
    ORCH --> CORE
    CORE --> DB
    M6 --> CH
    M6 --> USDA
    M3 --> VLM
    ORCH --> AR

    classDef core fill:#E6F2F0,stroke:#0F766E
    class M1,M2,M3,M4,M5,M6,M7,M8,M9,M9,M10,M11 core
```

**Why the core is framework-free:** M1–M11 must be testable without a graph, a network,
or a database. LangGraph wires them; it does not contain them. The one piece of glue is
`app/core/assessment.py::evaluate_card()` — per component it runs
match → portion → nutrition → critic → confidence.

> Note: `src/` is a legacy dict-state adapter (`run_pipeline(state)`) that delegates to
> the same `app.agents.graph.analyze()` — it is not a second pipeline.

---

## Figure 3 — Component / module architecture (M0–M12)

```mermaid
flowchart LR
    subgraph PEEK["app/providers — M0"]
        PROV["get_provider()<br/>mock · opencode · openai<br/>gemini · groq<br/>validated Pydantic or raise"]
    end

    subgraph CORE["app/core — pure domain logic"]
        M1["M1 Intake<br/>intake.py"]
        M2["M2 Router<br/>router.py"]
        M3["M3 Perception<br/>perception.py"]
        M4["M4 Matcher<br/>assessment.py"]
        M5["M5 Portion<br/>portion.py"]
        M6["M6 Retrieval<br/>rag/retriever.py"]
        M7["M7 Nutrition<br/>nutrition.py"]
        M8["M8 Critic<br/>critic.py"]
        M9["M9 Confidence<br/>confidence.py + clarify.py"]
        M10["M10 Report<br/>report.py"]
        M11["M11 Store<br/>store.py"]
    end

    subgraph ADAPT["app/agents — thin LangGraph adapters"]
        NODES["nodes/: perception · router<br/>verify · assessment · estimate<br/>reporting · revise"]
        GRAPH["graph.py<br/>analyze() · revise()"]
        NODES --- GRAPH
    end

    subgraph EDGE["Edges"]
        API2["app/api<br/>main.py · routes.py"]
        UI2["frontend/ + server.mjs"]
        EVAL2["app/eval<br/>run · metrics · calibrate"]
    end

    UI2 --> API2 --> GRAPH --> NODES
    NODES --> M1 & M2 & M3 & M5 & M10
    M3 -->|"structured() calls"| PROV
    M4 --> M6 --> M7 --> M8 --> M9 --> M10 --> M11
    EVAL2 --> GRAPH

    classDef core fill:#E6F2F0,stroke:#0F766E
    class M1,M2,M3,M4,M5,M6,M7,M8,M9,M10,M11 core
```

**Invariants this boundaries enforces**

1. The VLM never outputs calories, grams, or nutrients — its JSON schema has no such field.
2. Nutrition arithmetic is pure Python (`app/core/nutrition.py`), unit-tested; IFCT energy in kJ ÷ 4.184.
3. `NULL` means "not reported", never `0`.
4. The UI renders only fields from `AnalysisResponse` — no metric computed client-side.
5. Retrieval must filter by `physical_state` (raw rice 345 vs cooked rice ≈130 kcal/100 g).
6. `MOCK_MODE=1` is the default and works fully offline.
7. Thresholds live only in `app/core/constants.py` (`TAU_ACCEPT=0.55`, `MAX_ROUNDS=2`, …).

---

## Figure 4 — Deployment topology (single laptop, CPU-only)

```mermaid
flowchart LR
    subgraph LAP["Dev / demo machine — Windows, 8 GB RAM, CPU-only"]
        direction TB
        FE1["Express + built React UI<br/>node server.mjs"]
        BE1["FastAPI<br/>uvicorn app.api.main:app"]
        DBF[("data/app.db<br/>SQLite")]
        CHF[("data/chroma/<br/>ChromaDB")]
        ARF[("data/artifacts/{analysis_id}/")]
        FE1 -->|"proxy /api"| BE1
        BE1 --> DBF & CHF & ARF
    end
    MOCK["MOCK_MODE=1 (default)<br/>deterministic fixtures<br/>by image SHA-256"]
    LIVE["Live mode<br/>VLM API key per provider<br/>optional USDA key"]
    MOCK -.-> BE1
    LIVE -.-> BE1

    classDef off fill:#E6F2F0,stroke:#0F766E
    class MOCK off
```

**Demo guarantee:** with no network and no API key, `MOCK_MODE=1` + the seeded local KB
runs the whole pipeline reproducibly — the system cannot fail in front of a jury.
A later Docker Compose deployment (FYP-2) needs no code change beyond env vars.
