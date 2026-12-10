# Adaptive Food Recognition and Nutritional Estimation Using Multimodal AI

**Team:** The Invincibles · **Department:** Computer Science and Engineering
**Institution:** GVP College of Engineering (Autonomous) — Centre for Innovation

| Role | Name | Roll No. | Email | Mobile |
|---|---|---|---|---|
| Member | Gottumukkala Sri Abhigna | 323103310081 | 323103310081@gvpce.ac.in | 7799125455 |
| Member | Jetti Lakshmi Prasanna | 323103310097 | 323103310097@gvpce.ac.in | 7416654959 |
| Member | Harsha Vardhan Gandepalli | 323103310092 | 323103310092@gvpce.ac.in | 7207644341 |
| Member | Jami Sranay | 323103310095 | 323103310095@gvpce.ac.in | 9440706190 |
| Guide | Dr. G. Vani | — | vanig@gvpce.ac.in | 9703031020 |

---

## Meal photo analysis

Upload a single photo. The app identifies visible foods, estimates each portion, and retrieves per-100 g values from the bundled IFCT 2017 and USDA FoodData Central records. The report shows component estimates, uncertainty, the source of each reported nutrient, and questions for uncertain items. You can correct an item, add a missed item, or delete the report and its photo.

React uses shadcn/ui and AI SDK components from the shadcn.io registry. Express serves the frontend and proxies requests to FastAPI. LangGraph coordinates analysis, SQLite stores results, and Python computes nutrition.

## Hosted vision API — bring your own key

**No API key is bundled with this repo, and none belongs in git.** Live analysis is bring-your-own-key: copy [.env.example](.env.example) to `.env` (already gitignored), fill in **one** provider's key, set `MOCK_MODE=0`, restart the API (settings are loaded at startup — a running server keeps the old mock config until restarted), and confirm via `GET /healthz`, which reports the active provider.

All live providers speak the same OpenAI-compatible chat-completions protocol; FastAPI sends normalized images server-side and validates every reply against a Pydantic schema. The model never outputs calories or grams — nutrition arithmetic stays in Python.

| `VLM_PROVIDER` | Vision model | Key env var | Cost / limits |
|---|---|---|---|
| `gemini` (currently active) | `gemini-3.5-flash-lite` (set in `.env`; note `gemini-2.5-flash`, the code default, is retired for new users) | `GEMINI_API_KEY` | Free tier in Google AI Studio |
| `opencode` | `hy4-flash-free`, fallback `mimo-v2.6-flash-free` | `OPENCODE_API_KEY` | Free, but a **daily request limit** shared across the workspace (app + API). Returns `429 FreeUsageLimitError` once exhausted; resets at midnight UTC. [Limits](https://opencode.ai/docs/console/go/#usage-limits) |
| `openai` | `gpt-4.1-mini` | `OPENAI_API_KEY` | **Paid only** — OpenAI offers no free API chat/vision model (≈ $0.001–0.003 per analysis); requires billing enabled |
| `groq` | `meta-llama/llama-4-scout-17b-16e-instruct` | `GROQ_API_KEY` | Free tier available (check console limits) |

Example `.env` for live Gemini:

```ini
MOCK_MODE=0
VLM_PROVIDER=gemini
VLM_MODEL=gemini-3.5-flash-lite
GEMINI_API_KEY=<your key>
```

Status when this was last verified (Dec 2026): Gemini verified end-to-end through the app's provider (real photo → schema-validated components); an OpenCode key is stored locally but its free daily quota was already exhausted by OpenCode app usage that day, so OpenCode is not currently serving inferences.

With the default `MOCK_MODE=1`, the pipeline returns reproducible demo fixtures based on the photo hash and needs **no key and no network** — that is the offline demo/test path. Mock output demonstrates the workflow; live mode analyses the actual photo.

Security: keep keys server-side in `.env` or your deployment's secret settings. Never commit `.env`, paste keys into chat/issues/PRs, or share them — if a key is exposed, rotate it in the provider dashboard and replace it in `.env`.

## Build and deploy

Use Python 3.11 or 3.12 and Node.js 22. Run the commands in your deployment environment.

1. Install the backend with `python -m pip install -r requirements.txt`. Start FastAPI with `python -m uvicorn app.api.main:app`. Bind it to the private service address and set the port for your platform.
2. Run `npm ci` and `npm run build` for the frontend. Set `MEAL_API_URL` to the private FastAPI service URL and start Express with `npm start`.
3. Keep `SQLITE_PATH` and `ARTIFACTS_DIR` on the same persistent volume across deploys. Open the Express URL for the UI or FastAPI's `/docs` for the endpoint reference.

FastAPI initializes the bundled knowledge base on startup. The default runtime supports a single application instance. Set `ALLOW_GUEST=0` for account-only access. With guest access enabled, anyone with a guest report link can open that guest report.

## Accounts, scores and diet plans

Sign-in is local: Argon2id password hashes and an HttpOnly JWT cookie. Accounts, profiles,
meal-log mirrors and diet plans live in a second database so the analysis store stays
offline-capable. Start the bundled PostgreSQL with Docker:

```text
docker compose up -d db
```

Set `USER_DB_URL=postgresql+psycopg://meal:meal@127.0.0.1:5433/meal` in `.env`, then
restart FastAPI. Check `accounts.backend` in `GET /v1/meta` for `postgresql`.
Leave `USER_DB_URL` empty to use `data/users.db` offline. In development, if PostgreSQL
is unreachable, `GET /healthz` reports `sqlite-fallback` under `checks.accounts`.

Signed-in users get a profile-driven energy/macro target, a daily 0-100 score with its
components, a seven-day view, and a one-day diet plan. The plan model returns meal names
and candidate food IDs. Python applies the profile filters, assigns portions, and
computes nutrients from the knowledge base. Mock mode produces a deterministic
fallback plan, so the offline demo needs no key. `ALLOW_GUEST=1` keeps anonymous analysis
working; set it to `0` to require an account. The contract is in
[Accounts and scoring](docs/14-accounts-and-scoring.md).

## Methodology

Wang et al. evaluated ingredient recognition separately from nutrient estimation and found that an additional view helped recover missed ingredients. This app accepts one photo and verifies selected crops from that photo on complex plates. It computes nutrition in Python from the matched food records and the estimated portions. The report identifies uncalibrated estimates until the team collects weighed meals for validation. [Wang et al. (2026)](https://www.sciencedirect.com/science/article/pii/S266592712600105X)

The included knowledge base is a curated subset. A missed or unmatched component contributes no nutrient value and appears in the report as unaccounted. The scope of the weighed-meal evaluation and calibration is in the evaluation plan. [Knowledge base](docs/03-knowledge-base-and-rag.md) · [Evaluation plan](docs/08-evaluation.md)

When the weighed labels are ready, `python -m app.eval.run --endpoint <analysis-api-url>` measures component recognition, mass error, meal energy error, and confidence calibration against the test split. The evaluator requires a live-analysis API and an annotated dataset.

## Verify the source

```text
python -m ruff check app tests
python -m ruff format --check app tests
python -m mypy app/core app/api
python -m pytest tests/unit tests/integration -q
python -m app.rag.validate_kb
npm run build
```

[Architecture](ARCHITECTURE.md) · [API contract](docs/05-api-contracts.md) · [Engineering plan](docs/09-engineering-plan.md) · [Presentation specification](docs/report/05-presentation-spec.md)
