# Agent Orchestration Diagrams (Mermaid)

> Companion to [01-architecture-diagrams.md](01-architecture-diagrams.md) and
> [02-flow-diagrams.md](02-flow-diagrams.md).
>
> **Read this first — there are two different graphs, and honest labelling matters:**
>
> | Graph | Where | Status |
> |---|---|---|
> | **As-built** (Fig. 13–15) | `app/agents/graph.py` (`analyze()`) | What actually runs. Two selectable LangGraph graphs + an out-of-graph revision path. |
> | **Spec / design target** (Fig. 16) | `docs/02-modules.md §14.4` | The 7-agent graph the project was designed around. Drawn here for the report's methodology chapter — do **not** present it as implemented. |
>
> Selection is by config: `ESTIMATION_METHOD=direct_vlm` (default) or `grounded`
> (`app/config.py`). `src/agents/graph.py` is only a legacy dict adapter over the same code.

---

## Figure 13 — Agent orchestration AS BUILT (overview)

```mermaid
flowchart TB
    ENTRY["analyze(analysis_id, image, context, config, conn)<br/>FastAPI route builds GraphContext:<br/>image views · provider · KnowledgeBase<br/>tier override · ground-truth labels (eval)"]
    SEL{"ESTIMATION_METHOD"}

    subgraph DIR["Lane A — direct_vlm (DEFAULT) · _DIRECT_GRAPH"]
        direction LR
        A1["perceive_progressive<br/>multi-view prefix recognition"]
        A2["estimate_direct<br/>VLM Task-2 nutrients"]
        A3["assess_direct<br/>map estimates → cards"]
        A1 --> A2 --> A3
    end

    subgraph GRD["Lane B — grounded (baseline) · _GRAPH"]
        direction LR
        B1["perceive_single<br/>1 VLM call → cards + anchors"]
        B2["route_tier<br/>T0 / T1 / T2"]
        B3["verify_components<br/>T1/T2 crop + consistency checks"]
        B4["assess_grounded<br/>evaluate_card() × N cards"]
        B1 --> B2 --> B3 --> B4
    end

    REP1["assemble_direct_report()<br/>status complete | partial"]
    REP2["make_grounded_report()<br/>+ select_questions() → needs_clarification?"]
    OUT["AnalysisResponse<br/>+ Checkpoint persisted<br/>(provider · model · prompt_version<br/>kb_version · compute_version)"]

    ENTRY --> SEL
    SEL -->|"direct_vlm"| A1
    SEL -->|"grounded"| B1
    A3 --> REP1 --> OUT
    B4 --> REP2 --> OUT

    subgraph REV["Revision path — runs OUTSIDE both graphs (app/agents/nodes/revise.py)"]
        direction LR
        R1["User action<br/>clarify answers · PATCH correction<br/>add component · skip questions"]
        R2["revise_analysis() from Checkpoint<br/>grounded: re-evaluate CHANGED cards only<br/>direct: rescale nutrients by mass ratio"]
        R3["Round budget MAX_ROUNDS = 2<br/>resolved set prevents re-asking"]
        R1 --> R2 --> R3
    end
    OUT -.->|"resume / correct"| R1
    R3 -.->|"new report"| OUT

    classDef vlm fill:#EDE9FE,stroke:#6D28D9
    classDef core fill:#E6F2F0,stroke:#0F766E
    class A1,A2,B1,B3 vlm
    class B4 core
```

**Why two graphs?** `direct_vlm` reproduces the Wang et al. (2026) comparative method
(progressive recognition → direct nutrient estimation) as the paper's baseline.
`grounded` is this project's method: every number comes from the knowledge base,
computed by M7 in pure Python. Running both on the same images *is* the experiment.

---

## Figure 14 — Direct-VLM graph in detail (`_DIRECT_GRAPH`)

```mermaid
flowchart TD
    START([START])
    P["perceive_progressive<br/>for each view prefix A, A+B, …:<br/>VLM decompose → clean_components()<br/>confirmed labels carried forward<br/>identity_score = view agreement"]
    E["estimate_direct<br/>labeled? → relabel cards to ground truth<br/>one VLM call → IngredientEstimate[]<br/>(weight_g, kcal, macros per ingredient)"]
    A["assess_direct<br/>exact key match, else SequenceMatcher ≥ 0.55<br/>missing estimate → empty nutrients, conf 0.25<br/>provenance source = VLM_DIRECT"]
    END([END → assemble_direct_report])
    START --> P --> E --> A --> END

    classDef vlm fill:#EDE9FE,stroke:#6D28D9
    class P,E vlm
```

One view ⇒ one recognition call, exactly the paper's single-view task.
`identity_score` falls back to a 0.65 prior when only one view is supplied.

---

## Figure 15 — Grounded graph in detail (`_GRAPH`) + clarification loop

```mermaid
flowchart TD
    START([START])
    P["perceive_single<br/>VLM decompose → clean_components()<br/>cards[] (foods) + anchors[] (containers)<br/>scene_complexity retained"]
    R["route_tier<br/>choose_tier(q, scene, components)<br/>→ T0 | T1 | T2 + VLM budget"]
    V{"tier?"}
    V0["verify_components: skip<br/>T0 — budget spent on perception only"]
    V1["verify_components:<br/>T1 → crop-verify weakest card<br/>T2 → + consistency re-decompose<br/>+ crop-verify 2 weakest cards"]
    A["assess_grounded<br/>per card evaluate_card():<br/>match (≥0.55) → portion ± CI →<br/>scale_nutrients → critic flags →<br/>fuse + cap + calibrate confidence"]
    REP["make_grounded_report()<br/>select_questions() unless skipped<br/>or round ≥ MAX_ROUNDS"]
    END([END])
    START --> P --> R --> V
    V -->|"T0"| V0 --> A
    V -->|"T1 / T2"| V1 --> A
    A --> REP --> END

    REP -.->|"status=needs_clarification<br/>POST /{id}/clarify"| A
    REP -.->|"status=complete / partial"| END

    classDef vlm fill:#EDE9FE,stroke:#6D28D9
    classDef core fill:#E6F2F0,stroke:#0F766E
    class P,V1 vlm
    class A core
```

The clarification loop is **not** a graph edge: the report is returned with
`status=needs_clarification`, and the answer arrives later as a new request that
resumes from the persisted `Checkpoint` (Fig. 13, revision path). Only changed
cards are re-evaluated; unchanged assessments are reused verbatim.

---

## Figure 16 — Spec orchestration: the 7-agent design target (docs/02 §14.4)

```mermaid
flowchart TD
    START([start])
    INTAKE["intake<br/>M1 — decode · EXIF · quality gate"]
    FAIL([failed])
    ROUTER["router<br/>M1+M2 — tier + compute budget"]
    PERC["perception<br/>M3 — VLM decomposition"]
    PORT["portion<br/>M5 — mass_g + CI per component"]
    RETR["retrieval<br/>M4+M6 — matches"]
    CALC["calculator<br/>M7 — nutrients from DB rows only"]
    CRIT["critic<br/>M8 — issues + penalties (T1/T2: VLM)"]
    CONF["confidence<br/>M9 — fuse + calibrate"]
    ASM["assemble<br/>M10 — AnalysisResponse"]
    CLAR["clarify<br/>M9 — ranked questions"]
    DONE([complete])

    START --> INTAKE
    INTAKE -->|"rejected"| FAIL
    INTAKE --> ROUTER --> PERC
    PERC -->|"no components"| FAIL
    PERC --> PORT --> RETR --> CALC --> CRIT --> CONF
    CONF -->|"all ≥ τ_accept"| ASM
    CONF -->|"any < τ_accept"| CLAR
    CLAR -->|"user answered"| PORT
    CLAR -->|"user skipped"| ASM
    ASM --> DONE

    classDef spec fill:#FEF3C7,stroke:#B45309,stroke-dasharray:5 5
    class INTAKE,ROUTER,PERC,PORT,RETR,CALC,CRIT,CONF,ASM,CLAR spec
```

> ⚠️ **Design target, not as-built.** In the implementation several spec agents are
> fused into single nodes (`assessment.evaluate_card` = portion+retrieval+calculator+
> critic+confidence per card) and clarification lives in the revision path, not a
> graph edge. Use Fig. 16 to explain intent; use Figs. 13–15 to describe the system
> that exists. The report's system-description chapter should say exactly this.

---

## Agent roster (as-built nodes → modules)

| Node (as-built) | File | Modules | LLM? | Emits into state |
|---|---|---|---|---|
| `perceive_single` / `perceive_progressive` | `nodes/perception.py` | M3 | yes (VLM) | `cards`, `anchors`, `scene` |
| `route_tier` | `nodes/router.py` | M1, M2 | no | `tier` |
| `verify_components` | `nodes/verify.py` | M3, M8 | yes (T1/T2) | revised `cards` (identity scores/flags) |
| `assess_grounded` | `nodes/assessment.py` → `core/assessment.py` | M4, M5, M6, M7, M8, M9 | no | `assessments`, `calibration` |
| `estimate_direct` / `assess_direct` | `nodes/estimate.py` | M3 (+ VLM Task 2) | yes (VLM) | `estimates` → `direct_components`, `direct_provenance` |
| *(reporting, post-graph)* `make_grounded_report` | `nodes/reporting.py` | M9, M10 | no | `AnalysisResponse` (+ questions) |
| *(post-graph)* `assemble_direct_report` | `core/report.py` | M10 | no | `AnalysisResponse` |
| `revise_analysis` / `revise_direct` | `nodes/revise.py` | M4–M11 (changed cards) | no | new `Checkpoint` + report |

## State that flows between agents

`GraphState` (per run) → `Checkpoint` (persisted, resumable):

```mermaid
flowchart LR
    subgraph CTX["GraphContext — injected per run"]
        C1["image views (PreparedImage)"]
        C2["provider (VisionProvider)"]
        C3["KnowledgeBase (SQLite + Chroma)"]
        C4["context · tier_override<br/>ground_truth_labels (eval only)"]
    end
    subgraph ST["GraphState — node to node"]
        S1["cards[] · anchors[] · scene · tier"]
        S2["assessments[] · calibration[]"]
        S3["estimates[] · direct_components[]"]
        S4["limitations[]"]
    end
    subgraph CK["Checkpoint — persisted in SQLite"]
        K1["provider · model · prompt_version"]
        K2["kb_version · compute_version"]
        K3["cards · assessments · anchors"]
        K4["round · resolved · skipped<br/>direct_components (direct mode)"]
    end
    CTX --> ST --> CK
    CK -->|"clarify / correct / add"| ST
```

Every stored analysis records `provider`, `model`, `prompt_version`, `kb_version`,
`compute_version` — reports are reproducible, so these fields are never dropped.

## Retry & degradation policy (per failure)

| Failure | Retry | Then |
|---|---|---|
| Provider timeout | 1 (backoff 1 s) | degraded: `status=partial`, confidence 0 |
| Schema violation | 1 with "previous answer violated the schema: …" | regex-extract labels only + flag |
| Chroma empty / index missing | 0 | live USDA lookup, else `matched=False` |
| USDA HTTP 429 | 2 (1 s, 4 s) | local index only, flag `stale_kb` |
| Critic / verify failure | 0 | skip penalties, log limitation, continue |
| Intake reject / no components | — | fatal: `status=rejected/partial` |

```mermaid
flowchart TD
    CALL["VLM structured call<br/>(max 2 attempts, backoff 0.5 s / 1.5 s)"]
    OK{"valid Pydantic<br/>object?"}
    RETRY["retry once<br/>schema-violation feedback"]
    DEG["degrade, never crash<br/>partial report · limitation logged<br/>confidence reflects the failure"]
    CALL --> OK
    OK -->|"yes"| DONE["validated result<br/>CallMeta logged (tokens · latency · cost)"]
    OK -->|"no"| RETRY --> OK
    RETRY -.->|"still failing"| DEG
```
