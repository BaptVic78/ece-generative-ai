import sys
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
from agents.agent import run_agent
from agents.adapters import PROVIDERS, ProviderError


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


st.title("Data quality assistant")

provider = st.sidebar.selectbox(
    "Fournisseur du modèle",
    list(PROVIDERS),
    format_func=PROVIDERS.get,
)

display_database_settings()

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
                    with st.spinner("Recherche documentaire et investigation…"):
                        with db_connection() as vector_connection:
                            passages = retrieve_passages(vector_connection, prompt)

                        reply = run_agent(
                            connection=None,
                            question=prompt,
                            passages=passages,
                            history=history,
                            business_settings=st.session_state.get("business_db_config"),
                            provider=provider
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

            st.session_state.messages.append(
                {"role": "assistant", "content": reply}
            )
