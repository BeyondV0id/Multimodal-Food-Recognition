# Flow Diagrams (Mermaid)

> Companion to [01-architecture-diagrams.md](01-architecture-diagrams.md).
> Two estimation methods exist in the code, selected by `ESTIMATION_METHOD`
> (`app/config.py`, default `direct_vlm`) — both flows are drawn below:
> the **grounded** flow (Fig. 5, the database-grounded baseline) and the
> **direct-VLM** flow (Fig. 6, the default paper method, Wang et al. 2026).

---

## Figure 5 — End-to-end flow: grounded method (M1 → M11)

```mermaid
flowchart TD
    A["1 · Intake M1<br/>EXIF-orient · RGB · resize ≤ 1024 px<br/>quality q = 0.5·blur + 0.3·luma + 0.2·res"]
    B{"decodable and<br/>min side ≥ 256 px?"}
    C["2 · Perception M3 (VLM)<br/>decompose → components<br/>label · bbox · relative_size<br/>physical_state · occlusion<br/><i>schema has NO kcal / mass field</i>"]
    D["3 · Router M2<br/>tier T0 / T1 / T2 from q + scene + count<br/>VLM-call budget: T1 ≤ 3 · T2 ≤ 5"]
    E["4 · Verify (T1/T2 only)<br/>consistency re-decomposition (T2)<br/>per-crop VLM check of weakest cards"]
    F["5 · Match + Retrieve M4+M6<br/>alias → BM25 + dense → RRF → rerank<br/>physical_state filter is mandatory<br/>score &lt; 0.55 → matched=False"]
    G["6 · Portion M5<br/>scale anchor → area → heap volume<br/>→ density → grams ± 80% CI<br/>fallback: household prior × relative_size"]
    H["7 · Nutrition M7 (pure Python, no LLM)<br/>kcal = Σ per_100g × mass_g / 100<br/>kJ ÷ 4.184 · Atwater fallback · NULL ≠ 0"]
    I["8 · Critic M8<br/>mass balance · density plausibility<br/>macro-mass veto · source inconsistency"]
    J["9 · Confidence + Clarify M9<br/>7-signal fusion → hard caps → isotonic calibration"]
    K{"all components<br/>≥ τ_accept (0.55)?"}
    L["Clarification (≤ 2 rounds, ≤ 2 questions/round)<br/>ranked by expected error reduction"]
    M["10 · Report + Persist M10+M11<br/>AnalysisResponse + provenance + P10/P50/P90<br/>checkpoint versions recorded"]
    X(["rejected / partial"])

    A --> B
    B -->|"no"| X
    B -->|"yes"| C
    C -->|"no components"| X
    C --> D --> E --> F --> G --> H --> I --> J --> K
    K -->|"yes"| M
    K -->|"no"| L
    L -->|"answered → re-run steps 5–9<br/>affected components only"| F
    L -->|"skipped → complete (flagged)"| M

    classDef vlm fill:#EDE9FE,stroke:#6D28D9
    classDef pure fill:#E6F2F0,stroke:#0F766E
    class C,E vlm
    class H pure
```

**Invariants visible in the flow:** step 7 contains no LLM call at all; step 5 refuses
to guess below 0.55; step 9 asks the user only when the expected error reduction
justifies it (`TAU_IG_MIN = 0.02`, `MAX_ROUNDS = 2`).

---

## Figure 6 — End-to-end flow: direct-VLM method (default, Wang et al. 2026)

```mermaid
flowchart TD
    A["Intake M1<br/>one or more views (≤ 4)"]
    B["Progressive perception<br/>views shown as prefixes A, A+B, A+B+C…<br/>confirmed labels carried forward<br/>newly visible ingredients added"]
    C{"ground-truth labels<br/>supplied? (eval labeled condition)"}
    D["Relabel cards to ground-truth labels<br/>identity_score = 1.0 for supplied labels"]
    E["Direct estimation (VLM Task 2)<br/>one call → per-ingredient<br/>weight_g + kcal + protein/carb/fat/fibre"]
    F["Map estimates back to cards<br/>exact key, else fuzzy ≥ 0.55<br/>missing → empty nutrients, conf 0.25"]
    G["assemble_direct_report()<br/>provenance source = VLM_DIRECT<br/>limitations disclose non-grounded values"]
    A --> B --> C
    C -->|"yes"| D --> E
    C -->|"no — self-recognized"| E
    E --> F --> G

    classDef vlm fill:#EDE9FE,stroke:#6D28D9
    class B,E vlm
```

> This is the **baseline the paper argues against**: even with correct ingredients,
> direct VLM nutrient estimates are unreliable — which is exactly why the grounded
> method (Fig. 5) computes every number from database rows. The report must disclose
> direct-mode values as estimates, never as grounded facts (see `limitations`).

---

## Figure 7 — Sequence diagram: one analysis with clarification

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant UI as React UI via Express
    participant A as FastAPI /v1
    participant O as LangGraph orchestrator
    participant V as VLM provider
    participant R as Retriever + SQLite/Chroma
    participant N as Nutrition calculator M7

    U->>UI: upload meal photo (+ optional context)
    UI->>A: POST /v1/analyses (multipart)
    A->>O: analyze() — build GraphContext
    O->>O: M1 intake — EXIF fix, resize, quality q
    O->>V: M3 decompose (image + JSON schema)
    V-->>O: components (label, bbox, state — no kcal)
    loop per component
        O->>R: search(label, physical_state)
        R-->>O: candidates + scores
    end
    O->>O: M5 portion — anchor → area → volume → grams ± CI
    O->>N: M7 compute(per_100g × grams / 100)
    N-->>O: kcal + macros (NULL preserved)
    O->>O: M8 critic + M9 fuse/calibrate confidence
    alt any component below τ_accept
        O-->>A: status = needs_clarification + questions
        A-->>UI: render question form (≤ 2 questions)
        U->>UI: answers (or skip)
        UI->>A: POST /v1/analyses/{id}/clarify
        A->>O: revise() — re-evaluate changed cards only
    end
    O-->>A: AnalysisResponse (validated)
    A->>R: persist analysis + checkpoint + artifacts
    A-->>UI: report JSON
    UI-->>U: components · kcal · ranges · provenance · confidence
```

---

## Figure 8 — Analysis lifecycle (state diagram)

```mermaid
stateDiagram-v2
    [*] --> received
    received --> rejected: decode / quality hard failure
    received --> decomposed: perception ok
    decomposed --> matched: ≥ 1 component matched (score ≥ 0.55)
    decomposed --> needs_clarification: all unmatched
    matched --> scored: portion + nutrition + critic done
    scored --> needs_clarification: min confidence < τ_accept
    scored --> complete: all confidences ≥ τ_accept
    needs_clarification --> scored: user answered (≤ 2 rounds)
    needs_clarification --> complete: user skipped (flagged low-confidence)
    complete --> [*]
    rejected --> [*]
```

`status` on the `analyses` row is the single source of truth for the UI.

---

## Figure 9 — Adaptive routing tiers T0 / T1 / T2 (M2)

```mermaid
flowchart TD
    S["Signals<br/>image quality q (blur · luma · resolution)<br/>VLM scene_complexity + component_count<br/>user-correction history (session bias)"]
    D1{"q ≥ 0.75<br/>and count ≤ 1?"}
    D2{"q < 0.45 or count > 8<br/>or scene = cluttered?"}
    T0["T0 — Simple<br/>1 dominant food, sharp, no occlusion<br/>decompose → match → portion → compute<br/><b>1 VLM call · 3–5 s · ≈ $0.001</b>"]
    T1["T1 — Mixed plate<br/>2–8 components, adequate light<br/>T0 + crop verification + critic<br/><b>2–3 VLM calls · 6–12 s · ≈ $0.004</b>"]
    T2["T2 — Ambiguous<br/>blur · occlusion · unknown cuisine · > 8 comps<br/>T1 + consistency sampling + clarification<br/><b>4–5 VLM calls · 12–25 s · ≈ $0.010</b>"]

    S --> D1
    D1 -->|"yes"| T0
    D1 -->|"no"| D2
    D2 -->|"yes"| T2
    D2 -->|"no"| T1
```

Budgets are enforced constants, not suggestions: `MAX_VLM_CALLS_T1 = 3`,
`MAX_VLM_CALLS_T2 = 5` (`app/core/constants.py`). The router is two-phase —
a cheap pre-route from image statistics, then a re-route from the VLM's own
`scene_complexity` / `component_count` in the same response (no extra call).

---

## Figure 10 — Dual-index hybrid retrieval (M4 + M6)

```mermaid
flowchart TD
    Q["Component label + physical_state<br/>+ local_name alias"]
    N["Normalise M4<br/>lowercase · strip quantities · singularise<br/>transliterate Telugu/Hindi spellings"]
    A{"exact alias<br/>hit?"}
    DONE["Return match<br/>match_type=alias · score 1.0"]
    B1["BM25 top-40<br/>exact-name recall"]
    B2["Dense top-40<br/>bge-small-en-v1.5 · 384-d"]
    RRF["RRF fusion (k = 60)<br/>Σ 1/(60 + rank) over both lists"]
    F["<b>physical_state filter (pre-search)</b><br/>cooked rice ≈130 vs raw rice 345 kcal/100 g"]
    RR["Cross-encoder rerank<br/>ms-marco-MiniLM-L-6-v2 · top-20 → best + alternates"]
    T{"best score<br/>≥ 0.55 (TAU_ACCEPT)?"}
    OUT["Accept best + alternates<br/>score 0.55–0.75 → medium-confidence flag"]
    API["USDA live lookup<br/>Foundation / SR Legacy only → cached"]
    UNK["matched = False<br/>→ clarification (never guess)"]
    COLL["Dual collections<br/>foods_v1 = ingredients<br/>dishes_v1 = composites<br/>(recipe fractions → derived per-100 g)"]

    Q --> N --> A
    A -->|"yes"| DONE
    A -->|"no"| B1 & B2
    B1 --> RRF
    B2 --> RRF
    RRF --> F --> RR --> T
    T -->|"yes"| OUT
    T -->|"no"| API
    API -->|"hit"| OUT
    API -->|"miss"| UNK
    COLL -.->|"is_composite routes here"| B2

    classDef warn fill:#FEF3C7,stroke:#B45309
    class F warn
```

> As-built note: `app/rag/retriever.py` implements this stage-aware retrieval over the
> verified ingredient (`foods_v1`) and prepared-dish (`dishes_v1`) records, with the same
> 0.55 acceptance threshold — below it the component is `matched=False`, not best-guessed.

---

## Figure 11 — Portion estimation flow (M5)

```mermaid
flowchart TD
    A["Component bbox<br/>+ container bbox (plate/bowl)"]
    B{"scale anchor<br/>available?"}
    B1["Reference object<br/>fork 19 cm · spoon 18 cm · palm 8.5 cm<br/>katori rim 9 cm — ±5%"]
    B2["Plate/bowl from is_container<br/>dinner plate 26 cm · bowl rim 14 cm — ±10%"]
    B3["User context size words<br/>“medium plate”, “small bowl” — ±15%"]
    B4["None → household prior<br/>katori rice ≈125 g · chapati ≈45 g<br/>× relative_size — ±35%"]
    C["px_per_cm = anchor_px / assumed_cm"]
    D["Area A = bbox_px / px_per_cm² × fill_factor (0.55–0.85)"]
    E["Heap volume V = A × h × s<br/>h = k_class·√A (flat .12 · mounded .28 · stacked .45)"]
    F["Mass m = V × ρ (density per food class)<br/>e.g. cooked rice ρ=0.85 · dal ρ=1.00 g/ml"]
    G["80% interval<br/>σ_log = √(σ_anchor²+σ_area²+σ_volume²+σ_density²)<br/>CI = m × exp(±1.28·σ_log)"]
    H["Composite dish?<br/>split m by recipe fractions fᵢ<br/>flag method=composite_recipe"]

    A --> B
    B -->|"object"| B1 --> C
    B -->|"plate"| B2 --> C
    B -->|"context"| B3 --> C
    B -->|"none"| B4 --> G
    C --> D --> E --> F --> H --> G
```

Densities and heap constants are calibrated on the team's own weighing session —
the single most credible artefact for the viva (“we weighed it, here is the error”).

---

## Figure 12 — Confidence fusion, calibration & clarification (M9)

```mermaid
flowchart LR
    subgraph SIG["7 signals ∈ 0..1"]
        S1["s_ident<br/>identity"]
        S2["s_retr<br/>retrieval margin"]
        S3["s_port<br/>portion plausibility"]
        S4["s_crit<br/>critic verdict"]
        S5["s_img<br/>image quality"]
        S6["s_state<br/>known state"]
        S7["s_cover<br/>1 − occlusion"]
    end
    FUSE["Weighted fusion<br/>raw = .28·s_ident + .20·s_retr + .18·s_port<br/>+ .14·s_crit + .08·s_img + .07·s_state + .05·s_cover"]
    CAP["Hard caps (pre-calibration)<br/>unmatched → ≤ 0.25<br/>critic veto → ≤ 0.40 · severe blur → ≤ 0.55"]
    CAL["Isotonic calibration<br/>fitted on dev split · monotone"]
    MEAL["Meal confidence<br/>coverage^0.5 × Σ wᵢ·cᵢ (mass-weighted)<br/>+ Monte-Carlo P10/P50/P90 totals"]
    ASK{"min component<br/>confidence ≥ 0.55?"}
    Q["Clarification questions<br/>ranked by expected error reduction<br/>≤ 2/round · ≤ 2 rounds"]
    DONE["complete<br/>report"]

    S1 & S2 & S3 & S4 & S5 & S6 & S7 --> FUSE --> CAP --> CAL --> MEAL --> ASK
    ASK -->|"yes"| DONE
    ASK -->|"no"| Q
    Q -->|"answered: re-evaluate<br/>changed cards only"| FUSE
    Q -->|"skipped: complete, flagged"| DONE

    classDef warn fill:#FEF3C7,stroke:#B45309
    class CAP,Q warn
```

Confidence is measured, never self-reported by the model (principle P3).
All thresholds live in `app/core/constants.py` and are imported everywhere.
