# Data Quality Investigator: An AI Assistant for Investigating Data Quality

## Reproduce the evaluation

Run `python eval.py` from the repository root with Python 3.12. This rebuilds the
four-level tables for Claude Sonnet 5.5 (Snowflake Cortex) and Qwen 3.5 4B
(local Ollama) from separate JSONL files using only the standard library.
See [protocol and scoring limits](evaluation/PROTOCOL.md). For a single model,
use `python eval.py --out evaluation/published` or `python eval.py --out evaluation/qwen`.

### Live run on a disposable local PostgreSQL instance

Use a fresh local cluster with pgvector installed. Never point these commands
at a working database. The example uses port 55382. Use `uv sync --locked`
and activate the virtual environment, or install `python -m pip install -r requirements.txt`
in a clean Python 3.12 environment. The export comes from `uv.lock`.
Copy `.env.example` to a private `.env`. Set DB_HOST=127.0.0.1, DB_PORT=55382,
DB_NAME=dq_eval, the local DB_USER and DB_PASSWORD, EVAL_DATABASE=dq_eval,
EVAL_PROVIDER=Claude and the Snowflake account, PAT and warehouse as needed.
Use a local Ollama server and allow the tokenizer and reranker to download on first use.

```bash
ollama pull qwen3-embedding:0.6b
createdb -h 127.0.0.1 -p 55382 -U postgres dq_eval
psql -X -h 127.0.0.1 -p 55382 -U postgres -d dq_eval -v ON_ERROR_STOP=1 -f data_quality_demo/01_schema.sql
psql -X -h 127.0.0.1 -p 55382 -U postgres -d dq_eval -v ON_ERROR_STOP=1 -f data_quality_demo/01_seed.sql
psql -X -h 127.0.0.1 -p 55382 -U postgres -d dq_eval -v ON_ERROR_STOP=1 -f postgresql/dbvector_schema.sql
psql -X -h 127.0.0.1 -p 55382 -U postgres -d dq_eval -v ON_ERROR_STOP=1 -f postgresql/validation_rules_schema.sql
python -m scripts.index
python eval.py --live --smoke --out runs/smoke
python eval.py --live --workers 4 --out runs/full
python eval.py --out runs/full
```

For the local run use the same database and index. Set EVAL_PROVIDER=Ollama,
LLM_MODEL=qwen3.5:4b and OLLAMA_URL=http://127.0.0.1:11434 in the private
.env instead of configuring Snowflake. Run these commands in the same environment.

~~~bash
ollama pull qwen3.5:4b
python eval.py --live --workers 1 --out runs/local
python eval.py --out runs/local
~~~

Use a new output directory each time. Cloud calls incur charges and transmit
fictional questions, excerpts and filtered evidence. The smoke run covers eight
requests and cannot measure pass^3. The full run covers 200 requests, some
requiring several model calls. The script checks the supplied dataset and
Markdown before generation. The test user needs CREATE permission in dq_eval.
The `uv run python` prefix also works in place of `python`.

## Description

Data Quality Investigator is a local Streamlit application that helps users
investigate data quality in a PostgreSQL database. It supports Qwen through Ollama, GPT-6 Luna through OpenAI, and Claude Sonnet 5.5,
Kimi K3.1 Pro and Gemini 4 Hydrogen through Snowflake. It retrieves business rules and data definitions from uploaded Markdown documents.

Currently implemented: database schema inspection, table profiling, 23 predefined
business-rule checks, user-approved validation rules and document retrieval.
Planned: on-demand documentation retrieval as an agent tool and snapshot comparison.

RAG evaluation records retrieved passages, Recall@k, generated answers,
token usage, and latency.

## Install the prerequisites

Our project uses uv to manage Python dependencies and Ollama to run two models locally. `qwen3.5:4b` generates answers, and `qwen3-embedding:0.6b` converts questions and document passages into vectors for retrieval.

### 1. Install uv and ollama

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Ollama for Windows](https://ollama.com/download/windows). Launch Ollama, open a new Git Bash terminal, and check that both commands are available:

```bash
uv --version
ollama --version
```

### 2. Set up the Python environment

From the root of the cloned repository, run:
```bash
uv sync --locked
```

This creates the `.venv` environment and installs the dependency versions recorded in `uv.lock`. To run Python inside this environment, use `uv run`:

```bash
uv run python --version
```

### 3. Download the models

```bash
ollama pull qwen3.5:4b
ollama pull qwen3-embedding:0.6b
```

### 4. PostgreSQL and pgvector

We use PostgreSQL with the pgvector extension to store chunks, their sources, and their embeddings.

1. Install [PostgreSQL](https://www.postgresql.org/download/).
2. Install pgvector by following the [official installation instructions](https://github.com/pgvector/pgvector#installation).
3. Make sure `psql` is available in your terminal. 

From the repository root, run:

```bash
psql -h 127.0.0.1 -p 5433 -U postgres -d postgres -c "CREATE DATABASE genai_project;"
psql -h 127.0.0.1 -p 5433 -U postgres -d genai_project -1 -f postgresql/dbvector_schema.sql
```

### 5. PostgreSQL test database

Create the demo database, then load its schema and sample data:

```bash
psql -h 127.0.0.1 -p 5433 -U postgres -d postgres -c "CREATE DATABASE data_quality_demo;"
psql -h 127.0.0.1 -p 5433 -U postgres -d data_quality_demo -v ON_ERROR_STOP=1 -f data_quality_demo/01_schema.sql
psql -h 127.0.0.1 -p 5433 -U postgres -d data_quality_demo -v ON_ERROR_STOP=1 -f data_quality_demo/01_seed.sql
```

Both scripts manage their own transaction (`BEGIN`/`COMMIT`), so do not add `-1`:
it only produces "transaction already in progress" warnings.

It's a fictive database to test the agent. The sample data contains intentional anomalies for testing the agent.

### 6. Configure the environment

For a new installation, copy the example configuration (do not overwrite an existing `.env`):

```bash
cp .env.example .env
```

Update `.env` with your vector database connection details and Ollama settings.
The vector database is `genai_project`; the business database connection is
configured separately in Streamlit.

The example PostgreSQL port is **5433**; adapt it to your machine. `commerce_demo` is a schema inside the business database `data_quality_demo`, not the database name. Use your own passwords and provider access; never commit `.env`.

## Project structure

```text
app.py                     Streamlit interface
agents/agent.py            Agent loop and PostgreSQL tool execution
agents/adapters.py         Provider transports and response conversion
backend/tools/             Investigation tools
backend/rag.py             Document retrieval, reranking, and answer generation
backend/db.py              Vector database operations
backend/business_db.py     Business database connection
scripts/index.py           Markdown document ingestion
scripts/eval.py            RAG evaluation
postgresql/                Vector database schema
data_quality_demo/         Demo schema, sample data, and business documentation
```

## Run the streamlit app

```bash
uv run streamlit run app.py
```

### Choose a model

Use the model and level controls in the Streamlit sidebar. Level 0 uses only
the question, level 1 adds dense retrieval, level 2 adds tools and level 3
(default) adds reranking. Uploading files still indexes them independently
of the selected answer level. Expand the last trace to download session JSONL.
For the evaluation fixture connect to dq_eval and ask
`Inspecte commerce_demo, profile orders puis contrôle DQ-P02.`

| Menu label | Model identifier |
| --- | --- |
| Qwen 3.5 4B | `qwen3.5:4b` (`LLM_MODEL`) |
| GPT-6 Luna | `gpt-6-luna` (`OPENAI_MODEL`) |
| Claude Sonnet 5.5 | `claude-sonnet-5-5` |
| Kimi K3.1 Pro | `kimi-k3.1-pro` |
| Gemini 4 Hydrogen | `gemini-4-hydrogen` |

At levels 2 and 3, all five choices use the same investigation workflow in `agents/agent.py`.
The selected model proposes a JSON plan for a documentary answer, schema
inspection, table profiling or a combined audit. Python strictly validates the action and scope,
resolves requested tables against actual PostgreSQL metadata, then runs the
existing aggregate tools. The model receives the retrieved documentation,
current schema/profile evidence and collection limits to write its answer.
This workflow uses ordinary text generation for every model, independently of
provider-specific native function calling.

Local Qwen embeddings through Ollama and a CPU sentence-transformers reranker (`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`) retrieve passages at level 3. Levels 1 and 2 use dense search alone. The reranker does not use Ollama; its first use may download model weights.
History remains available when switching models. Quality of plan selection and
answer wording may vary between models; valid equivalent plans collect the same
categories of evidence. Invalid plans request clarification and execute no
profiling. Missing or ambiguous tables require a qualified name. Database errors
are displayed without connection details.

Inspection is limited to 100 tables and 100 columns per table, with explicit
truncation handling. Requests target named tables and/or a schema where supplied.
At most 8 tables are profiled per question. Each table has a 30-second SQL budget,
with at most 10 seconds per statement and a 3-second lock timeout. Excessively
broad requests ask the user to narrow the scope. Profiles include aggregate row,
NULL and repeated-value counts; row contents are never fetched by these tools.
All five models use these same limits. Generated SQL is never executed.

For a combined request, the `audit` plan inspects the named schema and profiles
only its explicitly selected tables. For example,
`{"action":"audit","schema":"commerce_demo","tables":["orders"]}` preserves
the schema inventory while limiting aggregates to `orders`. Retrieved business
rules accompany these SQL facts. Column semantics must be supported by metadata
and documentation; unavailable facts or rules must be identified as such.

SQL completion serialization is decoded in the adapter before plan parsing.
The planner accepts a complete JSON object, a single Markdown JSON block,
a JSON-encoded string, or a single `plan` envelope. It rejects duplicate keys,
extra fields, multiple objects and surrounding prose. Supported SQL response
wrappers contain one text response; ambiguous wrappers are rejected.

A successful question normally uses two generation calls (plan, then answer).
An invalid plan gets at most one correction attempt when `max_steps >= 3`.
No PostgreSQL operation runs until a plan passes validation.
`max_steps=1` returns collected evidence without a synthesis call; higher values
allow synthesis and, from three calls, the bounded correction attempt. If synthesis fails, verified measurements and the
execution trace remain visible. Inspected schema metadata is displayed alongside verified profiles. The application adds measured counts independently of the
model's wording. Current profiling still excludes empty strings, email format
checks and business rules spanning multiple tables.

To use `gpt-6-luna`, add these values to your local `.env`:

```dotenv
OPENAI_API_KEY=<your_api_key>
OPENAI_MODEL=gpt-6-luna
```

The OpenAI SDK is included in `uv sync --locked`. Model access and API quota
must be available for your key. OpenAI receives previous user questions,
retrieved document passages and tool results. The chat history is shared when
switching providers. Business connection credentials stay in Python.

Ollama must still run for `qwen3-embedding:0.6b` when OpenAI generates answers.
The standalone RAG evaluation continues to use `LLM_MODEL` through Ollama.

Each agent reply includes **Outils exécutés**, listing inspection and the
qualified tables whose profiling was attempted, or **Aucun pour cette question.**
An entry records an execution attempt after connection setup, which may
subsequently fail. **Mesures vérifiées** contains counts rendered by Python,
and **Limites de collecte** records partial failures. Documentary retrieval is
shown separately in the existing **Passages consultés** expander.

### Configure Snowflake

Add `SNOWFLAKE_ACCOUNT` and your own `SNOWFLAKE_PAT` to your local `.env`.
Use your own account identifier and authorized resources.
Use the identifier without `https://` or `.snowflakecomputing.com`.
The PAT is a Snowflake programmatic access token. `OPENAI_API_KEY` is used
exclusively for direct OpenAI requests. Missing credentials produce an explicit
error, with no switch to another provider.

```dotenv
SNOWFLAKE_ACCOUNT=<organization-account>
SNOWFLAKE_PAT=<your_programmatic_access_token>
SNOWFLAKE_CLAUDE_MODEL=claude-sonnet-5-5
SNOWFLAKE_KIMI_MODEL=kimi-k3.1-pro
SNOWFLAKE_GEMINI_MODEL=gemini-4-hydrogen
```

Kimi uses `/api/v2/cortex/v1/chat/completions` for the common planner
and synthesis stages.
Requests authenticate with the Snowflake PAT. Existing account permissions,
model availability and regional access determine whether these calls succeed.
The implementation performs no grants or account configuration changes.
[Snowflake Cortex REST API](https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-rest-api)

Claude Sonnet 5.5 and Gemini 4 Hydrogen use the Snowflake SQL API at `/api/v2/statements` to execute the fixed
statement `SELECT AI_COMPLETE(?, ?) AS RESPONSE`. Model and conversation text
are bind parameters. Pending statements are polled by their handle without
resubmitting the query. The server statement timeout is 120 seconds.
[SQL API requests](https://docs.snowflake.com/en/developer-guide/sql-api/submitting-requests),
[SQL API responses](https://docs.snowflake.com/en/developer-guide/sql-api/handling-responses),
[AI_COMPLETE](https://docs.snowflake.com/en/sql-reference/functions/ai_complete-single-string)

If the Snowflake user's default SQL context is insufficient, set
`SNOWFLAKE_SQL_WAREHOUSE`, `SNOWFLAKE_SQL_DATABASE`, `SNOWFLAKE_SQL_SCHEMA`
and/or `SNOWFLAKE_SQL_ROLE` to existing authorized objects. Preserve their exact
case. Blank values use the account user's defaults. If no default warehouse
is configured, supply an existing authorized warehouse through
`SNOWFLAKE_SQL_WAREHOUSE`. SQL request errors include this configuration hint. PostgreSQL business settings
are configured separately in Streamlit.

Cloud choices send previous user questions and retrieved passages to the selected
provider, including the current aggregate tool results for data questions. Business database credentials stay
in the Python tool wrappers. Provider errors shown in the UI omit remote response
bodies and tokens. API calls can incur charges when you run the application.

The model identifiers were checked against Snowflake documentation on
9 December 2026. Kimi K3.1 Pro and Gemini 4 Hydrogen are listed in Public Preview.
An isolated real Claude SQL AI_COMPLETE test succeeded on the developer account (reported separately from this offline review). The Claude Messages REST endpoint returned 403 on that account; this does not establish a restriction on other accounts. Kimi REST access and Gemini generation remain unverified. No new provider or database calls were made for this documentation review.
[Model availability](https://docs.snowflake.com/en/user-guide/snowflake-cortex/aisql-regional-availability)

### Business-rule checks

`backend/tools/quality_checks.py` implements the executable rules of
`data_quality_demo/01_doc_metier.md` (DQ-C01 to DQ-C06, DQ-PR01/02, DQ-O01 to
DQ-O06, DQ-L01, DQ-M01, DQ-P01 to DQ-P03, DQ-R01 to DQ-R04) as fixed SQL
queries on `commerce_demo`. Each result contains the rule id, severity, table,
checked count, failure count, not-evaluable count (for example amounts in a
non-EUR currency for DQ-P02), up to 10 failing keys with the observed value,
and a status `pass`, `fail`, `not_evaluable` or `error`. PostgreSQL returns
only these aggregates, never full tables. Limits: 10 s per rule, 3 s lock
timeout, 30 s per question.

The agent plan has a `check` action: `{"action":"check","schema":"commerce_demo",
"tables":["customers"],"rules":["DQ-C01"]}`. Python rejects unknown rule ids
before any SQL; without `rules`, it runs the rules of the targeted tables.
An `audit` may add `"rules"` to combine profiling and checks. Results appear
under **Contrôles métier vérifiés**, rendered by Python.

Dates are compared with the audit reference instant (CAD-01): by default
31 October 2026 23:59:59 UTC, adjustable in the sidebar (end of the chosen day).

### Approved validation rules

A model can only propose a rule (`propose_rule` action) from four templates:
`allowed_values`, `not_blank`, `regex_format`, `unique_normalized`. Python checks
the table and column against inspected metadata and previews the rule on the
current data (read-only). Streamlit then shows the proposal with **Approuver et
enregistrer** / **Refuser**. Only the approval button saves it, with an approval
bound to the exact proposal; refusing, asking another question or changing the
proposal saves nothing. Approved rules get an id `USR-001`… and are stored in
`genai_project.validation_rules` (created automatically,
`postgresql/validation_rules_schema.sql`), scoped to the business database
(host, port, name; no credentials). They are listed in the sidebar and can be
executed by `check` like the predefined rules. No model-written SQL is stored
or executed.

Cloud requests omit previous assistant answers because they may contain raw
local evidence. They also omit stored rule descriptions, proposal parameters
and custom rule sample values. Malformed email observations are redacted.
Email addresses in questions, passages and built-in email checks are masked (`c***@example.com`) before being sent. The local Qwen model and the
interface keep the full values. This does not anonymize arbitrary free text.
Use only questions and documents permitted for the selected provider.

A pending rule requires a successful preview and expires on reconnection.
On first use, the application upgrades the generated rule ID expression in
its own database. Existing identifiers are preserved, including legacy IDs
affected by truncation. New IDs have at least three digits. Run the schema
script as the table owner during a maintenance window for large tables.
On PostgreSQL 12–16 the generated column is recreated in a transaction.
Dependent views or foreign keys must be handled by the owner before upgrading.

### Run offline provider tests

```bash
uv run python -m unittest discover -s tests -p test_providers.py -v
```

Mocks cover equal evidence across the five adapters, validated plans, schema
inspection, profile limits and metrics, missing/ambiguous tables, SQL errors,
synthesis failures, Claude/Gemini bound parameters and polling, credential separation
and safe errors. Format regressions cover SQL serialization, Markdown wrappers,
strict validation and the bounded correction attempt. Streamlit AppTest exercises the five choices through `app.py`
with data, documentation, schema, ambiguous-table and unavailable-database
questions, plus a combined schema/orders/documentation audit, and checks that
the same facts and tools are present. Retrieval,
databases and inference are mocked, `.env` loading is disabled, and external
sockets are blocked during these tests. These tests establish application parity;
they do not measure real model quality, latency or account availability.

Offline validation on 9 December 2026: **18 tests passed**, including simulated Streamlit workflows for all five models. This is separate from the isolated real Claude test.

Checks, approved rules and the approval interface have their own tests:

```bash
uv run python -B -m unittest discover -s tests -p "test_*.py" -v
```

Offline, 39 tests run and 7 PostgreSQL tests are skipped. To run those 7
against a real server (they create and drop temporary databases), set
`DQ_TEST_ADMIN_DSN` to an account allowed to create databases:

```bash
DQ_TEST_ADMIN_DSN="host=127.0.0.1 port=5433 user=postgres dbname=postgres" \
  uv run python -B -m unittest discover -s tests -p "test_*.py"
```

They check that every rule finds exactly the anomalies injected by `01_seed.sql`,
that the same seed without its anomaly block has zero violation, and that a rule
is saved only after approval.

### Upload the business documentation

After setting up the databases, use the tracked [Business Documentation](data_quality_demo/01_doc_metier.md). You can index it through the CLI below or attach it in the chat.
For reproducible source references in the evaluation dataset, index the tracked Markdown from the repository root before uploading another copy:

```bash
uv run python -m scripts.index
```

The CLI reads `data_quality_demo/01_doc_metier.md` and keeps sources such as
`data_quality_demo/01_doc_metier.md#CAD-01`. Expect a chunk count and an indexed/already-indexed message; the count depends on tokenizer settings. A chat upload uses a content-hash source, so it may not match the evaluation's exact source annotations. The seed script expects empty tables; do not rerun it as an update.

The document provides the data dictionary and business rules that the agent uses through RAG to investigate data quality.

### Connect the business database

In Streamlit, open **Connexion à la base métier**, enter the PostgreSQL
host, port, database name, username and password, then click
**Enregistrer et tester**.

Validated parameters are stored in the current Streamlit session. They are
not sent to the LLM or written to disk. A new browser session requires a new
connection setup. The investigation connection uses read-only transactions.
This business connection is separate from the vector database configured
in `.env`. Future investigation tools can use
`business_db_connection(st.session_state["business_db_config"])`.

### Legacy RAG-only evaluation

```bash
uv run python -m scripts.eval
```

This script runs the questions from `tests/rag/test.jsonl` against the
indexed documents. It saves a timestamped results file in `tests/rag/`:

```text
resultats-YYYYMMDD-HHMMSS-ffffff.jsonl
```

For now, there is 25 questions about the business documentation, with 5 required abstentions. 
Each record contains the question, expected answer, generated answer,
retrieved passages, token/query, recall@k or latency. 
We can also deduce accuracy, by comparing the expected answer with the generated answer.




## Session state and troubleshooting

Chat history and business connection settings live only in the current Streamlit session; they are not saved as a persistent conversation. Switching models keeps the same history. Documents and chunks persist in the RAG database and are not isolated by session or business database. Retrieval runs at levels 1 to 3, so Ollama embeddings and the vector database remain dependencies even for SQL questions. `search_documentation` is a proposed future tool, not an implemented agent operation.

A reported issue remains **unreproduced and unresolved**: a schema visible in psql was not visible in the Streamlit session. Re-enter and test the business connection in that session; check its displayed database/user and compare host, port, database and user with psql. Using the same connection in psql, inspect:

```sql
SELECT current_database(), current_user, inet_server_addr(), inet_server_port();
SELECT table_schema, table_name FROM information_schema.tables
WHERE table_schema = 'commerce_demo' ORDER BY table_name;
SELECT has_schema_privilege(current_user, 'commerce_demo', 'USAGE');
SELECT has_table_privilege(current_user, 'commerce_demo.orders', 'SELECT');
```

Use exact schema/table names (including case), check privileges with the database administrator, and distinguish an inaccessible table from a data-quality failure. No automatic grants are performed.

See [REPRISE_PROJET.md](REPRISE_PROJET.md) for the current handover, validation limits and proposed next work.
