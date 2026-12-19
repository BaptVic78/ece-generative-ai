"""Tests for backend/tools/quality_checks.py.

Offline tests always run. Integration tests need a real PostgreSQL and are
skipped unless DQ_TEST_ADMIN_DSN is set, for example:

    DQ_TEST_ADMIN_DSN="host=127.0.0.1 port=5433 user=postgres dbname=postgres" \
        uv run python -B -m unittest tests.test_quality_checks -v

They create two temporary databases (seed with anomalies, seed without them),
run every rule through a read-only connection, then drop both databases.
"""

import os
import unittest
import uuid
from pathlib import Path

from backend.tools.quality_checks import RULES, RULES_BY_ID, run_quality_checks

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "data_quality_demo"
ANOMALY_MARKER = "-- Anomalies intentionnelles"
ADMIN_DSN = os.environ.get("DQ_TEST_ADMIN_DSN")

# Anomalies injected by data_quality_demo/01_seed.sql: rule -> failing keys.
EXPECTED_FAILURES = {
    "DQ-C01": ["3", "6"],
    "DQ-C02": ["4", "5"],
    "DQ-C03": ["7"],
    "DQ-O01": ["82", "83", "84"],
    "DQ-O02": ["82"],
    "DQ-O03": ["85"],
    "DQ-O04": ["17"],
    "DQ-L01": ["31"],
    "DQ-O05": ["16", "17", "81"],
    "DQ-M01": ["payments:8", "orders:9"],
    "DQ-P01": ["8", "9"],
    "DQ-P02": ["12", "13", "14"],
    "DQ-P03": ["15"],
    "DQ-R02": ["10", "20"],
    "DQ-O06": ["18"],
}
EXPECTED_NOT_EVALUABLE = {"DQ-P02": ["8", "9"], "DQ-R02": ["8"]}


class OfflineTests(unittest.TestCase):
    def test_every_rule_is_documented(self):
        doc = (DEMO / "01_doc_metier.md").read_text(encoding="utf-8")
        for rule in RULES:
            self.assertIn(f"### {rule.rule_id} ", doc)
            self.assertIn(rule.severity, ("critical", "error", "warning"))

    def test_unknown_rule_is_rejected_before_sql(self):
        with self.assertRaises(ValueError):
            run_quality_checks(connection=None, rule_ids=["DQ-C01", "DROP TABLE"])

    def test_sample_limit_is_bounded(self):
        for bad in (-1, 51, "5"):
            with self.assertRaises(ValueError):
                run_quality_checks(connection=None, rule_ids=["DQ-C01"], sample_limit=bad)

    def test_expected_rules_exist(self):
        self.assertTrue(set(EXPECTED_FAILURES) <= set(RULES_BY_ID))


@unittest.skipUnless(ADMIN_DSN, "DQ_TEST_ADMIN_DSN non défini : tests PostgreSQL ignorés")
class PostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg

        cls.psycopg = psycopg
        suffix = uuid.uuid4().hex[:8]
        cls.databases = {"anomalies": f"dq_test_{suffix}_anomalies",
                         "clean": f"dq_test_{suffix}_clean"}
        schema = (DEMO / "01_schema.sql").read_text(encoding="utf-8")
        seed = (DEMO / "01_seed.sql").read_text(encoding="utf-8")
        clean_seed = seed.split(ANOMALY_MARKER)[0] + "\nCOMMIT;\n"
        with psycopg.connect(ADMIN_DSN, autocommit=True) as admin:
            for name in cls.databases.values():
                admin.execute(f'CREATE DATABASE "{name}"')
        for key, script in (("anomalies", seed), ("clean", clean_seed)):
            with psycopg.connect(cls._dsn(key), autocommit=True) as connection:
                connection.execute(schema)
                connection.execute(script)

    @classmethod
    def tearDownClass(cls):
        with cls.psycopg.connect(ADMIN_DSN, autocommit=True) as admin:
            for name in cls.databases.values():
                admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')

    @classmethod
    def _dsn(cls, key):
        return f"{ADMIN_DSN} dbname={cls.databases[key]}"

    def _run(self, key, **kwargs):
        with self.psycopg.connect(
            self._dsn(key), options="-c default_transaction_read_only=on"
        ) as connection:
            return {r["rule_id"]: r for r in run_quality_checks(connection, **kwargs)["results"]}

    def test_seed_anomalies_are_found_exactly(self):
        results = self._run("anomalies", sample_limit=50)
        for rule in RULES:
            result = results[rule.rule_id]
            with self.subTest(rule=rule.rule_id):
                expected = EXPECTED_FAILURES.get(rule.rule_id, [])
                found = [s["entity_id"] for s in result["sample_failures"]]
                self.assertEqual(sorted(found), sorted(expected))
                self.assertEqual(result["failed_count"], len(expected))
                self.assertEqual(result["status"], "fail" if expected else "pass")
                self.assertEqual(sorted(result["sample_not_evaluable"]),
                                 sorted(EXPECTED_NOT_EVALUABLE.get(rule.rule_id, [])))

    def test_clean_seed_has_no_violation(self):
        results = self._run("clean")
        for rule in RULES:
            with self.subTest(rule=rule.rule_id):
                self.assertEqual(results[rule.rule_id]["status"], "pass")
                self.assertEqual(results[rule.rule_id]["failed_count"], 0)
                self.assertEqual(results[rule.rule_id]["not_evaluable_count"], 0)

    def test_sample_is_truncated_but_count_is_not(self):
        result = self._run("anomalies", rule_ids=["DQ-O01"], sample_limit=1)["DQ-O01"]
        self.assertEqual(result["failed_count"], 3)
        self.assertEqual(len(result["sample_failures"]), 1)

    def test_observed_value_is_reported(self):
        result = self._run("anomalies", rule_ids=["DQ-C03"])["DQ-C03"]
        self.assertEqual(result["sample_failures"], [{"entity_id": "7", "observed": "XX"}])

    def test_missing_schema_is_an_error_not_a_crash(self):
        with self.psycopg.connect(self._dsn("clean")) as connection:
            report = run_quality_checks(connection, rule_ids=["DQ-C01", "DQ-O02"],
                                        schema_name="schema_absent")
        self.assertEqual([r["status"] for r in report["results"]], ["error", "error"])
        self.assertTrue(all("password" not in str(r).lower() for r in report["results"]))


if __name__ == "__main__":
    unittest.main()
