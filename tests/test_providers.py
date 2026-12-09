"""Offline provider parity and Streamlit entry-point regression tests."""

import json
import os
import socket
import sys
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, patch

import psycopg
import requests

with patch("dotenv.load_dotenv"):
    from agents import agent, adapters
    from backend.tools.inspect_schema import inspect_schema
    from backend.tools.profile_table import profile_table

ENV = {
    "SNOWFLAKE_ACCOUNT": "testorg-testaccount", "SNOWFLAKE_PAT": "snowflake-test-token",
    "OPENAI_API_KEY": "openai-test-key", "OPENAI_MODEL": "gpt-6-luna", "LLM_MODEL": "qwen3.5:4b",
}
TABLE = {"schema": "commerce_demo", "name": "customers",
         "columns": [{"name": "email", "type": "text", "nullable": True}]}
PROFILE = {"schema": "commerce_demo", "table": "customers", "row_count": 30,
           "columns": [{"name": "email", "null_count": 1, "null_percentage": 100 / 30,
                        "duplicate_count": 2}]}
PASSAGES = [{"url": "doc#rule", "text": "Email obligatoire."}]


def plan(action="profile", tables=None, schema=None):
    return json.dumps({"action": action, "schema": schema, "tables": tables or []})


def http_response(data, status=200):
    response = MagicMock()
    response.__enter__.return_value = response
    response.status_code = status
    response.json.return_value = data
    return response


class ProviderTests(unittest.TestCase):
    def setUp(self):
        test_env = {name: os.environ[name] for name in (
            "USERPROFILE", "HOME", "SYSTEMROOT", "TEMP", "TMP"
        ) if name in os.environ}
        test_env.update(ENV)
        self.env = patch.dict(os.environ, test_env, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        original_connect = socket.socket.connect

        def local_only(sock, address):
            if isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1"}:
                return original_connect(sock, address)
            raise AssertionError("Unexpected external socket")

        self.socket = patch("socket.socket.connect", new=local_only)
        self.socket.start()
        self.addCleanup(self.socket.stop)
        self.network = patch("requests.sessions.Session.request", side_effect=AssertionError("Unexpected HTTP"))
        self.http = self.network.start()
        self.addCleanup(self.network.stop)
        self.openai_patch = patch.object(adapters, "OpenAI")
        self.openai = self.openai_patch.start()
        self.addCleanup(self.openai_patch.stop)
        self.openai_client = self.openai.return_value.__enter__.return_value
        self.ollama_patch = patch.object(adapters, "Client")
        self.ollama = self.ollama_patch.start()
        self.addCleanup(self.ollama_patch.stop)
        self.connection = MagicMock()
        self.connection.transaction.side_effect = lambda: nullcontext()

    def queue(self, provider, texts):
        self.http.reset_mock()
        self.openai_client.reset_mock()
        self.ollama.return_value.reset_mock()
        if provider == "OpenAI":
            self.openai_client.responses.create.side_effect = [SimpleNamespace(output_text=t) for t in texts]
        elif provider == "Ollama":
            self.ollama.return_value.chat.side_effect = [SimpleNamespace(message=SimpleNamespace(content=t)) for t in texts]
        else:
            data = {
                "Claude": lambda t: {"data": [[t]]},
                "Kimi": lambda t: {"choices": [{"message": {"content": t}}]},
                "Gemini": lambda t: {"data": [[t]]},
            }
            self.http.side_effect = [http_response(data[provider](t)) for t in texts]

    def final_messages(self, provider):
        if provider == "OpenAI":
            return self.openai_client.responses.create.call_args.kwargs["input"]
        if provider == "Ollama":
            return self.ollama.return_value.chat.call_args.kwargs["messages"]
        payload = self.http.call_args.kwargs["json"]
        if provider in {"Claude", "Gemini"}:
            return json.loads(payload["bindings"]["2"]["value"])
        return payload["messages"]

    def test_same_evidence_and_operations_for_all_models(self):
        prompts = []
        for provider in adapters.PROVIDERS:
            with self.subTest(provider=provider):
                self.queue(provider, [plan(tables=["customers"]), "1 email NULL sur 30 lignes."])
                with patch.object(agent, "inspect_schema", return_value={"tables": [TABLE]}) as inspect, patch.object(
                    agent, "profile_table", return_value=PROFILE
                ) as profile:
                    reply = agent.run_agent(self.connection, "Valeurs manquantes de customers ?", provider=provider,
                                            passages=PASSAGES, business_settings={"password": "never-send"})
                inspect.assert_called_once()
                profile.assert_called_once_with(self.connection, "commerce_demo", "customers",
                                                max_columns=100, timeout_seconds=30)
                self.assertIn("30 lignes", reply)
                self.assertIn("NULL : 1", reply)
                self.assertIn("`profile_database_table(commerce_demo.customers)`", reply)
                messages = self.final_messages(provider)
                prompts.append(messages)
                self.assertNotIn("never-send", json.dumps(messages))
        self.assertTrue(all(messages == prompts[0] for messages in prompts))

    def test_documents_and_inspection_for_all_models(self):
        for provider in adapters.PROVIDERS:
            for action in ("answer", "inspect"):
                with self.subTest(provider=provider, action=action):
                    self.queue(provider, [plan(action), "Réponse [1]."])
                    with patch.object(agent, "inspect_schema", return_value={"tables": [TABLE]}) as inspect, patch.object(agent, "profile_table") as profile:
                        reply = agent.run_agent(self.connection, "Question", provider=provider, passages=PASSAGES)
                    profile.assert_not_called()
                    self.assertEqual(inspect.call_count, int(action == "inspect"))
                    self.assertIn("doc#rule", self.final_messages(provider)[-1]["content"])
                    self.assertIn("Outils exécutés", reply)

    def test_missing_ambiguous_and_unavailable_tables_for_all_models(self):
        for provider in adapters.PROVIDERS:
            for tables, message in [([], "absente"), ([TABLE, {**TABLE, "schema": "other"}], "ambigu")]:
                self.queue(provider, [plan(tables=["customers"])])
                with patch.object(agent, "inspect_schema", return_value={"tables": tables}), patch.object(agent, "profile_table") as profile:
                    reply = agent.run_agent(self.connection, "Question", provider=provider)
                self.assertIn(message, reply)
                profile.assert_not_called()
            self.queue(provider, [plan()])
            with patch.object(agent, "business_db_connection", side_effect=psycopg.Error("password-secret")):
                reply = agent.run_agent(None, "Question", provider=provider, business_settings={})
            self.assertIn("indisponible", reply)
            self.assertNotIn("password-secret", reply)

    def test_plan_presentation_is_normalized_without_relaxing_schema(self):
        raw = plan("audit", ["orders"], "commerce_demo")
        expected = json.loads(raw)
        for value in (raw, "```json\n" + raw + "\n```", json.dumps(raw),
                      json.dumps({"plan": expected}), json.dumps({"plan": raw})):
            self.assertEqual(agent.parse_plan(value), expected)
        for invalid in ("Here is a plan: " + raw, raw + raw,
                        "```json\n" + raw + "\n```\nExtra instructions",
                        '{"action":"answer","action":"profile","schema":null,"tables":[]}',
                        json.dumps({"plan": expected, "sql": "SELECT secret"}),
                        plan("audit", [], "commerce_demo"), plan("audit", ["orders"])):
            with self.assertRaises((ValueError, TypeError)):
                agent.parse_plan(invalid)

    def test_sql_completion_encoding_is_separate_from_plan_validation(self):
        raw = plan("audit", ["orders"], "commerce_demo")
        for value in (raw, json.dumps(raw), json.dumps({"response": raw, "usage": {}}),
                      json.dumps({"choices": [{"messages": raw}], "model": "claude-sonnet-5-5"})):
            self.assertEqual(agent.parse_plan(adapters.decode_sql_completion(value)), json.loads(raw))
        for value in (json.dumps({"response": raw, "sql": "DROP TABLE x"}),
                      json.dumps({"choices": [{"messages": raw}, {"messages": raw}]})):
            with self.assertRaises(adapters.ProviderError):
                adapters.decode_sql_completion(value)
        self.assertEqual(adapters.decode_sql_completion(json.dumps("Bonjour")), "Bonjour")

    def test_plan_repair_is_bounded_and_precedes_database_tools(self):
        self.queue("Claude", ["invalid", plan("audit", ["orders"], "commerce_demo"), "Synthèse"])
        orders = {**TABLE, "name": "orders"}
        with patch.object(agent, "inspect_schema", return_value={"tables": [orders]}) as inspect, patch.object(
            agent, "profile_table", return_value={**PROFILE, "table": "orders"}
        ) as profile:
            reply = agent.run_agent(self.connection, "Audit", provider="Claude")
        self.assertEqual(self.http.call_count, 3)
        inspect.assert_called_once()
        profile.assert_called_once()
        self.assertIn("profile_database_table(commerce_demo.orders)", reply)
        self.queue("Claude", ["invalid", "still invalid"])
        with patch.object(agent, "inspect_schema") as inspect, patch.object(agent, "profile_table") as profile:
            agent.run_agent(self.connection, "Audit", provider="Claude")
        inspect.assert_not_called()
        profile.assert_not_called()
        self.assertEqual(self.http.call_count, 2)

    def test_strict_plans_cannot_execute_sql(self):
        for text in ['{"action":"sql","schema":null,"tables":[]}',
                     '{"action":"profile","schema":null,"tables":[],"sql":"DROP TABLE x"}',
                     'not JSON', plan(tables=["customers; DROP TABLE customers"]),
                     '{"action":"profile","schema":null,"tables":[1]}']:
            self.queue("Kimi", [text, text])
            with patch.object(agent, "inspect_schema", return_value={"tables": [TABLE]}), patch.object(agent, "profile_table") as profile:
                agent.run_agent(self.connection, "Question", provider="Kimi")
            profile.assert_not_called()

    def test_bounds_and_partial_failures(self):
        self.queue("Gemini", [plan()])
        tables = [{**TABLE, "name": f"table{i}"} for i in range(9)]
        with patch.object(agent, "inspect_schema", return_value={"tables": tables}), patch.object(agent, "profile_table") as profile:
            reply = agent.run_agent(self.connection, "Question", provider="Gemini")
        self.assertIn("au plus 8", reply)
        profile.assert_not_called()
        self.queue("Gemini", [plan(), "La collecte a échoué."])
        with patch.object(agent, "inspect_schema", return_value={"tables": [TABLE]}), patch.object(agent, "profile_table", side_effect=psycopg.Error("secret")):
            reply = agent.run_agent(self.connection, "Question", provider="Gemini")
        self.assertIn("Limites de collecte", reply)
        self.assertIn("profile_database_table", reply)
        self.assertNotIn("secret", reply)

    def test_synthesis_error_keeps_verified_measurements(self):
        for provider in adapters.PROVIDERS:
            with patch.object(agent, "open_adapter") as factory, patch.object(
                agent, "inspect_schema", return_value={"tables": [TABLE]}
            ), patch.object(agent, "profile_table", return_value=PROFILE):
                factory.return_value.__enter__.return_value.generate.side_effect = [
                    plan(), adapters.ProviderError("secret-remote-body")
                ]
                reply = agent.run_agent(self.connection, "Question", provider=provider)
            self.assertIn("NULL : 1", reply)
            self.assertIn("génération", reply)
            self.assertNotIn("secret-remote-body", reply)

    def test_missing_connection_and_call_budget(self):
        self.queue("Claude", [plan()])
        reply = agent.run_agent(None, "Question", provider="Claude")
        self.assertIn("Configure la connexion", reply)
        self.queue("Claude", [plan()])
        with patch.object(agent, "inspect_schema", return_value={"tables": [TABLE]}), patch.object(agent, "profile_table", return_value=PROFILE):
            reply = agent.run_agent(self.connection, "Question", provider="Claude", max_steps=1)
        self.assertIn("limite", reply)
        self.assertIn("NULL : 1", reply)
        self.assertEqual(self.http.call_count, 1)

    def test_sql_bindings_async_polling_and_timeout(self):
        for provider in ("Claude", "Gemini"):
            self.http.reset_mock()
            self.http.side_effect = [http_response({"statementHandle": "abc-123"}, 202),
                                     http_response({}, 429), http_response({"data": [["Done"]]})]
            os.environ["SNOWFLAKE_SQL_WAREHOUSE"] = "TEST_WH"
            question = "'; DROP TABLE customers; --"
            with adapters.open_adapter(provider) as adapter, patch.object(adapters.time, "sleep"):
                self.assertEqual(adapter.generate([{"role": "user", "content": question}]), "Done")
            body = self.http.call_args_list[0].kwargs["json"]
            self.assertEqual(body["statement"], "SELECT AI_COMPLETE(?, ?) AS RESPONSE")
            self.assertEqual(body["warehouse"], "TEST_WH")
            self.assertIn(question, body["bindings"]["2"]["value"])
            self.assertEqual([c.args[0] for c in self.http.call_args_list], ["POST", "GET", "GET"])
            self.http.reset_mock()
            self.http.side_effect = [http_response({"statementHandle": "abc-123"}, 202)]
            with adapters.open_adapter(provider) as adapter, patch.object(adapters.time, "monotonic", side_effect=[0, 181]):
                with self.assertRaises(adapters.ProviderError):
                    adapter.generate([])
            self.assertEqual(self.http.call_count, 1)

    def test_claude_sql_uses_defaults_and_safe_warehouse_error(self):
        self.queue("Claude", ["OK"])
        with adapters.open_adapter("Claude") as adapter:
            self.assertEqual(adapter.generate([{"role": "user", "content": "Dis OK"}]), "OK")
        request = self.http.call_args
        self.assertTrue(request.args[1].endswith("/api/v2/statements"))
        self.assertNotIn("warehouse", request.kwargs["json"])
        self.assertNotIn("anthropic-version", request.kwargs["headers"])
        self.assertEqual(request.kwargs["json"]["bindings"]["1"]["value"], "claude-sonnet-5-5")
        self.http.side_effect = [http_response({"message": "secret-token"}, 422)]
        with adapters.open_adapter("Claude") as adapter:
            with self.assertRaises(adapters.ProviderError) as raised:
                adapter.generate([])
        self.assertIn("SNOWFLAKE_SQL_WAREHOUSE", str(raised.exception))
        self.assertNotIn("secret-token", str(raised.exception))

    def test_credentials_models_and_no_native_tools(self):
        expected = {"Claude": "claude-sonnet-5-5", "Kimi": "kimi-k3.1-pro", "Gemini": "gemini-4-hydrogen"}
        for provider in adapters.PROVIDERS:
            self.queue(provider, ["Done"])
            with adapters.open_adapter(provider) as adapter:
                self.assertEqual(adapter.generate([]), "Done")
            if provider in expected:
                body = self.http.call_args.kwargs["json"]
                self.assertEqual(self.http.call_args.kwargs["headers"]["Authorization"], "Bearer snowflake-test-token")
                model = body["bindings"]["1"]["value"] if provider in {"Claude", "Gemini"} else body["model"]
                self.assertEqual(model, expected[provider])
            elif provider == "OpenAI":
                body = self.openai_client.responses.create.call_args.kwargs
                self.assertEqual(self.openai.call_args.kwargs["api_key"], "openai-test-key")
                self.assertEqual(body["model"], "gpt-6-luna")
            else:
                body = self.ollama.return_value.chat.call_args.kwargs
                self.assertEqual(body["model"], "qwen3.5:4b")
            self.assertNotIn("tools", body)
        del os.environ["SNOWFLAKE_PAT"]
        self.http.reset_mock()
        with self.assertRaisesRegex(adapters.ProviderError, "SNOWFLAKE_PAT"):
            with adapters.open_adapter("Kimi"):
                pass
        self.http.assert_not_called()

    def test_errors_hide_secrets_and_reject_redirects(self):
        for failure in [http_response({"message": "snowflake-test-token"}, 401),
                        requests.ConnectionError("snowflake-test-token"),
                        http_response({"wrong": "snowflake-test-token"})]:
            self.http.side_effect = [failure]
            with adapters.open_adapter("Kimi") as adapter:
                with self.assertRaises(adapters.ProviderError) as raised:
                    adapter.generate([])
            self.assertNotIn("snowflake-test-token", str(raised.exception))
        os.environ["SNOWFLAKE_ACCOUNT"] = "https://untrusted.invalid"
        with self.assertRaises(adapters.ProviderError):
            with adapters.open_adapter("Kimi"):
                pass

    def test_schema_and_profile_limits_at_sql_layer(self):
        cursor = self.connection.cursor.return_value.__enter__.return_value
        cursor.fetchall.side_effect = [[("commerce_demo", "customers"), ("commerce_demo", "orders")],
                                       [("email", "text", "YES"), ("extra", "text", "YES")]]
        metadata = inspect_schema(self.connection, max_tables=1, max_columns=1, schema_name="commerce_demo")
        self.assertTrue(metadata["truncated"])
        self.assertTrue(metadata["tables"][0]["columns_truncated"])
        self.assertEqual(cursor.execute.call_args_list[0].args[1], ["commerce_demo", 2])
        cursor.fetchall.side_effect = [[("email",), ("other",)]]
        with self.assertRaises(psycopg.errors.ProgramLimitExceeded):
            profile_table(self.connection, "commerce_demo", "customers", max_columns=1)
        with patch("backend.tools.profile_table.monotonic", side_effect=[0, 31]):
            with self.assertRaises(psycopg.errors.QueryCanceled):
                profile_table(self.connection, "commerce_demo", "customers", timeout_seconds=30)

    def test_profile_original_metrics(self):
        cursor = self.connection.cursor.return_value.__enter__.return_value
        cursor.fetchall.return_value = [("email",)]
        cursor.fetchone.side_effect = [(30,), (1, 100 / 30, 2)]
        self.assertEqual(profile_table(self.connection, "commerce_demo", "customers"), PROFILE)

    def test_streamlit_parity_data_documents_and_failure(self):
        from streamlit.testing.v1 import AppTest
        rag = ModuleType("backend.rag")
        rag.retrieve_passages = MagicMock(return_value=PASSAGES)
        index = ModuleType("scripts.index")
        index.index_markdown = MagicMock()
        prompts = []
        with patch.dict(sys.modules, {"backend.rag": rag, "scripts.index": index}), patch("dotenv.load_dotenv"), patch(
            "backend.db.db_connection", side_effect=lambda: nullcontext(MagicMock())
        ), patch.object(agent, "business_db_connection", side_effect=lambda _: nullcontext(self.connection)), patch.object(
            agent, "inspect_schema", return_value={"tables": [TABLE]}
        ) as inspect, patch.object(agent, "profile_table", return_value=PROFILE) as profile:
            for provider in adapters.PROVIDERS:
                with self.subTest(provider=provider):
                    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run()
                    app.sidebar.selectbox[0].select(provider).run()
                    self.assertFalse(app.exception)
                    self.assertEqual(app.sidebar.selectbox[0].options, list(adapters.PROVIDERS.values()))
                    self.assertFalse(app.sidebar.info)
                    app.session_state["business_db_config"] = {"password": "never-send"}
                    self.queue(provider, [plan(tables=["customers"]), "1 email NULL sur 30 lignes."])
                    inspect.reset_mock()
                    profile.reset_mock()
                    app.chat_input[0].set_value("Valeurs manquantes de customers ?").run()
                    self.assertFalse(app.exception)
                    inspect.assert_called_once()
                    profile.assert_called_once()
                    reply = app.session_state["messages"][-1]["content"]
                    self.assertIn("NULL : 1", reply)
                    self.assertIn("30 lignes", reply)
                    self.assertIn("profile_database_table(commerce_demo.customers)", reply)
                    prompts.append(self.final_messages(provider))
                    self.queue(provider, [plan("answer"), "Email obligatoire [1]."])
                    profile.reset_mock()
                    app.chat_input[0].set_value("Quelle est la règle sur email ?").run()
                    self.assertFalse(app.exception)
                    profile.assert_not_called()
                    self.assertIn("Email obligatoire", app.session_state["messages"][-1]["content"])
                    self.assertGreater(len(self.final_messages(provider)), 2)
                    self.queue(provider, [plan("inspect"), "La table customers contient email."])
                    profile.reset_mock()
                    app.chat_input[0].set_value("Quelles colonnes dans customers ?").run()
                    self.assertFalse(app.exception)
                    profile.assert_not_called()
                    self.assertIn("inspect_database", app.session_state["messages"][-1]["content"])
                    self.queue(provider, [plan(tables=["customers"])])
                    with patch.object(agent, "inspect_schema", return_value={"tables": [TABLE, {**TABLE, "schema": "other"}]}):
                        app.chat_input[0].set_value("Profile customers").run()
                    self.assertFalse(app.exception)
                    self.assertIn("ambigu", app.session_state["messages"][-1]["content"])
                    profile.assert_not_called()
                    self.queue(provider, [plan()])
                    with patch.object(agent, "business_db_connection", side_effect=psycopg.Error("secret")):
                        app.chat_input[0].set_value("Refais le contrôle").run()
                    self.assertFalse(app.exception)
                    self.assertIn("indisponible", app.session_state["messages"][-1]["content"])
                    self.assertNotIn("secret", app.session_state["messages"][-1]["content"])
            self.assertTrue(all(messages == prompts[0] for messages in prompts))
            self.assertEqual(rag.retrieve_passages.call_count, 25)

    def test_combined_audit_through_streamlit_for_every_model(self):
        from streamlit.testing.v1 import AppTest
        question = (
            "Inspecte commerce_demo, liste ses tables, identifie dans orders la colonne "
            "de référence commerciale, profile le total et les NULL de commerce_demo.orders, "
            "consulte la base documentaire sur les codes pays et cite la règle, "
            "puis distingue sources SQL et docs."
        )
        tables = [{**TABLE, "name": name} for name in (
            "customers", "orders", "order_items", "payments", "products", "refunds"
        )]
        tables[0]["columns_truncated"] = True
        tables[1] = {"schema": "commerce_demo", "name": "orders", "columns": [
            {"name": "external_reference", "type": "text", "nullable": True}
        ]}
        measured = {"schema": "commerce_demo", "table": "orders", "row_count": 100,
                    "columns": [{"name": "external_reference", "null_count": 1,
                                 "null_percentage": 1.0, "duplicate_count": 0}]}
        passages = [{"url": "demo.md#COUNTRY", "text": "Les codes pays autorisés sont FR et DE."}]
        rag = ModuleType("backend.rag")
        rag.retrieve_passages = MagicMock(return_value=passages)
        index = ModuleType("scripts.index")
        index.index_markdown = MagicMock()
        with patch.dict(sys.modules, {"backend.rag": rag, "scripts.index": index}), patch("dotenv.load_dotenv"), patch(
            "backend.db.db_connection", side_effect=lambda: nullcontext(MagicMock())
        ), patch.object(agent, "business_db_connection", side_effect=lambda _: nullcontext(self.connection)), patch.object(
            agent, "inspect_schema", return_value={"tables": tables}
        ) as inspect, patch.object(agent, "profile_table", return_value=measured) as profile:
            for provider in adapters.PROVIDERS:
                with self.subTest(provider=provider):
                    raw_plan = "```json\n" + plan("audit", ["orders"], "commerce_demo") + "\n```"
                    answer = "SQL : 100 lignes, 1 NULL. Documentation : FR et DE [1], demo.md#COUNTRY."
                    if provider in {"Claude", "Gemini"}:
                        raw_plan = json.dumps({"response": raw_plan})
                        answer = json.dumps({"choices": [{"messages": answer}]})
                    self.queue(provider, [raw_plan, answer])
                    inspect.reset_mock()
                    profile.reset_mock()
                    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run()
                    app.sidebar.selectbox[0].select(provider).run()
                    app.session_state["business_db_config"] = {"password": "never-send"}
                    app.chat_input[0].set_value(question).run()
                    self.assertFalse(app.exception)
                    inspect.assert_called_once_with(self.connection, max_tables=100, max_columns=100,
                                                    schema_name="commerce_demo", table_names=[])
                    profile.assert_called_once_with(self.connection, "commerce_demo", "orders",
                                                    max_columns=100, timeout_seconds=30)
                    reply = app.session_state["messages"][-1]["content"]
                    self.assertIn("100 colonnes inspectées", reply)
                    self.assertIn("100 lignes", reply)
                    self.assertIn("external_reference", reply)
                    self.assertIn("demo.md#COUNTRY", reply)
                    self.assertNotIn('"choices"', reply)
                    prompt = self.final_messages(provider)[-1]["content"]
                    for table in tables:
                        self.assertIn(table["name"], prompt)
                        self.assertIn("commerce_demo." + table["name"], reply)
                    self.assertIn("FR et DE", prompt)
                    self.assertNotIn("never-send", prompt)
            self.assertEqual(rag.retrieve_passages.call_count, 5)


if __name__ == "__main__":
    unittest.main()
