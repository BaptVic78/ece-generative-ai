"""Offline tests: check / propose_rule actions, masking and the approval UI.

Models, databases and retrieval are mocked; no network is used.
"""

import json
import sys
import unittest
from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock, patch

with patch("dotenv.load_dotenv"):
    from agents import agent, adapters
    from backend import validation_rules

COLUMNS = {
    "customers": ["customer_id", "email", "country_code", "created_at"],
    "orders": ["order_id", "customer_id", "external_reference"],
    "order_items": ["order_item_id", "order_id"],
    "payments": ["payment_id", "order_id"],
    "products": ["product_id", "sku"],
    "refunds": ["refund_id", "payment_id"],
}
SCHEMA = {"tables": [
    {"schema": "commerce_demo", "name": name,
     "columns": [{"name": c, "type": "timestamp with time zone" if c == "created_at"
                  else "integer" if c.endswith("_id") else "text", "nullable": True}
                 for c in columns]}
    for name, columns in COLUMNS.items()
]}
EMAIL_RESULT = {"rule_id": "DQ-C02", "severity": "error", "table": "customers",
                "description": "Unicité", "status": "fail", "checked_count": 29,
                "failed_count": 2, "not_evaluable_count": 0, "conformity_rate": 0.931,
                "sample_failures": [{"entity_id": "4", "observed": "client5@example.com"},
                                    {"entity_id": "5", "observed": "client5@example.com"}],
                "sample_not_evaluable": []}
CHECKS = {"schema": "commerce_demo", "reference_time": "2026-10-31T23:59:59+00:00",
          "results": [EMAIL_RESULT]}
PROPOSAL = {"template": "allowed_values", "column": "country_code", "values": ["FR", "BE"],
            "severity": "warning", "description": "Pays livrés"}


def plan(action, tables=(), schema=None, **extra):
    return json.dumps({"action": action, "schema": schema, "tables": list(tables), **extra})


class ScriptedAdapter:
    def __init__(self, texts):
        self.texts, self.calls = list(texts), []

    def generate(self, messages):
        self.calls.append(messages)
        return self.texts.pop(0)


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.connection = MagicMock()
        self.connection.transaction.side_effect = lambda: nullcontext()

    def run_agent(self, texts, provider="Ollama", **kwargs):
        adapter = ScriptedAdapter(texts)

        @contextmanager
        def factory(_provider):
            yield adapter

        with patch.object(agent, "open_adapter", factory):
            reply = agent.run_agent(self.connection, "Question", provider=provider, **kwargs)
        return reply, adapter

    def test_cloud_filters_fields_before_serialization(self):
        saved = validation_rules.validate_proposal(
            {**PROPOSAL, "description": "texte privé"}, "customers", SCHEMA)
        result = {**EMAIL_RESULT, "rule_id": "DQ-C01", "sample_failures": [
            {"entity_id": "6", "observed": "Aline@interne"},
            {"entity_id": "8", "observed": "adresse-invalide"}]}
        custom = {**result, "rule_id": "USR-1000000", "description": "texte privé"}
        with patch.object(agent, "inspect_schema", return_value=SCHEMA), \
                patch.object(agent, "run_quality_checks", return_value={**CHECKS, "results": [result, custom]}):
            reply, adapter = self.run_agent(
                [plan("check", rules=["DQ-C01", "USR-1000000"]), "ok"], provider="Claude",
                saved_rules=[{**saved, "rule_id": "USR-1000000"}],
                history=[{"role": "assistant", "content": "texte privé"}])
        sent = json.dumps(adapter.calls, ensure_ascii=False)
        self.assertIn("USR-1000000", sent)
        for raw in ("Aline@interne", "adresse-invalide", "texte privé"):
            self.assertNotIn(raw, sent)
        self.assertIn("Aline@interne", reply)

    def test_cloud_omits_proposal_details(self):
        item = {"proposal": {"description": "private", "params": {"values": ["private"]}},
                "preview": {**EMAIL_RESULT, "rule_id": "PROPOSITION", "description": "private"}}
        safe = agent.cloud_evidence({**agent.empty_evidence(), "rule_proposal": item})
        self.assertNotIn("private", json.dumps(safe))
        self.assertNotIn("client5", json.dumps(safe))
        self.assertIn("params", item["proposal"])

    def test_timeout_preserves_sql_results(self):
        import httpx
        from types import SimpleNamespace
        response = SimpleNamespace(message=SimpleNamespace(content=plan("check", rules=["DQ-C02"])))
        with patch.object(adapters, "Client") as client, patch.object(adapters, "required_setting", return_value="model"), \
                patch.object(agent, "inspect_schema", return_value=SCHEMA), \
                patch.object(agent, "run_quality_checks", return_value=CHECKS):
            client.return_value.chat.side_effect = [response, httpx.ReadTimeout("private")]
            reply = agent.run_agent(self.connection, "test")
            self.assertIn("run_quality_checks(DQ-C02)", reply)
            self.assertIn("2 échec(s)", reply)
            self.assertNotIn("private", reply)
            client.return_value.chat.side_effect = httpx.ConnectError("private")
            with self.assertRaises(adapters.ProviderError):
                agent.run_agent(self.connection, "test")

    def test_no_approval_after_preview_error(self):
        received = []
        with patch.object(agent, "inspect_schema", return_value=SCHEMA), \
                patch.object(agent, "run_quality_checks", return_value={"results": [{"status": "error"}]}):
            reply, adapter = self.run_agent([plan("propose_rule", ["customers"], proposal=PROPOSAL)],
                                            on_rule_proposal=received.append)
        self.assertEqual(received, [])
        self.assertIn("Aperçu impossible", reply)
        self.assertEqual(len(adapter.calls), 1)

    def test_zero_checked_is_not_conformity(self):
        result = {**EMAIL_RESULT, "status": "not_evaluable", "checked_count": 0, "failed_count": 0,
                  "not_evaluable_count": 2, "sample_not_evaluable": ["8", "9"]}
        reply = agent.format_checks({**CHECKS, "results": [result]})
        self.assertNotIn("conforme", reply)
        self.assertIn("8, 9", reply)

    def test_plan_validation(self):
        valid = [plan("check"), plan("check", ["customers"], rules=["DQ-C01", "USR-001"]),
                 plan("audit", ["orders"], "commerce_demo", rules=["DQ-O05"]),
                 plan("propose_rule", ["customers"], "commerce_demo", proposal=PROPOSAL),
                 plan("profile", ["customers"])]
        for text in valid:
            agent.parse_plan(text)
        invalid = [plan("profile", rules=["DQ-C01"]), plan("check", rules=["DROP TABLE x"]),
                   plan("check", rules="DQ-C01"), plan("check", proposal=PROPOSAL),
                   plan("propose_rule", ["customers"]),
                   plan("propose_rule", ["customers", "orders"], proposal=PROPOSAL),
                   plan("propose_rule", ["customers"], proposal={**PROPOSAL, "sql": "SELECT 1"}),
                   plan("check", [f"t{i}" for i in range(9)]),
                   plan("check", sql="SELECT 1")]
        for text in invalid:
            with self.subTest(text=text), self.assertRaises((ValueError, TypeError)):
                agent.parse_plan(text)

    def test_check_selects_rules_of_target_tables_for_every_model(self):
        prompts = []
        for provider in adapters.PROVIDERS:
            with self.subTest(provider=provider), patch.object(
                agent, "inspect_schema", return_value=SCHEMA
            ), patch.object(agent, "run_quality_checks", return_value=CHECKS) as checks:
                reply, adapter = self.run_agent([plan("check", ["customers"]), "Deux doublons [DQ-C02]."],
                                                provider=provider)
                rule_ids = checks.call_args.kwargs["rule_ids"]
                self.assertEqual(rule_ids, [f"DQ-C0{i}" for i in range(1, 7)])
                self.assertIn("Contrôles métier vérifiés", reply)
                self.assertIn("2 échec(s) sur 29", reply)
                self.assertIn("run_quality_checks(DQ-C01", reply)
                prompts.append(adapter.calls[-1][-1]["content"])
        # Local Qwen sees raw values; every cloud model gets the same masked evidence.
        self.assertIn("client5@example.com", prompts[0])
        self.assertTrue(all("c***@example.com" in p and "client5@" not in p for p in prompts[1:]))
        self.assertTrue(all(p == prompts[1] for p in prompts[1:]))

    def test_cloud_history_is_masked(self):
        history = [{"role": "assistant", "content": "Doublon : client5@example.com"}]
        with patch.object(agent, "inspect_schema", return_value=SCHEMA):
            _, adapter = self.run_agent([plan("answer"), "ok"], provider="Claude", history=history)
        self.assertNotIn("client5@", json.dumps(adapter.calls))

    def test_unknown_rule_or_other_schema_runs_no_check(self):
        for text in (plan("check", rules=["DQ-ZZZ"]), plan("check", schema="public")):
            with self.subTest(text=text), patch.object(agent, "inspect_schema", return_value=SCHEMA), \
                    patch.object(agent, "run_quality_checks") as checks:
                reply, _ = self.run_agent([text])
            checks.assert_not_called()
            self.assertIn("commerce_demo" if "public" in text else "inconnu", reply)

    def test_rule_with_missing_table_is_skipped_with_limitation(self):
        partial = {"tables": [t for t in SCHEMA["tables"] if t["name"] != "order_items"]}
        with patch.object(agent, "inspect_schema", return_value=partial), \
                patch.object(agent, "run_quality_checks", return_value=CHECKS) as checks:
            reply, _ = self.run_agent([plan("check", rules=["DQ-O04", "DQ-C02"]), "ok"])
        self.assertEqual(checks.call_args.kwargs["rule_ids"], ["DQ-C02"])
        self.assertIn("Contrôle DQ-O04 ignoré", reply)

    def test_audit_with_rules_profiles_and_checks(self):
        profile = {"schema": "commerce_demo", "table": "orders", "row_count": 100, "columns": []}
        with patch.object(agent, "inspect_schema", return_value=SCHEMA), \
                patch.object(agent, "profile_table", return_value=profile), \
                patch.object(agent, "run_quality_checks", return_value=CHECKS) as checks:
            reply, _ = self.run_agent([plan("audit", ["orders"], "commerce_demo", rules=["DQ-O05"]), "ok"])
        self.assertEqual(checks.call_args.kwargs["rule_ids"], ["DQ-O05"])
        self.assertIn("profile_database_table(commerce_demo.orders)", reply)
        self.assertIn("run_quality_checks(DQ-O05)", reply)

    def test_saved_rules_are_offered_and_executable(self):
        saved = [{"rule_id": "USR-001", **validation_rules.validate_proposal(PROPOSAL, "customers", SCHEMA)}]
        with patch.object(agent, "inspect_schema", return_value=SCHEMA), \
                patch.object(agent, "run_quality_checks", return_value=CHECKS) as checks:
            _, adapter = self.run_agent([plan("check", rules=["USR-001"]), "ok"], saved_rules=saved)
        self.assertIn("USR-001 (warning, customers)", adapter.calls[0][0]["content"])
        self.assertEqual(checks.call_args.kwargs["rule_ids"], ["USR-001"])
        self.assertEqual([r.rule_id for r in checks.call_args.kwargs["extra_rules"]], ["USR-001"])

    def test_reference_time_is_forwarded(self):
        from datetime import datetime, timezone
        moment = datetime(2026, 12, 1, 23, 59, 59, tzinfo=timezone.utc)
        with patch.object(agent, "inspect_schema", return_value=SCHEMA), \
                patch.object(agent, "run_quality_checks", return_value=CHECKS) as checks:
            self.run_agent([plan("check", rules=["DQ-C05"]), "ok"], reference_time=moment)
        self.assertEqual(checks.call_args.kwargs["reference_time"], moment)

    def test_proposal_is_previewed_and_handed_to_interface_only(self):
        received = []
        preview = {"results": [{**EMAIL_RESULT, "rule_id": "PROPOSITION", "failed_count": 1,
                                "checked_count": 30, "sample_failures": [{"entity_id": "7", "observed": "XX"}]}]}
        with patch.object(agent, "inspect_schema", return_value=SCHEMA), \
                patch.object(agent, "run_quality_checks", return_value=preview), \
                patch.object(validation_rules, "save_validation_rule") as save:
            reply, adapter = self.run_agent(
                [plan("propose_rule", ["customers"], "commerce_demo", proposal=PROPOSAL),
                 "La règle est enregistrée !"], on_rule_proposal=received.append)
        save.assert_not_called()
        self.assertEqual(received[0]["params"], {"values": ["BE", "FR"]})
        self.assertIn("en attente de ton approbation", reply)
        self.assertIn("1 ligne(s) sur 30 violeraient", reply)
        self.assertIn("rule_proposal", adapter.calls[-1][-1]["content"])

    def test_invalid_proposal_reaches_nobody(self):
        received = []
        with patch.object(agent, "inspect_schema", return_value=SCHEMA), \
                patch.object(agent, "run_quality_checks") as checks:
            reply, _ = self.run_agent(
                [plan("propose_rule", ["customers"], proposal={**PROPOSAL, "column": "password"})],
                on_rule_proposal=received.append)
        self.assertEqual(received, [])
        checks.assert_not_called()
        self.assertIn("Règle non proposée", reply)


class ApprovalInterfaceTests(unittest.TestCase):
    """Only the Streamlit buttons can save; refusal and new questions save nothing."""

    def test_streamlit_timeout_and_failed_preview(self):
        import httpx
        from types import SimpleNamespace
        from streamlit.testing.v1 import AppTest

        def response(text):
            return SimpleNamespace(message=SimpleNamespace(content=text))

        rag = ModuleType("backend.rag")
        rag.retrieve_passages = MagicMock(return_value=[])
        index = ModuleType("scripts.index")
        index.index_markdown = MagicMock()
        with patch.dict(sys.modules, {"backend.rag": rag, "scripts.index": index}), \
                patch("backend.db.db_connection", side_effect=lambda: nullcontext(MagicMock())), \
                patch.object(validation_rules, "list_validation_rules", return_value=[]), \
                patch.object(agent, "business_db_connection", return_value=nullcontext(MagicMock())), \
                patch.object(agent, "inspect_schema", return_value=SCHEMA), \
                patch.object(agent, "run_quality_checks", side_effect=[CHECKS, {"results": [{"status": "error"}]}]), \
                patch.object(adapters, "required_setting", return_value="model"), \
                patch.object(adapters, "Client") as client:
            client.return_value.chat.side_effect = [
                response(plan("check", rules=["DQ-C02"])), httpx.ReadTimeout("private"),
                response(plan("propose_rule", ["customers"], proposal=PROPOSAL)),
                httpx.ConnectError("private"),
            ]
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run()
            app.session_state["business_db_config"] = {"dbname": "demo"}
            app.chat_input[0].set_value("Doublons ?").run()
            self.assertFalse(app.exception)
            self.assertTrue(any("run_quality_checks(DQ-C02)" in m.value for m in app.markdown))
            app.chat_input[0].set_value("Ajoute la règle pays").run()
            self.assertFalse(app.exception)
            self.assertNotIn("pending_rule", app.session_state)
            self.assertNotIn("approve_rule", [b.key for b in app.button])
            app.chat_input[0].set_value("Réessaie").run()
            self.assertFalse(app.exception)
            self.assertIn("Ollama indisponible", app.error[0].value)
            self.assertNotIn("private", app.error[0].value)

    def start_app(self, proposal):
        from streamlit.testing.v1 import AppTest

        def fake_run_agent(**kwargs):
            kwargs["on_rule_proposal"](proposal)
            return "Règle proposée."

        rag = ModuleType("backend.rag")
        rag.retrieve_passages = MagicMock(return_value=[])
        index = ModuleType("scripts.index")
        index.index_markdown = MagicMock()
        patches = [
            patch.dict(sys.modules, {"backend.rag": rag, "scripts.index": index}),
            patch("dotenv.load_dotenv"),
            patch("backend.db.db_connection", side_effect=lambda: nullcontext(MagicMock())),
            patch.object(agent, "run_agent", side_effect=fake_run_agent),
            patch.object(validation_rules, "list_validation_rules", return_value=[]),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        self.save = patch.object(validation_rules, "save_validation_rule", return_value="USR-001").start()
        self.addCleanup(patch.stopall)
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run()
        app.session_state["business_db_config"] = {"host": "h", "port": 5433, "dbname": "demo",
                                                   "user": "u", "password": "never-send"}
        app.chat_input[0].set_value("Ajoute une règle sur les pays").run()
        self.assertFalse(app.exception)
        return app

    def proposal(self):
        return validation_rules.validate_proposal(PROPOSAL, "customers", SCHEMA)

    def test_approval_saves_exactly_the_previewed_rule(self):
        proposal = self.proposal()
        app = self.start_app(proposal)
        self.save.assert_not_called()
        app.button(key="approve_rule").click().run()
        self.assertFalse(app.exception)
        self.save.assert_called_once()
        _, saved, approval, key = self.save.call_args.args
        self.assertEqual(saved, proposal)
        self.assertEqual(approval, validation_rules.approve(proposal))
        self.assertEqual(key, "h:5433/demo")
        self.assertIn("USR-001", app.session_state["messages"][-1]["content"])
        self.assertNotIn("pending_rule", app.session_state)

    def test_changed_connection_cannot_approve_old_preview(self):
        app = self.start_app(self.proposal())
        app.session_state["business_db_config"]["dbname"] = "other"
        app.button(key="approve_rule").click().run()
        self.assertFalse(app.exception)
        self.assertNotIn("pending_rule", app.session_state)
        self.save.assert_not_called()

    def test_reconnect_discards_preview(self):
        app = self.start_app(self.proposal())
        app.text_input(key="business_database_name").set_value("other")
        app.text_input(key="business_user").set_value("u")
        with patch("backend.business_db.business_db_connection") as connect:
            connect.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value.fetchone.return_value = ("other", "u")
            app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state["business_db_config"]["dbname"], "other")
        self.assertNotIn("pending_rule", app.session_state)
        self.save.assert_not_called()

    def test_refusal_and_new_question_save_nothing(self):
        app = self.start_app(self.proposal())
        app.button(key="reject_rule").click().run()
        self.assertIn("rien n’a été enregistré", app.session_state["messages"][-1]["content"])
        app.chat_input[0].set_value("Ajoute une règle").run()
        self.assertIn("pending_rule", app.session_state)
        app.chat_input[0].set_value("Autre question").run()  # proposal replaced, never approved
        self.save.assert_not_called()


if __name__ == "__main__":
    unittest.main()
