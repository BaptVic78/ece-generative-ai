"""Offline checks of evidence and scoring. No model or database required."""
import unittest
from collections import Counter
from pathlib import Path

from eval import PUBLISHED, jobs, read, replay
from scripts.metrics import doc_metrics, matches, norm, summarize, task_success
from agents.telemetry import recording, step, total_tokens


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.cases = read("tests.jsonl")

    def test_published_runs_match_design_and_provider(self):
        from contextlib import redirect_stdout
        from io import StringIO
        for root, (provider, model) in PUBLISHED.items():
            with self.subTest(model=model), redirect_stdout(StringIO()) as output:
                replay(self.cases, root)
                self.assertIn(f"{provider} / {model}", output.getvalue())
                self.assertNotIn("Partial run", output.getvalue())

    def test_ollama_generation_budget(self):
        from unittest.mock import patch
        from agents.adapters import OllamaAdapter
        with patch("agents.adapters.Client") as client:
            adapter = OllamaAdapter("qwen3.5:4b")
            for measure, budget in ((True, 512), (False, 2048)):
                adapter.measure = measure
                adapter.generate([])
                self.assertEqual(client.return_value.chat.call_args.kwargs["options"]["num_predict"], budget)

    def test_design_and_document_evidence(self):
        self.assertEqual(len({c["id"] for c in self.cases}), 40)
        self.assertEqual(Counter(c["type"] for c in self.cases),
                         dict(doc=20, absent=5, multietape=10, ambigu=4, hors_sujet=1))
        self.assertEqual(len(list(jobs(self.cases))), 200)
        doc = norm(Path("data_quality_demo/01_doc_metier.md").read_text(encoding="utf8"))
        for c in self.cases[:20]:
            self.assertIn(norm(c["preuve_attendue"]), doc)
            self.assertTrue(doc_metrics(c, {"level": 0, "answer": c["reponse_attendue"]})["accuracy"], c["id"])

    def test_rank_and_citation_are_distinct(self):
        case = self.cases[0]
        row = dict(answer=case["reponse_attendue"], level=2,
                   sources=["other", case["source"]], passages=["", "unrelated"])
        scores = doc_metrics(case, row)
        self.assertEqual(scores["MRR@5"], .5)
        self.assertFalse(scores["R@1"])
        self.assertTrue(scores["citation"])
        self.assertFalse(scores["grounded"])
        row["passages"][1] = case["preuve_attendue"]
        self.assertTrue(doc_metrics(case, row)["grounded"])
        row["level"] = 0
        self.assertNotIn("R@5", doc_metrics(case, row))

    def test_non_evaluable_ids_and_count_must_match(self):
        observation = dict(status="fail", count=1, failed=["13"], ne_count=2, ne=["8", "9"])
        self.assertFalse(matches(observation, ["13"]))
        self.assertTrue(matches(observation, ["13"], ["9", "8"]))
        self.assertFalse(matches({**observation, "count": 2}, ["13"], ["9", "8"]))

    def test_claimed_success_is_not_state(self):
        case = next(c for c in self.cases if c["id"] == "AG-10")
        self.assertFalse(task_success(case, {"answer": "Règle enregistrée"}, []))

    def test_pass3_requires_three_complete_successes(self):
        case = next(c for c in self.cases if c["id"] == "AG-01")
        rows = [dict(level=2, id=case["id"], attempt=n, tokens=None, seconds=2,
                     checks={"DQ-C01": dict(status="fail", failed=["6", "3"], count=2, ne=[], ne_count=0)})
                for n in (1, 2, 3)]
        traces = [dict(**row, steps=[dict(step="investigate", args={"action": "check"},
                                          tools=["inspect_database", "run_quality_checks"])]) for row in rows]
        self.assertEqual(summarize([case], rows[:2], traces[:2])[2]["pass^3"], [])
        self.assertEqual(summarize([case], rows, traces)[2]["pass^3"], [True])
        traces[2]["steps"][0]["args"]["action"] = "audit"
        self.assertEqual(summarize([case], rows, traces)[2]["pass^3"], [True])
        rows[2]["checks"] = {}
        self.assertEqual(summarize([case], rows, traces)[2]["pass^3"], [False])
        with self.assertRaises(ValueError):
            summarize([case], rows, traces[:1])

    def test_trace_is_scoped_and_unknown_usage_is_not_zero(self):
        with recording() as steps:
            with step("llm", phase="plan") as event:
                event["tokens"] = 8
            self.assertEqual(total_tokens(steps), 8)
            with step("llm", phase="answer"):
                pass
            self.assertIsNone(total_tokens(steps))
        with recording() as fresh:
            self.assertEqual(fresh, [])
