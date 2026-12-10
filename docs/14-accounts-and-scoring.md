# 14 - Accounts, Scores and Diet Plans

This document defines the account layer added on top of the analysis pipeline: local
accounts, the profile that drives energy targets, the meal log, daily/weekly scores and
validated diet plans.

The invariants in `AGENTS.md` still hold. In particular, **the model never states a
calorie, gram or nutrient value**, and every number the UI shows comes from Python or
from `food_nutrient` rows.

---

## 1. Why a separate database

Analysis reports stay in `data/app.db` (SQLite) because the pipeline owns them and they
must replay offline. Accounts, profiles, meal-log mirrors and recommendations live in a
second database accessed through SQLAlchemy:

| Environment | `USER_DB_URL` | Backend |
|---|---|---|
| Local Docker | `postgresql+psycopg://meal:meal@127.0.0.1:5433/meal` | PostgreSQL 16 |
| Tests / offline demo | empty | `data/users.db` (SQLite, created beside `SQLITE_PATH`) |
| Production | required | PostgreSQL; no fallback |

`UserDatabase.init()` probes the URL. In non-production a failed probe logs a warning and
switches to SQLite so a stopped Docker daemon cannot take the app down. The active backend
is reported by `/healthz` (`sqlite-fallback` vs `ok`) and `/v1/meta`, so the fallback is
never silent. In `APP_ENV=production` the failure is fatal.

The link between the two stores is `analysis_id`. `analysis.user_id` (SQLite) records
ownership; `meal_logs(user_id, analysis_id)` is the account-side mirror used by the score
endpoints.

---

## 2. Authentication

| Concern | Implementation |
|---|---|
| Password hash | Argon2id via `argon2-cffi` (time 3, memory 64 MiB, parallelism 4) |
| Session | JWT (HS256) in an HttpOnly `meal_session` cookie, `SameSite=Strict`; `Authorization: Bearer` also accepted |
| Secret | `JWT_SECRET`, otherwise a generated `data/.jwt_secret` (gitignored) |
| Lifetime | `JWT_TTL_HOURS`, default 168 h |
| Revocation | `users.token_version` is embedded in the token; a password change increments it |
| Throttle | `/v1/auth/register` and `/v1/auth/login` share the request budget, 10 attempts per 15 min per host |
| Password policy | 10-128 characters, mixed letters and digits/symbols, common passwords rejected |

Anonymous access is controlled by `ALLOW_GUEST` (default `1`). Guests can analyse a photo
and open the report by link; they cannot see scores, plans, a profile or another user's
report. Set `ALLOW_GUEST=0` for a deployment that requires an account.

Ownership is checked with exact equality (`app/api/deps.py::authorize_owner`): a report
belonging to someone else returns `404 NOT_FOUND`, not `403`, so IDs cannot be probed.

---

## 3. Endpoints

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `POST` | `/v1/auth/register` | no | create account, seed profile, set cookie |
| `POST` | `/v1/auth/login` | no | verify password, set cookie |
| `POST` | `/v1/auth/logout` | no | clear cookie (`204`) |
| `GET` | `/v1/auth/session` | optional | current user + profile, or `{authenticated:false}` |
| `POST` | `/v1/auth/password` | yes | rotate password, invalidate old tokens |
| `GET` | `/v1/account/profile` | yes | profile with computed targets |
| `PUT` | `/v1/account/profile` | yes | replace profile, recompute targets |
| `GET` | `/v1/account/meals` | yes | recent meal-log rows |
| `POST` | `/v1/account/meals/{analysis_id}` | yes | set the meal type of a logged meal |
| `GET` | `/v1/scores/daily?date=` | yes | totals, targets, components, score |
| `GET` | `/v1/scores/weekly?end=` | yes | seven days ending `end` (default today) |
| `POST` | `/v1/recommendations` | yes | generate and store one day of meals |
| `GET` | `/v1/recommendations/latest` | yes | last stored plan |
| `POST` | `/v1/privacy/purge` | admin | purge stored images |

`/v1/analyses` upload accepts an optional session. When signed in, the analysis is owned by
that user and a `meal_logs` row is written once the report is `complete` or `partial`;
clarification and component corrections update the same row. Deleting an analysis deletes
its meal-log row. The content-addressed upload cache is scoped by `user_id`, so one user's
photo can never return another user's report.

---

## 4. Targets

Targets are computed in `app/core/scoring.py` (`TARGETS_VERSION = "mifflin-1"`):

1. BMR by Mifflin-St Jeor; `other` uses the midpoint of the male and female offsets.
2. TDEE = BMR x activity factor (1.2 / 1.375 / 1.55 / 1.725 / 1.9).
3. Goal adjustment: lose x0.85, maintain x1.0, gain x1.10.
4. Floors: 1200 kcal (female/other), 1500 kcal (male); cap 4000 kcal.
5. Protein 1.6 g/kg (lose, gain) or 1.2 g/kg (maintain), 40-250 g.
6. Fat 25% of energy (min 30 g); carbohydrate fills the remainder (min 50 g).
7. Fibre 14 g per 1000 kcal, 15-50 g.

Targets are returned by the API. The React layer only formats them. A profile change
recomputes and re-stores the snapshot; scores always use the current profile.

---

## 5. Daily score (0-100)

| Component | Max | Rule |
|---|---|---|
| Energy vs target | 35 | full within +/-10%, falling linearly to 0 at +/-40% |
| Protein | 25 | proportional to target, capped at full credit |
| Fibre | 20 | proportional to target, capped at full credit |
| Macro balance | 10 | thirds of credit for protein 10-35%, carbohydrate 45-65%, fat 20-35% of energy |
| Estimate coverage | 10 | `matched_mass_pct x confidence`, averaged over the day's meals |

Bands: `on_track` >= 80, `close` >= 60, otherwise `off_track`.

`NULL` stays `NULL`: a day with no meal reporting energy scores 0 for energy and says so in
`notes`; it is never treated as 0 kcal consumed. Missing meals produce `has_meals: false`
and an explanatory note instead of a fabricated score.

Weekly view: seven days ending on `end`, `average_score` over logged days only,
`adherence_days` = logged days with energy within +/-10% of target, and a streak of
consecutive logged days ending today.

---

## 6. Diet plans

The model receives targets, the diet pattern, the goal, recent totals, and up to 60
candidate foods. Python applies profile filters before sending the candidate list.
`PlanDraft` accepts meal names and candidate food IDs.

`validate_plan` then:

1. Drops IDs outside the candidate list or foods excluded by the profile filters.
2. Assigns a portion to each food and adjusts portions toward the energy target within configured bounds.
3. Computes nutrients from the knowledge base values per 100 g.
4. Sets `needs_review` if validation drops a food or the result misses the energy tolerance.

Mock mode and provider failure use `build_fallback_plan`, a deterministic selection from
the bundled knowledge base. The fallback uses the same profile filters and portion
calculation. Each stored recommendation records the provider, model, prompt version,
and validation summary.

The active prompt and evaluation metadata are in `app/prompts/recommend/v2.0.0.jinja`
and `app/prompts/recommend/v2.0.0.meta.json`.

---

## 7. Configuration

| Env var | Default | Meaning |
|---|---|---|
| `USER_DB_URL` | empty | account database; empty = SQLite beside `SQLITE_PATH` |
| `JWT_SECRET` | empty | signing secret; empty = generated `data/.jwt_secret` |
| `JWT_TTL_HOURS` | `168` | session lifetime |
| `COOKIE_SECURE` | `0` | set `1` behind HTTPS |
| `ALLOW_GUEST` | `1` | allow analysis without an account |

Start the database with `docker compose up -d db` (Adminer is optional via
`--profile tools`). Tests pass `user_db_url` as a temporary SQLite file, so they never
touch Docker or the repository's `data/` directory.

---

## 8. Tests

| File | Covers |
|---|---|
| `tests/unit/test_scoring.py` | target ranges, safety floor, perfect day, NULL handling, adherence |
| `tests/unit/test_recommend.py` | diet/allergy filters, unknown ids, no nutrient fields, deterministic fallback |
| `tests/integration/test_accounts_api.py` | register/login/logout/password rotation, ownership isolation, cache scoping, daily/weekly scores, profile targets, plan generation |
