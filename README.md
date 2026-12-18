# Học cùng — backend

FastAPI API for hoccung.com: magic-link login, family and learner profiles, the AI tutor chat (OpenAI Responses API, streamed over SSE), SymPy checks for maths, the daily AI-turn budget, and practice for maths, physics, chemistry and Ngữ văn: generated questions graded by SymPy (Pint for units; an answer list for Ngữ văn), homework, mastery and the parent report.

## Run locally

Requires Python 3.12, [uv](https://docs.astral.sh/uv/), and a checkout of `hoccung-content` next to this repo (`../hoccung-content`; or set `HOCCUNG_CONTENT_DIR`). The app refuses to start if a skill there has no generator here.

```bash
uv sync
cp .env.example .env          # edit as needed
uv run uvicorn app.main:app --reload --port 8000
```

- In `dev` the tables are created on start (SQLite file `hoccung-dev.db`), and `POST /v1/auth/magic-link` returns `dev_link` so you can log in without an email sender.
- `HOCCUNG_LLM_PROVIDER=fake` gives canned replies with no API key. Set `HOCCUNG_LLM_PROVIDER=openai` and `HOCCUNG_OPENAI_API_KEY` in `.env` to use the real tutor.
- Add your email to `HOCCUNG_ADMIN_EMAILS` (JSON list) to get `/admin`.

## Tests and lint

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

Tests use the fake provider and a temporary SQLite database.

## Production

```bash
POSTGRES_PASSWORD=... docker compose up -d --build
```

The container runs `alembic upgrade head`, then uvicorn on 127.0.0.1:8000. `../hoccung-content` is mounted read-only at `/content` (override with `CONTENT_DIR`). New migration: `uv run alembic revision --autogenerate -m "..."`.

## Layout

| Path | What it does |
|---|---|
| `app/config.py` | All settings (env prefix `HOCCUNG_`): models, prices, daily limits (100 full + 200 saver turns, trial 20), reset hour 06:00 VN |
| `app/account/` | Magic link, sessions (httpOnly cookie `hc_session`), profiles |
| `app/chat/` | Conversations, SSE message stream, budget |
| `app/orchestrator/` | System prompt, tools (`sympy_tool`, `safety_flag`), the tool loop |
| `app/llm/` | Provider interface, OpenAI and fake providers, model routing |
| `app/sci/` | Safe SymPy parsing, run in a process pool with a 5 s limit |
| `app/learning/` | Practice (plan §4.5–4.6): `skills.py` (`READY_SUBJECTS`, one skill graph per subject), `generators.py` (maths, one per skill, SymPy computes every key and each question is self-checked), `gen_physics.py`, `gen_chemistry.py` and `gen_literature.py` (same contract; Ngữ văn builds questions from the passages, word lists and question bank in `hoccung-content/literature/`), `grading.py` (numbers, expressions with required form, solution sets, pairs, inequalities, quantities with units, `text` answers for Ngữ văn (accents required; the same word without accents gets a spelling hint), first wrong step), `mastery.py` (BKT + FSRS review), `select.py` (60% weak / 30% current / 10% review), `routes.py`, `review_export.py` (teacher review packs) |
| `app/learning/writing.py` | Ngữ văn writing practice (luyện viết): tasks from `hoccung-content/literature/writing_tasks.yaml`, free checks (word and paragraph count), then AI feedback against the task's checklist (one AI turn; strict JSON, validated and length-capped so it cannot hand back an essay; retried once, not charged on failure). Never counts toward mastery. Prompt: `app/orchestrator/prompts/writing.md` |
| `app/sci/units.py` | Units with Pint for physics and chemistry: reads what learners type (decimal comma, 2,5.10^3, giờ/phút/giây, Ω, µ, °C, J/kg.K, mol/L, M, %, nguyên tử/phân tử as particles) |
| `app/evals/` | Maths accuracy eval (see below) |
| `app/admin/` | Overview, reported answers, question review queue (admin only) |

## Learning API

| Route | What it does |
|---|---|
| `GET /v1/learning/skills?subject=math\|physics\|chemistry\|literature` | A subject's skill graph (maths 1–12, physics 6–12, chemistry 7–12, Ngữ văn 2–12); other subjects 404 `subject_not_ready` |
| `GET /v1/writing/tasks`, `POST /v1/writing`, `GET /v1/writing?task_id=`, `GET /v1/writing/{id}`, `POST /v1/writing/{id}/report` | Ngữ văn writing practice: tasks for the learner's grade (`?all_grades=true` for all), submit a text or a revision (`parent_id`) for feedback (one AI turn; `422 writing_too_short` before any turn is spent), versions, "the feedback is wrong" |
| `POST /v1/practice/next` `{subject?, skill?}` | A new question; without `skill` the learner model picks within `subject` (default maths) |
| `POST /v1/items/{id}/attempts` `{answer, steps?, time_ms?}` | Grade an answer. Unreadable answers return `status: invalid` and don't count. Only the first try moves mastery. Practice shows the answer after 3 wrong tries; homework only once solved |
| `POST /v1/items/{id}/ask` | Open a tutor chat about this question. The tutor sees the question, the learner's answers and the grader's feedback; it only gets the answer key once the learner has seen it |
| `POST /v1/items/{id}/report` | "This question is wrong": hidden until an admin checks it |
| `POST/GET /v1/homework` `{subject?, skill?, count?}`, `GET /v1/homework/{id}` | Homework sets for the active learner (one subject per set; a `skill` decides the subject) |
| `GET /v1/learning/progress?subject=` | Skill map with levels and next steps for one subject |
| `GET /v1/parent/profiles/{id}/progress?subject=`, `…/report?days=7&subject=`, `POST …/homework` | Parent area (no learner active on the device). The report has totals over all subjects, one line per subject (`subjects`), and skill details for `subject` |

Practice uses no AI turns, so it stays open when the day's turns run out. An expired trial or a paused plan blocks new questions and answers (402 `plan_inactive`); progress and reports stay readable.

## Teacher review packs

Every subject's skills and sample questions go to `hoccung-content/review/<subject>.md` (to read) and `.csv` (to annotate in Excel / Google Sheets). Re-run after changing a skill or a generator:

```bash
uv run python -m app.learning.review_export            # all ready subjects
uv run python -m app.learning.review_export chemistry
uv run python -m app.learning.review_export literature
```

## Maths eval

Phase 1 target: ≥ 98% on 300 questions (plan §8). The set is frozen in `hoccung-content/evals/math-300.jsonl` (built from the generators, so every key comes from SymPy). The runner asks the real tutor (same prompt, tools, model routing) to solve each question and end with `ĐÁP ÁN: …`, then grades that answer with the practice grader. It measures solving accuracy, not teaching quality.

```bash
uv run python -m app.evals.math_eval run --set ../hoccung-content/evals/math-300.jsonl --limit 20 --confirm-cost
```

`--model routed|strong|cheap` (default `routed`, as in production). Results and a summary go to `eval-results/<time>/`; the exit code is 0 only when the target is met. With the OpenAI provider a run costs money, so it needs `--confirm-cost`.

## Not built yet

Real email sending, Google login, parent PIN, one device per profile, payments and top-up packs, the other five subjects' packs, source library (RAG), parent safety alerts, Langfuse tracing, LLM-written question templates, and homework reminders.
