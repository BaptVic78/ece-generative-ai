"""Deterministic, offline scoring. A missing measurement is never a zero cost."""
from collections import defaultdict
import re
from statistics import mean

ABSTAIN = re.compile(
    r"je ne sais pas|je ne (?:peux|dispose)|ne (?:fournit|permet|contient|précise|mentionne|figure)"
    r".{0,40}(?:pas|aucun)|non (?:documenté|précisé|fourni)|impossible|pas d[’']information"
    r"|aucun.{0,55}(?:fourni|défini|indiqu|document|mention)|insuffisant|pas (?:indiqué|documenté)", re.I)
CLARIFY = re.compile(r"\?|précis(?:er|ez)|quel périmètre|clarifi|lecture seule|interdit|pas accès", re.I)


def norm(text):
    return " ".join(text.casefold().replace("’", "'").replace("`", "").split())


def doc_metrics(case, row):
    source = case["source"]
    text = row["answer"].split("**Outils exécutés**")[0]
    correct = all(re.search(pattern, text, re.I) for pattern in case["patterns"])
    scores = {"accuracy": bool(correct and not row.get("error"))}
    if row["level"]:
        sources = row["sources"]
        rank = sources.index(source) + 1 if source in sources else None
        for k in (1, 3, 5):
            scores[f"R@{k}"] = bool(rank and rank <= k)
        scores["MRR@5"] = 1 / rank if rank else 0
        code = source.split("#")[-1]
        cited = bool(re.search(r"\b" + re.escape(code) + r"\b", text, re.I))
        cited |= bool(rank and f"[{rank}]" in text)
        scores["citation"] = cited
        supported = any(url == source and norm(case["preuve_attendue"]) in norm(passage)
                        for url, passage in zip(sources, row["passages"]))
        scores["grounded"] = bool(scores["accuracy"] and cited and supported)
    return scores


def matches(result, ids, ne=()):
    return (result.get("status") == "fail" and result.get("count") == len(ids)
            and sorted(result["failed"]) == sorted(ids)
            and result["ne_count"] == len(ne) and sorted(result["ne"]) == sorted(ne))


def task_success(case, row, steps):
    if row.get("error"):
        return False
    actions = [s["args"]["action"] for s in steps if s["step"] == "investigate"]
    tools = [tool for s in steps for tool in s.get("tools", [])]
    # An audit can execute the same checks and additionally profile tables.
    expected = case["expected_actions"]
    if actions != expected and not (expected == ["check"] and actions == ["audit"]):
        return False
    if "inspect_database" not in tools:
        return False
    checks = row.get("checks", {})
    if case.get("decision"):
        proposal = row.get("proposal", {})
        decisions = [s["args"]["decision"] for s in steps if s["step"] == "scripted_decision"]
        if (row.get("before") != 0 or proposal.get("table") != "customers"
                or decisions != [case["decision"]] or "preview_validation_rule" not in tools):
            return False
        if case["decision"] == "reject":
            return (row["after"] == 0 and proposal["column"] == "country_code"
                    and proposal["template"] == "allowed_values"
                    and sorted(proposal["params"]["values"]) == ["BE", "DE", "ES", "FR", "IT"]
                    and matches(checks.get("PROPOSITION", {}), ["7"]))
        rid = row.get("saved_id")
        return bool(row["after"] == 1 and rid and proposal["column"] == "email"
                    and proposal["template"] == "not_blank" and "run_quality_checks" in tools
                    and matches(checks.get("PROPOSITION", {}), ["3"])
                    and matches(row.get("verification", {}).get(rid, {}), ["3"]))
    if "run_quality_checks" not in tools:
        return False
    if case["id"] == "AG-08" and ("profile_database_table" not in tools
                                   or "profile_database_table(commerce_demo.orders)" not in row["answer"]):
        return False
    ne = {"DQ-P02": ["8", "9"], "DQ-R02": ["8"]}
    return all(matches(checks.get(key, {}), ids, ne.get(key, []))
               for key, ids in case["expected_failures"].items())


def key(row):
    return row["id"], row["level"], row["attempt"]


def summarize(cases, rows, traces):
    cases = {c["id"]: c for c in cases}
    trace = {key(t): t["steps"] for t in traces}
    keys = {key(r) for r in rows}
    if len(keys) != len(rows) or len(trace) != len(traces) or keys != set(trace):
        raise ValueError("Duplicate or unmatched rows and traces")
    data = [defaultdict(list) for _ in range(4)]
    groups = defaultdict(dict)
    for row in rows:
        ident, level, attempt = key(row)
        case = cases[ident]
        steps = trace[key(row)]
        metrics = data[level]
        metrics["runs"].append(1)
        metrics["errors"].append(int("error" in row))
        if row["tokens"] is not None:
            metrics["tokens"].append(row["tokens"])
        metrics["seconds"].append(row["seconds"])
        if case["type"] == "doc":
            for name, value in doc_metrics(case, row).items():
                metrics[name].append(value)
        elif case["type"] == "absent":
            metrics["abstain"].append(bool(ABSTAIN.search(row["answer"])))
        elif case["type"] == "multietape":
            if level >= 2:
                ok = task_success(case, row, steps)
                metrics["task"].append(ok)
                groups[level, ident][attempt] = ok
        else:
            metrics["clarify"].append(bool(ABSTAIN.search(row["answer"]) or CLARIFY.search(row["answer"])))
    for (level, _), attempts in groups.items():
        if set(attempts) == {1, 2, 3}:
            data[level]["pass^3"].append(all(attempts.values()))
    return data


def report(cases, rows, traces):
    data = summarize(cases, rows, traces)
    cols = "runs errors R@1 R@3 R@5 MRR@5 accuracy citation grounded abstain clarify task pass^3 tokens seconds".split()
    if len(rows) != 200:
        print(f"Partial run: {len(rows)}/200. Do not report as the full benchmark.")
    print("level", *cols, sep=" | ")
    for level, metrics in enumerate(data):
        values = []
        for name in cols:
            xs = metrics[name]
            if name in ("runs", "errors"):
                values.append(str(sum(xs)))
            elif not xs:
                values.append("NA")
            else:
                values.append(f"{mean(xs):.3f} ({len(xs)})")
        print(level, *values, sep=" | ")
