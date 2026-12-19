"""Tests for backend/validation_rules.py.

Offline tests always run. PostgreSQL tests need DQ_TEST_ADMIN_DSN (see
tests/test_quality_checks.py); they create and drop temporary databases.
"""

import os
import unittest
import uuid
from pathlib import Path
from unittest.mock import MagicMock

from backend import validation_rules as rules
from backend.tools.quality_checks import run_quality_checks

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "data_quality_demo"
ADMIN_DSN = os.environ.get("DQ_TEST_ADMIN_DSN")
CUSTOMERS = {"tables": [{"schema": "commerce_demo", "name": "customers", "columns": [
    {"name": "customer_id", "type": "integer", "nullable": False},
    {"name": "email", "type": "text", "nullable": True},
    {"name": "country_code", "type": "text", "nullable": True},
    {"name": "created_at", "type": "timestamp with time zone", "nullable": False},
]}]}
COUNTRY = {"template": "allowed_values", "column": "country_code",
           "values": ["FR", "BE", "DE", "ES", "IT", "FR"], "severity": "warning",
           "description": "Pays livrés"}


class OfflineTests(unittest.TestCase):
    def test_valid_proposal_is_normalized(self):
        proposal = rules.validate_proposal(COUNTRY, "customers", CUSTOMERS)
        self.assertEqual(proposal["params"], {"values": ["BE", "DE", "ES", "FR", "IT"]})
        self.assertEqual((proposal["schema"], proposal["table"]), ("commerce_demo", "customers"))

    def test_invalid_proposals_are_rejected(self):
        invalid = [
            {**COUNTRY, "template": "sql"},
            {**COUNTRY, "sql": "DROP TABLE customers"},
            {**COUNTRY, "severity": "fatal"},
            {**COUNTRY, "values": []},
            {**COUNTRY, "values": ["x" * 101]},
            {k: v for k, v in COUNTRY.items() if k != "values"},
            {**COUNTRY, "pattern": "^A"},
            {"template": "regex_format", "column": "email", "pattern": "(",
             "severity": "error", "description": "x"},
        ]
        for raw in invalid:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                rules.validate_proposal(raw, "customers", CUSTOMERS)
        with self.assertRaises(ValueError):  # unknown column
            rules.validate_proposal({**COUNTRY, "column": "password"}, "customers", CUSTOMERS)
        with self.assertRaises(ValueError):  # table outside commerce_demo catalogue
            rules.validate_proposal(COUNTRY, "pg_authid", CUSTOMERS)
        with self.assertRaises(ValueError):  # text-only template on a timestamp
            rules.validate_proposal({"template": "regex_format", "column": "created_at",
                                     "pattern": "^2", "severity": "error", "description": "x"},
                                    "customers", CUSTOMERS)

    def test_save_requires_matching_approval_and_writes_nothing_otherwise(self):
        proposal = rules.validate_proposal(COUNTRY, "customers", CUSTOMERS)
        other = rules.validate_proposal({**COUNTRY, "values": ["FR"]}, "customers", CUSTOMERS)
        for approval in (None, True, "approved", {"digest": rules.proposal_digest(proposal)},
                         rules.approve(other)):
            connection = MagicMock()
            with self.subTest(approval=approval), self.assertRaises(rules.ApprovalError):
                rules.save_validation_rule(connection, proposal, approval, "db")
            connection.cursor.assert_not_called()
            connection.transaction.assert_not_called()

    def test_any_change_after_preview_invalidates_approval(self):
        proposal = rules.validate_proposal(COUNTRY, "customers", CUSTOMERS)
        approval = rules.approve(proposal)
        tampered = {**proposal, "severity": "critical"}
        with self.assertRaises(rules.ApprovalError):
            rules.save_validation_rule(MagicMock(), tampered, approval, "db")

    def test_key_hides_credentials(self):
        key = rules.business_database_key({"host": "h", "port": 5433, "dbname": "d",
                                           "user": "u", "password": "secret"})
        self.assertEqual(key, "h:5433/d")


@unittest.skipUnless(ADMIN_DSN, "DQ_TEST_ADMIN_DSN non défini : tests PostgreSQL ignorés")
class PostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg

        cls.psycopg = psycopg
        suffix = uuid.uuid4().hex[:8]
        cls.app_db, cls.business_db = f"dq_test_{suffix}_app", f"dq_test_{suffix}_business"
        with psycopg.connect(ADMIN_DSN, autocommit=True) as admin:
            admin.execute(f'CREATE DATABASE "{cls.app_db}"')
            admin.execute(f'CREATE DATABASE "{cls.business_db}"')
        with psycopg.connect(f"{ADMIN_DSN} dbname={cls.business_db}", autocommit=True) as connection:
            connection.execute((DEMO / "01_schema.sql").read_text(encoding="utf-8"))
            connection.execute((DEMO / "01_seed.sql").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        with cls.psycopg.connect(ADMIN_DSN, autocommit=True) as admin:
            for name in (cls.app_db, cls.business_db):
                admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')

    def app(self):
        return self.psycopg.connect(f"{ADMIN_DSN} dbname={self.app_db}")

    def count(self):
        with self.app() as connection:
            rules.ensure_rules_schema(connection)
            return connection.execute("SELECT COUNT(*) FROM validation_rules").fetchone()[0]

    def test_migrate_legacy_ids_without_renumbering(self):
        with self.app() as conn:
            conn.execute("CREATE SCHEMA legacy")
            conn.execute("SET LOCAL search_path TO legacy")
            conn.execute("""
                CREATE TABLE validation_rules (
                    id bigserial PRIMARY KEY,
                    rule_id text GENERATED ALWAYS AS ('USR-' || LPAD(id::text, 3, '0')) STORED UNIQUE
                )
            """)
            conn.execute("INSERT INTO validation_rules(id) VALUES (1), (100), (1234)")
            for _ in range(2):
                rules.ensure_rules_schema(conn)
            conn.execute("INSERT INTO validation_rules(id) VALUES (1235), (10000)")
            rows = conn.execute("SELECT rule_id FROM validation_rules ORDER BY id").fetchall()
            self.assertEqual([r[0] for r in rows], ["USR-001", "USR-100", "USR-123", "USR-1235", "USR-10000"])
            conn.rollback()

    def test_new_schema_accepts_four_digits(self):
        with self.app() as conn:
            conn.execute("CREATE SCHEMA fresh")
            conn.execute("SET LOCAL search_path TO fresh")
            rules.ensure_rules_schema(conn)
            conn.execute("ALTER SEQUENCE validation_rules_id_seq RESTART WITH 1000")
            proposal = rules.validate_proposal(COUNTRY, "customers", CUSTOMERS)
            self.assertEqual(rules.save_validation_rule(conn, proposal, rules.approve(proposal), "demo"),
                             "USR-1000")
            conn.rollback()

    def test_refusal_saves_nothing_then_approval_saves_one_rule(self):
        proposal = rules.validate_proposal(COUNTRY, "customers", CUSTOMERS)
        with self.app() as connection, self.assertRaises(rules.ApprovalError):
            rules.save_validation_rule(connection, proposal, None, "demo")
        self.assertEqual(self.count(), 0)

        with self.app() as connection:
            rule_id = rules.save_validation_rule(connection, proposal, rules.approve(proposal), "demo")
            again = rules.save_validation_rule(connection, proposal, rules.approve(proposal), "demo")
            saved = rules.list_validation_rules(connection, "demo")
            other_database = rules.list_validation_rules(connection, "another")
        self.assertRegex(rule_id, r"^USR-\d{3}$")
        self.assertEqual(again, rule_id)
        self.assertEqual(self.count(), 1)
        self.assertEqual(other_database, [])
        self.assertEqual([r["rule_id"] for r in saved], [rule_id])
        self.assertEqual(saved[0]["params"], {"values": ["BE", "DE", "ES", "FR", "IT"]})

        # The saved rule runs as a fixed query on the read-only business database.
        with self.psycopg.connect(f"{ADMIN_DSN} dbname={self.business_db}",
                                  options="-c default_transaction_read_only=on") as business:
            report = run_quality_checks(business, rule_ids=[rule_id],
                                        extra_rules=[rules.to_rule(saved[0], rule_id)])
        result = report["results"][0]
        self.assertEqual((result["status"], result["failed_count"], result["checked_count"]), ("fail", 1, 30))
        self.assertEqual(result["sample_failures"], [{"entity_id": "7", "observed": "XX"}])

    def test_every_template_runs_on_the_demo_data(self):
        cases = [
            ({"template": "not_blank", "column": "email", "severity": "error",
              "description": "Email présent"}, ["3"]),
            ({"template": "regex_format", "column": "email",
              "pattern": "^[a-z0-9.]+@example\\.com$", "severity": "warning",
              "description": "Domaine example.com"}, ["3", "4", "6"]),
            ({"template": "unique_normalized", "column": "email", "severity": "error",
              "description": "Email unique"}, ["4", "5"]),
        ]
        with self.psycopg.connect(f"{ADMIN_DSN} dbname={self.business_db}",
                                  options="-c default_transaction_read_only=on") as business:
            for raw, expected in cases:
                rule = rules.to_rule(rules.validate_proposal(raw, "customers", CUSTOMERS))
                result = run_quality_checks(business, rule_ids=[rule.rule_id],
                                            extra_rules=[rule], sample_limit=50)["results"][0]
                with self.subTest(template=raw["template"]):
                    self.assertEqual(sorted(s["entity_id"] for s in result["sample_failures"]), expected)


if __name__ == "__main__":
    unittest.main()
