# 13 — Paper method: Wang et al. (2026) comparative VLM study

Reference: Wang, S., Sheng, G., Yan, H., Min, W., & Jiang, S. (2026).
*A comparative study of vision–language models for food ingredient
recognition and nutrient estimation.* Current Research in Food Science,
12, 101405. https://doi.org/10.1016/j.crfs.2026.101405 (PMCID PMC13092701).

## ADR-009 — Product pipeline follows the paper (supersedes invariants #1/#2 for the main path)

**Decision (2026-12-09, team direction):** the default product pipeline is
the paper's method — the VLM recognises ingredients and then *directly
estimates* weight and nutrients per ingredient. The previous
database-grounded calculator is retained only as the `grounded` benchmark
baseline condition (`ESTIMATION_METHOD=grounded`), so the paper's central
comparison (direct VLM numbers vs. grounded numbers) stays measurable.

**Why this is defensible in the report:** the paper's headline finding is
that VLMs identify primary ingredients reasonably (best avg F1 0.6323,
Gemini 2.5 Flash) but their direct nutrient estimates are poor **even when
ground-truth ingredient labels are supplied** (errors often grow; fat
benefits most). Adopting the paper method as the product therefore ships a
known-weak estimator — the report must present the grounded condition as
the proposed remedy and quote both conditions' AvgMAE/AvgRelErr. Never
quote direct estimates as clinically precise (paper §4).

## Protocol replicated (paper §2)

| Element | Paper | This repo |
|---|---|---|
| Task 1 recognition | P/R/F1 with `Sim=max(LCS-Dice, synonym=1.0)`, Eqs. (1)–(6) | `app/eval/paper.py` |
| Progressive multi-view | A → A+B → A+B+C → A+B+C+D, Δ per view Eqs. (7)–(9); 2 views optimal | `_perceive_progressive` in `app/agents/graph.py`; API accepts ≤4 `images` |
| Task 2 nutrients | kcal, weight, fat, carb, protein; MAE/RelErr/AvgMAE/AvgRelErr Eqs. (10)–(13) | `app/eval/paper.py::aggregate_nutrient_errors`; direct prompt `app/prompts/estimate/v1.0.0.jinja` |
| Labeled ablation | nutrient estimation with vs without ground-truth ingredient labels | benchmark conditions `nutrient-labeled` / `nutrient-unlabeled`; graph accepts `ground_truth_labels` (eval only) |
| Decoding | temperature 0.2, max 4096 tokens, fresh client per sample | `PERCEPTION_TEMPERATURE=0.2`, `MAX_*_TOKENS=4096`, fresh provider per sample in `app/eval/benchmark.py` |
| Models | 17 configurations (GPT-4.1 mini … InternVL3-14B) | roster subset by available keys: `gemini-2.5-flash`, `gpt-4.1-mini`, `llama-4-scout` (Groq), `hy4-flash-free` (OpenCode), `mock`; extend `MODEL_ROSTER` as keys allow |
| Latency/cost | Table 6 (s, prompt/output tokens) | `CallMeta` per call → benchmark `mean_latency_s`, `llm_call` rows |

Adaptations (state these in the report): nutrients are estimated
*per ingredient* and summed in Python (paper elicits per-sample totals);
single-ingredient subset logic is replaced by per-component truth in
`labels.json`; the Indian `gold_v1` set addresses the paper's stated
Western-dataset limitation (§4 discussion) — run both datasets and report
the contrast.

## Datasets (both, per team decision)

Both use the normalized schema validated by
`app.eval.metrics.GroundTruthMeal`:

```json
[{"image": "dish001/view_A.jpg",
  "images": ["dish001/view_A.jpg", "dish001/view_B.jpg"],
  "split": "test",
  "components": [{"label": "steamed rice", "canonical_food": "rice_cooked", "mass_g": 150}],
  "kcal": 195, "protein_g": 4.0, "carb_g": 42.0, "fat_g": 0.6}]
```

- **Indian gold_v1:** `data/gold_v1/labels.json` + `data/gold_v1/images/…`
  (weighed meals; capture session still required — see docs/08).
- **Nutrition5K subset:** convert the Nutrition5K metadata (dish
  ingredients + weighed nutrition, 4 viewpoint frames per dish) into the
  schema above under `data/nutrition5k/labels.json` + `images/…`. Access to
  the raw dataset is via Google's Nutrition5K release (research use);
  images are *not* committed.

## Run the benchmark

```powershell
# Offline smoke run (mock provider, any tiny labeled set)
.\.venv\Scripts\python.exe -m app.eval.benchmark --dataset-name gold_v1 `
  --labels data/gold_v1/labels.json --images-dir data/gold_v1/images `
  --models mock --output results/wang2026_gold_mock.json

# Live comparative run (keys in .env: GEMINI_API_KEY / OPENAI_API_KEY / GROQ_API_KEY / OPENCODE_API_KEY)
.\.venv\Scripts\python.exe -m app.eval.benchmark --dataset-name nutrition5k `
  --labels data/nutrition5k/labels.json --images-dir data/nutrition5k/images `
  --models gemini-2.5-flash,gpt-4.1-mini,llama-4-scout,hy4-flash-free `
  --conditions recognition,nutrient-unlabeled,nutrient-labeled,grounded `
  --endpoint http://127.0.0.1:8000 --output results/wang2026_nutrition5k.json
```

Tables 2/5/6 of the paper map to `recognition_by_prefix`,
`progressive_deltas`, `nutrient-{unlabeled,labeled}` (+ `grounded`), and
latency/token fields in the output JSON.

## Product pipeline (paper method)

```mermaid
flowchart TD
    IN["intake: ≤4 views, EXIF/resize/quality"] --> REC["perceive_progressive<br/>A, A+B, ... merged ingredient set"]
    REC --> EST["estimate_direct<br/>per-ingredient weight/kcal/macros<br/>(labeled iff ground_truth_labels set)"]
    EST --> REP["assemble_direct_report<br/>point totals, provenance=VLM_DIRECT"]
```

`ESTIMATION_METHOD=grounded` runs the previous
perceive→route→verify→assess pipeline unchanged (baseline condition).
Corrections on direct reports scale nutrients proportionally to a corrected
mass; they do not re-ground values in the KB.
