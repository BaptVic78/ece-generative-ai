# Data Quality Investigator: An AI Assistant for Investigating Data Quality

## Description

Data Quality Investigator is a local Streamlit application that helps users
investigate data quality in a PostgreSQL database. It supports Qwen through Ollama and OpenAI through the Responses API, including
`gpt-6-luna`, and retrieves business rules and data definitions from uploaded Markdown documents.

Currently implemented: database schema inspection, table profiling and document retrieval.
Planned tools: quality checks, snapshot comparison, and
saving validation rules.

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
psql -h 127.0.0.1 -p 5433 -U postgres -d data_quality_demo -1 -f data_quality_demo/01_schema.sql
psql -h 127.0.0.1 -p 5433 -U postgres -d data_quality_demo -1 -f data_quality_demo/01_seed.sql
```

It's a fictive database to test the agent. The sample data contains intentional anomalies for testing the agent.

### 6. Configure the environment

Copy the example configuration:

```bash
cp .env.example .env
```

Update `.env` with your vector database connection details and Ollama settings.
The vector database is `genai_project`; the business database connection is
configured separately in Streamlit.

## Project structure

app.py                     Streamlit interface
agents/agent.py            Agent loop and tool execution
backend/tools/             Investigation tools
backend/rag.py             Document retrieval, reranking, and answer generation
backend/db.py              Vector database operations
backend/business_db.py     Business database connection
scripts/index.py           Markdown document ingestion
scripts/eval.py            RAG evaluation
postgresql/                Vector database schema
data_quality_demo/         Demo schema, sample data, and business documentation

## Run the streamlit app

```bash
uv run streamlit run app.py
```

### Choose Ollama or OpenAI

Select **Ollama** or **OpenAI** in the Streamlit sidebar. Both providers can
inspect the business schema and profile tables through the agent tool loop.
To use `gpt-6-luna`, add these values to your local `.env`:

```dotenv
OPENAI_API_KEY=<your_api_key>
OPENAI_MODEL=gpt-6-luna
```

The OpenAI SDK is included in `uv sync --locked`. Model access and API quota
must be available for your key. OpenAI receives the conversation history,
retrieved document passages and tool results. The chat history is shared when
switching providers. Business connection credentials stay in Python.

Ollama must still run for `qwen3-embedding:0.6b` when OpenAI generates answers.
The standalone RAG evaluation continues to use `LLM_MODEL` through Ollama.

Each agent reply includes **Outils exécutés**, listing unique tool names for
that question, or **Aucun pour cette question.** An entry records an execution
attempt after connection setup, which may subsequently fail. It does not include
tool arguments, individual tables or execution durations.

### Upload the business documentation

After setting up the PostgreSQL test database, configure its connection in Streamlit and attach [Business Documentation](data_quality_demo/01_doc_metier.md) in the chat.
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

### Evaluate the RAG

```bash
uv run scripts/eval.py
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



