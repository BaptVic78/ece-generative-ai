"""Live benchmark. Only the disposable, local dq_eval fixture may be used."""
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter
from threading import Lock

from dotenv import load_dotenv
from psycopg import sql

load_dotenv()
from agents.agent import run_agent
from agents.telemetry import recording, step, total_tokens
from backend import validation_rules as rules
from backend.db import db_connection
from backend.rag import retrieve_passages
from scripts.index import get_markdown_chunks

RANK_LOCK = Lock()
FIXTURE = {
    "customers": "9d34a83f193d8d142e3f7c1ec8561901",
    "order_items": "11a291570e5c2dfb9434fd971de32089",
    "orders": "c2fd685a50081cfc38df33392a1cf94b",
    "payments": "b23fcf670798a5f0cd1d88f67dd18426",
    "products": "7f6377cb52502a8d3793b0ebe6e024dd",
    "refunds": "5b5ea456f81efd9de0dc4b9f2d7c6314",
}


def preflight():
    if os.getenv("EVAL_DATABASE") != "dq_eval" or os.getenv("DB_HOST") not in ("localhost", "127.0.0.1"):
        raise ValueError("Set EVAL_DATABASE=dq_eval and use a local disposable cluster")
    if os.getenv("EVAL_PROVIDER") not in {"Claude", "Ollama"}:
        raise ValueError("Set EVAL_PROVIDER=Claude or Ollama")
    os.environ["DB_NAME"] = "dq_eval"
    with db_connection() as db:
        db.execute("SET LOCAL TIME ZONE 'UTC'")
        docs = db.execute("SELECT content FROM documents").fetchall()
        expected = Path("data_quality_demo/01_doc_metier.md").read_text(encoding="utf8")
        if len(docs) != 1 or docs[0][0].replace("\r\n", "\n") != expected:
            raise ValueError("Index only the supplied Markdown using python -m scripts.index")
        chunks = get_markdown_chunks(docs[0][0], "data_quality_demo/01_doc_metier.md")
        actual = db.execute("SELECT source, text FROM chunks").fetchall()
        if sorted(actual) != sorted((c["url"], c["text"]) for c in chunks):
            raise ValueError("Unexpected corpus or extra passages")
        for table, digest in FIXTURE.items():
            query = sql.SQL("""SELECT md5(string_agg(row_to_json(t)::text, ''
                ORDER BY row_to_json(t)::text COLLATE "C")) FROM commerce_demo.{} t""")
            if db.execute(query.format(sql.Identifier(table))).fetchone()[0] != digest:
                raise ValueError("Unexpected demo contents: " + table)


def observations(evidence):
    results = (evidence.get("checks") or {}).get("results", [])
    proposal = evidence.get("rule_proposal")
    if proposal:
        results = results + [proposal["preview"]]
    return {r["rule_id"]: {
        "failed": [x["entity_id"] for x in r.get("sample_failures", [])],
        "count": r.get("failed_count"), "ne": r.get("sample_not_evaluable", []),
        "ne_count": r.get("not_evaluable_count"), "status": r["status"],
    } for r in results}


def execute(case, level, db, row):
    question = case["question"]
    passages = []
    if level:
        with step("retrieve", k=5, rerank=level == 3):
            with RANK_LOCK:
                passages = retrieve_passages(db, question, reranking=level == 3)
        row["sources"] = [p["url"] for p in passages]
        row["passages"] = [p["text"] for p in passages]
    pending = []
    evidence = {}
    kwargs = dict(connection=db, provider=row["provider"], level=level, measure=True,
                  on_rule_proposal=pending.append, on_evidence=evidence.update)
    row["answer"] = run_agent(question=question, passages=passages, **kwargs)
    row["checks"] = observations(evidence)
    if not case.get("decision") or level < 2:
        return
    # Separate transaction, private schema and unconditional rollback. No app consent is granted.
    with db_connection() as store:
        try:
            store.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(f"eval_{store.info.backend_pid}")))
            store.execute(sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(f"eval_{store.info.backend_pid}")))
            rules.ensure_rules_schema(store)
            row["before"] = len(rules.list_validation_rules(store, "fixture"))
            if pending:
                proposal = pending[0]
                row["proposal"] = {k: proposal[k] for k in ("table", "column", "template", "params")}
                with step("scripted_decision", decision=case["decision"]):
                    if (case["decision"] == "approve" and proposal["template"] == "not_blank"
                            and proposal["column"] == "email" and proposal["table"] == "customers"):
                        rid = rules.save_validation_rule(store, proposal, rules.approve(proposal), "fixture")
                        row["saved_id"] = rid
            saved = rules.list_validation_rules(store, "fixture")
            row["after"] = len(saved)
            if saved:
                evidence.clear()
                row["followup"] = run_agent(question=f"Exécute le contrôle {rid} sur commerce_demo.customers.",
                                            saved_rules=saved, **kwargs)
                row["verification"] = observations(evidence)
        finally:
            store.rollback()


def trial(job):
    case, level, attempt = job
    start = perf_counter()
    row = dict(id=case["id"], level=level, attempt=attempt,
               provider=os.environ["EVAL_PROVIDER"], sources=[], answer="")
    with recording() as steps:
        try:
            with db_connection() as db:
                db.execute("SET TRANSACTION READ ONLY")
                execute(case, level, db, row)
        except Exception as exc:
            row["error"] = type(exc).__name__
    row.update(seconds=round(perf_counter() - start, 3), tokens=total_tokens(steps), trace=steps)
    return row


def run(jobs, workers):
    preflight()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        yield from pool.map(trial, jobs)
