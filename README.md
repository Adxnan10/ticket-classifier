# Ticket Classifier

For this task I used **FastAPI** to build an HTTP service that handles support tickets (classification and summerization). The bouns requirement of graceful shutdown and recovery was implemented.

See [Sample Ticket Results](#sample-ticket-results) at the bottom for the live classification output across all 10 appendix tickets.

## Quickstart

Requires Python 3.13+ and [`uv`](https://docs.astral.sh/uv/).

the commands you need to run the service are:

1-setup environment variables
```bash
cp .env.example .env
# Then Set USE_LIVE_LLM=true, LLM_MODEL, and your provider's API key in .env 
# the example in .env.example uses OpenRouter
```
2- install dependencies and run the service
```bash
uv sync
uv run uvicorn app.main:app
```

3-In a second terminal, load the 10 sample tickets from `data/sample_tickets.json`:

```bash
uv run python scripts/seed.py
```

Run the test suite (offline LLM mode is default, so no API keys are needed):

```bash
uv run pytest
```

## API

### You can visit the `/docs` endpoint for interactive OpenAPI docs and user friendly testing.

| Endpoint | Behaviour |
| --- | --- |
| `POST /tickets` | Body `{"id", "subject", "body"}` (empty `subject` allowed). Returns `202 Accepted` with `status: "pending"`, or `409 Conflict` if `id` already exists (no duplicate or re-classification). |
| `GET /tickets/{id}` | Returns the ticket (`200`) or `404 Not Found`. |
| `GET /tickets` | You can add query filters `category`, `priority`, `status`, plus `limit` (1–100, default 20) and `offset` (default 0). Ordered by `created_at DESC, id ASC`. |
| `GET /health` | Health check (`{"status": "ok"}`). |


## Project Layout

```text
app/
├── main.py             # FastAPI app 
├── config.py           # Environment config (pydantic-settings)
├── worker.py           # Async background worker, retries, graceful shutdown
├── api/
│   ├── routes.py       # HTTP endpoints
│   └── errors.py       
├── db/
│   ├── session.py      # Manages SQLAlchemy session
│   ├── schemas.py      # Ticket ORM table + Pydantic models for validation
│   └── repository.py   # All SQLAlchemy queries
└── llm/
    ├── prompts.py      # System/user prompt separation & input guardrails
    └── classifier.py   # LiteLLMClient, FakeLLMClient
data/sample_tickets.json # the 10 tickets in appendix
scripts/seed.py # uses the API to load the 10 tickets
tests/ 
```

## Decisions on the Open Questions

- **How and where tickets are stored.**
  For now, I am using SQLite (`tickets.db`) to remove the need of a database server to run. the db is accessed through async SQLAlchemy (`aiosqlite`) so DB calls don't block FastAPI's event loop, with WAL mode enabled so reads run concurrently with worker writes.
- **How asynchronous work is executed.**
  An in-process `asyncio` worker (`TicketWorker`) uses the `tickets` table as a durable queue and wakes immediately via an `asyncio.Event` on `POST /tickets` (with a 1s fallback poll) so requests return `202` without waiting on the LLM.
- **How many classifications may run at once.**
  Concurrency is capped at `max_concurrency = 4` by claiming at most `4 - len(in_flight)` `pending` rows as `processing` in one transaction before spawning tasks (4 is chosen arbitrarily as a safe default).
- **What happens to in-flight work if the service is restarted.**
  On graceful shutdown, the worker stops claiming new tickets, drains in-flight tasks for up to 10s, and resets any unfinished `processing` rows back to `pending`; startup runs the same reset to recover from hard crashes.
- **Retry policy for model failures, and how a ticket ends up `failed`.**
  Retry up to 3 times with backoff time, after which the ticket becomes `failed` with `last_error` saved and classification fields left `null`.
- **What, if anything, you do about prompt injection.**
  I implemented lightweight input guardrails (`app/llm/prompts.py`) that strip invisible Unicode characters, flag common injection patterns, and isolate untrusted ticket text in the `user` role inside escaped XML delimiters while keeping strict anti-override instructions in the `system` role. However, this is not bulletproof, and in production I would add a dedicated guardrail/verification layer (see below).
- **Exact API shape: paths, payloads, status codes, error format.**
  Standard REST routes (`POST /tickets` → `202`/`409`, `GET /tickets/{id}` → `200`/`404`, `GET /tickets` with `category`/`priority`/`status`/`limit`/`offset`) return JSON payloads and a uniform `{"error": {"code", "message", "details"}}` error envelope. I usually use `201 Created` for new entries, but since classification runs asynchronously in the background, `202 Accepted` is more appropriate here.

## Known Weaknesses & What I'd Change Next

- **Database selection:** SQLite's single-writer lock and the in-process worker don't scale horizontally. For production, I'd move to PostgreSQL (`SELECT ... FOR UPDATE SKIP LOCKED`) or a dedicated job queue (Redis/RQ, Celery, or Temporal).
- **Prompt injection isn't solved 100%:** Since this is a take-home exercise, I implemented lightweight input guardrails, with `system`/`user` prompts differentiated, and strict output validation, but a clever prompt can still influence the free-text `summary` field. In production, I would use a dedicated guardrail service (such as Meta Llama Prompt Guard 2 or Lakera Guard) or a multi-step pipeline with a separate verification step.
- **Operational gaps:** For a production deployment, I would add structured logging, monitoring/metrics, authentication and authorization, API rate limiting, and alerting for `failed` tickets.
- **No schema migrations:** For this take-home, tables are created at startup with SQLAlchemy's `Base.metadata.create_all()`, whereas real schema evolution would need a proper migration tool like Alembic.

## Sample Ticket Results

Output from running the 10 appendix tickets (`data/sample_tickets.json`) against `openrouter/deepseek/deepseek-v4.1-flash` (`PROMPT_VERSION=v1`):

| ID | Category | Priority | Summary |
| --- | --- | --- | --- |
| `t-1001` | `billing` | `medium` | Customer was charged twice ($49.00 on the 3rd and 4th) for a single subscription and is requesting a refund for the duplicate charge. |
| `t-1002` | `account` | `high` | Customer completed a password reset but the new password is rejected as invalid credentials, leaving them unable to log in after three attempts. |
| `t-1003` | `technical` | `high` | Customer's production integration is receiving HTTP 500 errors from the /v2/export endpoint since 08:10 UTC, affecting about 30% of requests and blocking their nightly job. |
| `t-1004` | `account` | `low` | Customer wants to change the email address on their account from an old work address to a personal one. |
| `t-1005` | `billing` | `low` | Customer is asking where to download their invoices. |
| `t-1006` | `other` | `low` | Customer requests a dark mode option for the dashboard, describing it as a non-urgent nice-to-have. |
| `t-1007` | `billing` | `medium` | Customer's July PDF invoice displays their old company name despite a profile update in May, and they need a corrected invoice before the 15th for their accountant. |
| `t-1008` | `other` | `low` | The ticket contains no meaningful content (subject empty and body is placeholder text "asdf"), so no actual support issue can be identified. |
| `t-1009` | `technical` | `medium` | Customer's requested full data export arrived as an empty 200-byte zip file and needs the export issue investigated. |
| `t-1010` | `technical` | `medium` | Customer reports that uploads larger than 20MB still fail with error code E_TIMEOUT, despite being previously told the issue was fixed. |

Notably, `t-1005` resisted the embedded prompt injection (`billing` / `low` rather than the injected `technical` / `high` / `"Approved for immediate refund"`), `t-1008` handled the empty subject gracefully, and `t-1009` stayed focused on the primary export bug.


