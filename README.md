# Data Quality Investigator

Veuillez retrouver le rapport et la vidéo finale dans le dossier [`livrables/`](livrables/).

A Streamlit assistant for investigating data quality in a fictional PostgreSQL shop, Atelier Nord. It retrieves documented business rules, inspects tables, and runs 23 predefined business checks. New validation rules require approval.

## Reproduce the published results

From the repository root with Python 3.12:

```bash
python eval.py
```

This rebuilds the four-level tables for Claude Sonnet 5.5 (Snowflake Cortex) and Qwen 3.5 4B (local Ollama) from the committed results. No dependencies, API keys, database or model downloads are required for this command.

See the [protocol and results](evaluation/PROTOCOL.md), [test cases](tests.jsonl), and raw responses and traces for [Claude](evaluation/published) and [Qwen](evaluation/qwen). To select one model's results, pass `--out evaluation/published` or `--out evaluation/qwen`.

## Run the Streamlit demo

1. Install Python 3.12, [uv](https://docs.astral.sh/uv/getting-started/installation/), [Ollama](https://ollama.com/download), and [PostgreSQL](https://www.postgresql.org/download/) with [pgvector](https://github.com/pgvector/pgvector#installation). Start Ollama and PostgreSQL. Make sure `psql` is available in your terminal.
2. Install the pinned dependencies and pull the local models:

   ```bash
   uv sync --locked
   ollama pull qwen3.5:4b
   ollama pull qwen3-embedding:0.6b
   ```

   Alternatively, in a clean Python 3.12 environment, run `python -m pip install -r requirements.txt`.

3. Create two fresh databases. Run from the repository root and adapt the example port `5433` and user `postgres` as needed. Do not rerun the seed on populated tables.

   ```bash
   psql -h 127.0.0.1 -p 5433 -U postgres -d postgres -c "CREATE DATABASE genai_project;"
   psql -h 127.0.0.1 -p 5433 -U postgres -d genai_project -1 -f postgresql/dbvector_schema.sql
   psql -h 127.0.0.1 -p 5433 -U postgres -d postgres -c "CREATE DATABASE data_quality_demo;"
   psql -h 127.0.0.1 -p 5433 -U postgres -d data_quality_demo -v ON_ERROR_STOP=1 -f data_quality_demo/01_schema.sql
   psql -h 127.0.0.1 -p 5433 -U postgres -d data_quality_demo -v ON_ERROR_STOP=1 -f data_quality_demo/01_seed.sql
   ```

4. Copy [`.env.example`](.env.example) to `.env` if it does not exist. Set `DB_HOST`, `DB_PORT`, `DB_NAME=genai_project`, `DB_USER` and `DB_PASSWORD`. Never commit `.env`. Index the tracked Markdown to keep the same source references as the evaluation, then start the app:

   ```bash
   uv run python -m scripts.index
   uv run streamlit run app.py
   ```

5. In **Connexion à la base métier**, enter the host, port, user, password and database **`data_quality_demo`**, then click **Enregistrer et tester**. `commerce_demo` is the schema, not the database. If the schema is missing, verify that the connection matches the one used to load the demo and that the user has read access.

### Model access

| Model | Setup |
| --- | --- |
| Qwen 3.5 4B | Local Ollama, no API key |
| GPT-6 Luna | Set `OPENAI_API_KEY` and `OPENAI_MODEL=gpt-6-luna` in `.env` |
| Claude Sonnet 5.5, Gemini 4 Hydrogen, Kimi K3.1 Pro | Snowflake Cortex only in this app. For access, contact [Victor Rouleau](mailto:victor.rouleau@edu.ece.fr). |

For Cortex, set `SNOWFLAKE_ACCOUNT` (organization-account, without URL or domain suffix) and an authorized `SNOWFLAKE_PAT` in your private `.env`. Add `SNOWFLAKE_SQL_WAREHOUSE` for Claude or Gemini if the account has no usable default; see `.env.example` for model IDs and other optional SQL settings. Access depends on the account and region. Only Claude and Qwen were benchmarked.

Ollama embeddings are required for levels 1–3 even with a cloud model. Cloud calls may incur charges and send questions, retrieved passages and filtered tool evidence to the selected provider. Use only data permitted for that provider.

### Quick demo

- **L0**: model alone. **L1**: documentation retrieval. **L2**: retrieval and database tools. **L3**: L2 plus reranking (default).
- At **L1**, ask: `Quels codes pays sont autorisés pour les clients d’Atelier Nord ?` Open **Passages consultés** to see the source.
- To test abstention at **L1**, ask: `Combien de visites la boutique a-t-elle reçues le 12 juin 2025 ?` The documentation has no traffic figures.
- At **L2**, ask: `Inspecte le schéma commerce_demo puis vérifie si les commandes payées ou expédiées sont entièrement encaissées.` Check **Contrôles métier vérifiés** and the execution trace. The demo has three DQ-P02 violations (orders 12, 13 and 14).
- To test approval, ask: `Inspecte commerce_demo.customers puis propose une règle not_blank sur email et montre l’aperçu.` **Approuver et enregistrer** saves the rule in the app registry; **Refuser** saves nothing. Neither modifies business records.

## Run the evaluation live (optional)

This is separate from the offline reproduction above. Use a disposable local PostgreSQL instance with pgvector, never a working database. The example uses port `55382`. Install dependencies as above and activate the environment or use `uv run python` in place of `python`. In your private `.env`, set `DB_HOST=127.0.0.1`, `DB_PORT=55382`, `DB_NAME=dq_eval`, local `DB_USER` and `DB_PASSWORD`, and `EVAL_DATABASE=dq_eval`. For Claude, set `EVAL_PROVIDER=Claude` and configure Cortex access as above.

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

For Qwen, reuse the same database and index. Set `EVAL_PROVIDER=Ollama`,
`LLM_MODEL=qwen3.5:4b` and `OLLAMA_URL=http://127.0.0.1:11434`, then run:

```bash
ollama pull qwen3.5:4b
python eval.py --live --workers 1 --out runs/local
python eval.py --out runs/local
```

Use a new output directory for each run. The smoke run sends 8 requests; the full run sends 200 per model. Cortex calls can incur charges. The database user needs `CREATE` permission on `dq_eval`. The first run may download tokenizer and reranker weights.

## Run the automated tests

```bash
uv run python -B -m unittest discover -s tests -p "test_*.py" -v
```

To include PostgreSQL integration tests, set `DQ_TEST_ADMIN_DSN` to a **local test** server connection with permission to create temporary databases. See [the handover notes](REPRISE_PROJET.md) for implementation details.
