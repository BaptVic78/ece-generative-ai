# Data Quality Investigator: An AI Assistant for investigate data quality

## Description

The current version is a Streamlit local data quality agent that inspect de data quality of a PostgreSQL fictive databse, using a RAG on the dictionnary of data and business rules.
Tools : inspect schema, profile tables, run quality checks, compare snapshots, and save validation rules.
Evaluation records retrieved passages, Recall@k, generated answers, token usage, and latency.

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

## Run the streamlit app

```bash
uv run streamlit run app.py
```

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
resultats-rag-YYYYMMDD-HHMMSS-ffffff.jsonl
```

For now, there is 25 questions about the business documentation, with 5 required abstentions. 
Each record contains the question, expected answer, generated answer,
retrieved passages, token/query, recall@k or latency. 
We can also deduce accuracy, by comparing the expected answer with the generated answer.



