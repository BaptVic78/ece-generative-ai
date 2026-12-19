import json
import sys
from datetime import date, datetime, time, timezone
from pathlib import Path
from time import perf_counter

import psycopg
import requests
import streamlit as st
from ollama import ResponseError
from openai import OpenAIError

# Réutiliser les modules existants du projet.
sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))
from backend.db import db_connection
from backend.business_db import business_db_connection
from scripts.index import index_markdown
from backend.rag import retrieve_passages
from agents.telemetry import recording, step, total_tokens
from agents.agent import run_agent
from agents.adapters import PROVIDERS, ProviderError
from backend import validation_rules as rules_store


def display_message(message):
    with st.chat_message(message["role"]):
        for filename in message.get("files", []):
            st.caption(f"📄 {filename}")
        if message["content"]:
            st.markdown(message["content"])


def display_database_settings():
    saved = st.session_state.get("business_db_config", {})

    with st.popover("Connexion à la base métier"):
        st.caption("Les paramètres sont conservés pour cette session.")
        with st.form("business_database"):
            host = st.text_input(
                "Hôte", value=saved.get("host", "127.0.0.1"),
                key="business_host",
            )
            port = st.number_input(
                "Port", min_value=1, max_value=65535,
                value=saved.get("port", 5433), step=1,
                key="business_port",
            )
            database = st.text_input(
                "Nom de la base", value=saved.get("dbname", ""),
                key="business_database_name",
            )
            user = st.text_input(
                "Utilisateur", value=saved.get("user", ""),
                key="business_user",
            )
            password = st.text_input(
                "Mot de passe", type="password",
                value=saved.get("password", ""), key="business_password",
            )
            submitted = st.form_submit_button("Enregistrer et tester")

        if submitted:
            # Une reconnexion, même refusée, annule le consentement en attente.
            st.session_state.pop("pending_rule", None)
            settings = {
                "host": host.strip(),
                "port": int(port),
                "dbname": database.strip(),
                "user": user.strip(),
                "password": password,
            }
            if not all(settings[key] for key in ("host", "dbname", "user")):
                st.warning("Renseigne l’hôte, le nom de la base et l’utilisateur.")
            else:
                try:
                    with st.spinner("Test de connexion…"):
                        with business_db_connection(settings) as connection:
                            with connection.cursor() as cursor:
                                cursor.execute("SELECT current_database(), current_user")
                                identity = cursor.fetchone()
                    # Aucun identifiant de connexion n'est ajouté à l'historique LLM.
                    st.session_state["business_db_config"] = settings
                    st.session_state["business_db_identity"] = identity
                    st.success("Connexion vérifiée et paramètres enregistrés.")
                except psycopg.Error:
                    # Ne pas afficher une erreur brute susceptible de révéler des paramètres.
                    st.error(
                        "Connexion impossible. Vérifie les paramètres, "
                        "les droits du compte et l’accessibilité du serveur."
                    )

    identity = st.session_state.get("business_db_identity")
    if identity:
        st.caption(f"Connexion métier vérifiée : {identity[0]} · {identity[1]}")


def load_saved_rules():
    """Approved rules of the connected business database, from genai_project."""
    settings = st.session_state.get("business_db_config") or {}
    if not settings.get("dbname"):
        return []
    try:
        with db_connection() as connection:
            return rules_store.list_validation_rules(
                connection, rules_store.business_database_key(settings))
    except (psycopg.Error, OSError, KeyError):
        st.sidebar.caption("Référentiel des règles validées indisponible.")
        return []


def display_saved_rules(saved_rules):
    with st.sidebar.expander(f"Règles validées ({len(saved_rules)})"):
        if not saved_rules:
            st.caption("Aucune règle approuvée pour cette base.")
        for record in saved_rules:
            st.markdown(f"**{record['rule_id']}** — {rules_store.describe(record)}")


def display_pending_rule():
    """Preview of a proposed rule; only these buttons can save it."""
    pending = st.session_state.get("pending_rule")
    if not pending:
        return
    settings = st.session_state.get("business_db_config") or {}
    if (not settings.get("dbname") or pending.get("database") != rules_store.business_database_key(settings)
            or pending.get("user") != settings.get("user")):
        st.session_state.pop("pending_rule", None)
        st.warning("Connexion modifiée. Demande un nouvel aperçu de la règle.")
        return
    proposal = pending["proposal"]
    with st.container(border=True):
        st.markdown("**Règle proposée — approbation requise**")
        st.markdown(rules_store.describe(proposal))
        st.caption("La base métier reste en lecture seule ; la règle est enregistrée "
                   "dans le référentiel de l’application.")
        approve_column, reject_column = st.columns(2)
        approved = approve_column.button("Approuver et enregistrer", key="approve_rule", type="primary")
        rejected = reject_column.button("Refuser", key="reject_rule")
    if approved:
        try:
            with db_connection() as connection:
                rule_id = rules_store.save_validation_rule(
                    connection, proposal, rules_store.approve(proposal),
                    pending["database"],
                )
            message = f"Règle **{rule_id}** approuvée et enregistrée : {rules_store.describe(proposal)}"
        except (psycopg.Error, OSError, KeyError, rules_store.ApprovalError):
            message = "L’enregistrement de la règle a échoué. Rien n’a été enregistré."
        st.session_state.pop("pending_rule", None)
        st.session_state.messages.append({"role": "assistant", "content": message})
        st.rerun()
    if rejected:
        st.session_state.pop("pending_rule", None)
        st.session_state.messages.append(
            {"role": "assistant", "content": "Règle proposée refusée : rien n’a été enregistré."})
        st.rerun()


st.title("Data quality assistant")

provider = st.sidebar.selectbox(
    "Fournisseur du modèle",
    list(PROVIDERS),
    format_func=PROVIDERS.get,
)
level = st.sidebar.radio(
    "Niveau", [0, 1, 2, 3], index=3,
    format_func=["0 · LLM seul", "1 · RAG dense", "2 · Agent", "3 · Agent + reclassement"].__getitem__,
)
if level != st.session_state.get("previous_level", level):
    st.session_state.pop("pending_rule", None)
st.session_state["previous_level"] = level
reference_day = st.sidebar.date_input(
    "Date de référence de l’audit (UTC)", value=date(2026, 10, 31),
    help="Les contrôles comparent les dates à la fin de cette journée (23:59:59 UTC).",
)
reference_time = datetime.combine(reference_day, time(23, 59, 59), tzinfo=timezone.utc)

display_database_settings()
saved_rules = load_saved_rules() if level >= 2 else []
display_saved_rules(saved_rules)

if "messages" not in st.session_state:
    st.session_state.messages = []

for message in st.session_state.messages:
    display_message(message)

submission = st.chat_input(
    "Pose une question ou joins une documentation .md",
    accept_file="multiple",
    file_type=["md"],
    submit_mode="disable",
)

if submission is not None:
    prompt = submission.text.strip()
    files = submission.files

    if prompt or files:
        # Une nouvelle question retire une proposition non approuvée.
        st.session_state.pop("pending_rule", None)
        # Les noms de pièces jointes sont destinés à l'interface, pas à l'API.
        history = [
            {"role": message["role"], "content": message["content"]}
            for message in st.session_state.messages
            if message["content"]
        ]
        user_message = {
            "role": "user",
            "content": prompt,
            "files": [file.name for file in files],
        }
        st.session_state.messages.append(user_message)
        display_message(user_message)

        with st.chat_message("assistant"):
            upload_results = []
            steps = None
            try:
                if files:
                    with st.spinner("Lecture des documents…"):
                        with db_connection() as connection:
                            # Tous les fichiers de cet envoi sont validés ensemble.
                            with connection.transaction():
                                for file in files:
                                    result = index_markdown(
                                        connection, file.name, file.getvalue()
                                    )
                                    upload_results.append(result)

                    for result in upload_results:
                        if result["already_indexed"]:
                            st.caption(f"Déjà disponible : {result['filename']}")
                        else:
                            st.caption(f"Document ajouté : {result['filename']}")

                if prompt:
                    start = perf_counter()
                    with recording() as steps, st.spinner("Investigation…"):
                        passages = []
                        if level:
                            with step("retrieve", k=5, rerank=level == 3), db_connection() as vector_connection:
                                passages = retrieve_passages(vector_connection, prompt, reranking=level == 3)

                        settings = st.session_state.get("business_db_config")
                        reply = run_agent(
                            connection=None,
                            question=prompt,
                            passages=passages,
                            history=history,
                            business_settings=settings,
                            provider=provider,
                            level=level,
                            measure=provider == "Claude",
                            saved_rules=saved_rules,
                            reference_time=reference_time,
                            on_rule_proposal=lambda proposal: st.session_state.update(
                                pending_rule={
                                    "proposal": proposal,
                                    "database": rules_store.business_database_key(settings),
                                    "user": settings.get("user"),
                                }),
                        )

                    st.markdown(reply)
                    st.caption(f"Durée : {perf_counter() - start:.1f} s")
                    with st.expander("Passages consultés"):
                        for number, passage in enumerate(passages, start=1):
                            st.write(f"[{number}] {passage['url']}")
                            st.text(passage["text"])
                else:
                    # Un dépôt seul n'a pas besoin d'un appel au modèle de chat.
                    reply = "\n\n".join(
                        f"{result['filename']} est déjà indexé."
                        if result["already_indexed"]
                        else f"{result['filename']} a été ajouté à la documentation."
                        for result in upload_results
                    )
                    st.markdown(reply)
            except ProviderError as error:
                reply = str(error)
                st.error(reply)
            except OpenAIError:
                reply = (
                    "L’appel OpenAI a échoué. Vérifie OPENAI_API_KEY, "
                    "OPENAI_MODEL, l’accès au modèle, le quota et la connexion réseau."
                )
                st.error(reply)
            except (ValueError, OSError, psycopg.Error, requests.RequestException, ResponseError, ConnectionError):
                reply = (
                    "L’opération a échoué. Vérifie le fichier Markdown UTF-8, "
                    "la connexion PostgreSQL et la disponibilité d’Ollama."
                )
                st.error(reply)

            if steps is not None:
                st.session_state.setdefault("traces", []).append({
                    "level": level, "provider": provider, "steps": steps,
                    "tokens": total_tokens(steps), "seconds": round(perf_counter() - start, 3),
                })
            st.session_state.messages.append(
                {"role": "assistant", "content": reply}
            )

display_pending_rule()

if st.session_state.get("traces"):
    with st.expander("Trace de la dernière question"):
        st.json(st.session_state.traces[-1])
        st.download_button(
            "Exporter les traces JSONL",
            "".join(json.dumps(t, ensure_ascii=False) + "\n" for t in st.session_state.traces),
            file_name="traces.jsonl", mime="application/x-ndjson",
        )
