# Remember This

A small memory assistant that stores facts expressed in plain English and answers questions about them later —
for example, "the Wi-Fi password at the cabin is ...", followed weeks later by "what is the Wi-Fi password
at the cabin?". Runs as a Telegram bot.

## Try it

Open **[@remember_this_ksk_bot](https://t.me/remember_this_ksk_bot)** on Telegram and send `/start`.

- Send a fact ("my locker code is 4821"), then ask about it later ("what's my locker code?").
- `/help` explains what is stored and where. `/forget` deletes everything stored about you, after a
  confirmation tap.
- The first reply after a quiet period can take 10+ seconds while the serverless function and database wake up.
- The bot is open to anyone and limited to 30 messages per hour per user. Your messages and the bot's answers
  are sent to Langfuse (a tracing service) and kept for about a month for debugging. `/forget` does not remove
  those traces, so don't send anything you wouldn't want stored there.

The main purpose of the project is to learn **LLM observability and evaluation**: tracing an LLM-driven
system, building a dataset to measure it against, using LLM judges where deterministic checks are not enough,
validating those judges against human labels, and using the results to guide changes.

## What it does

- Store a fact in natural language; an LLM extracts and confirms what it understood.
- Ask a question in natural language; it answers from what you've told it, citing the memory and date it
  came from — or says plainly that it has nothing on that topic.
- Point lookup only for now (one memory answers one question). No memory correction beyond wiping everything,
  no reminders, no group chats.

## Current implementation

The core agent is implemented in Python with [Pydantic AI](https://ai.pydantic.dev/). It uses Postgres with
`pgvector` for storage and retrieval and [Langfuse](https://langfuse.com/) for tracing. The bot runs on AWS Lambda behind a Lambda
Function URL, deployed via GitHub Actions on a tagged release.

## Eval results

Latest run against the 61-case hand-built eval set, at the thresholds chosen from the sweep:

| Metric | Result |
|---|---|
| Faithfulness (no fabricated detail) | 100% (61/61) |
| Correctness | 88.5% (54/61) |
| Verbatim fidelity (identifiers, proper nouns) | 95.8% (23/24) |
| Abstention correctness | 94.0% (47/50) |
| Attribution (cited memory supports the answer) | 100% (47/47) |
| Routing (correct tool chosen) | 100% (61/61) |


## Run it locally

**You need:** [uv](https://docs.astral.sh/uv/) (it installs Python 3.12), a Postgres database with the
`pgvector` extension, an OpenAI-compatible LLM and embeddings endpoint, and a free
[Langfuse](https://langfuse.com/) project.

**1. Install dependencies**

```bash
git clone https://github.com/kruthis123/remember-this.git
cd remember-this
uv sync
```

**2. Start a database.** Either a free [Neon](https://neon.tech) project, or locally with Docker:

```bash
docker run -d --name remember-pg -e POSTGRES_PASSWORD=postgres -p 5432:5432 pgvector/pgvector:pg17
# DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres
```

**3. Configure.** Copy `.env.example` to `.env` and fill it in:

```bash
cp .env.example .env
```

| Variable | What to put |
|---|---|
| `DATABASE_URL` | Postgres connection string (Neon needs `?sslmode=require`). |
| `LLM_BASE_URL`, `LLM_API_KEY` | Any OpenAI-compatible endpoint (OpenAI, Ollama, a hosted gateway). |
| `LLM_MODEL`, `EMBEDDING_MODEL` | Model names on that endpoint. The schema stores **1024-dimension** embeddings (`bge-m3`), so another embedding model needs `vector(1024)` changed in `remember_this/db/schema.sql`. |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` | From your Langfuse project. Tracing is not optional. |
| `USER_ID_SALT` | Any random string (`python -c "import secrets; print(secrets.token_urlsafe(32))"`). |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` | Placeholders are fine unless you connect a real bot (see below). |

`JUDGE_MODEL` and `GENERATOR_MODEL` must differ from `LLM_MODEL`; they are only used by the evals.

**4. Create the tables**

```bash
uv run python -m remember_this.db.scripts.init_db
```

**5. Talk to the agent**

```bash
# Stores a fact, then asks about it, through the real agent, database and tracing
uv run python -m scripts.test_run_turn_tracing

# The full bot flow (commands, /forget, rate limit, error replies) with Telegram mocked out
uv run python -m scripts.test_webhook_handlers
```

Both scripts print the replies, and each turn shows up as a trace in Langfuse.

**6. Run the evals** (calls the LLM for every case, so it takes a while and uses quota)

```bash
uv run python -m evals.harness.run
```

**Connecting a real Telegram bot.** There is no local server: the webhook is an AWS Lambda handler
(`remember_this/bot/webhook.py`) that Telegram calls over HTTPS. Create a bot with
[@BotFather](https://t.me/BotFather), set the real token and a random `TELEGRAM_WEBHOOK_SECRET`, deploy the
function as described in `docs/build/step-10-deploy.md`, then register its URL:

```bash
uv run python -m scripts.register_webhook https://<function-id>.lambda-url.<region>.on.aws/
```

## AI Use Declaration

I deliberately built this project with very little AI-generated code. I made the product, architecture,
prompt, and evaluation decisions and wrote most of the implementation myself. I used AI as a learning and
review assistant: to explain unfamiliar concepts, challenge design choices, review code, suggest debugging
directions, and occasionally help with small, bounded pieces of code.

Through this project I learned how to define measurable LLM behavior, create and label evaluation data,
trace failures across an agent workflow, design LLM-as-judge checks, compare them with human judgments, and
use evaluation evidence rather than intuition to decide whether a change is an improvement.

## Documentation

- `docs/design/` — the full system design, phase by phase, with decision records (ADRs) explaining *why* each
  choice was made and what would trigger revisiting it.
- `PLAN.md` — implementation progress, step by step.
- `docs/build/` — a detailed how-to for each build step, written as the step is reached.

## Status

Built end to end and deployed. Ongoing work is refinement: tuning prompts and thresholds against the eval
harness as real usage surfaces new cases.
