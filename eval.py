"""Run from repository root. Replay needs only Python's standard library."""
import argparse
import json
from pathlib import Path


def read(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf8").splitlines() if line]


def jobs(cases):
    for case in cases:
        for level in range(4):
            count = 3 if level >= 2 and case["type"] == "multietape" else 1
            for attempt in range(1, count + 1):
                yield case, level, attempt


PUBLISHED = {
    Path("evaluation/published"): ("Claude", "claude-sonnet-5-5"),
    Path("evaluation/qwen"): ("Ollama", "qwen3.5:4b"),
}


def replay(cases, root):
    from scripts.metrics import key, report

    rows = read(root / "raw.jsonl")
    traces = read(root / "traces.jsonl")
    expected = {(c["id"], level, n) for c, level, n in jobs(cases)}
    actual = {key(r) for r in rows}
    if not actual <= expected or (root in PUBLISHED and actual != expected):
        raise ValueError(f"Unexpected or incomplete case matrix in {root}")
    by_key = {key(t): t for t in traces}
    for row in rows:
        trace = by_key.get(key(row))
        if trace is None or any(trace[k] != row[k] for k in ("tokens", "seconds")):
            raise ValueError(f"Missing or inconsistent trace for {key(row)}")
    providers = {row["provider"] for row in rows}
    models = {s["args"]["model"] for t in traces for s in t["steps"] if s["step"] == "llm"}
    if root in PUBLISHED:
        provider, model = PUBLISHED[root]
        if providers != {provider} or models != {model}:
            raise ValueError(f"Inconsistent model or provider in {root}")
    print(f"\n{', '.join(sorted(providers))} / {', '.join(sorted(models))}")
    report(cases, rows, traces)
    failures = [t for t in traces if any(s.get("error") for s in t["steps"])]
    print(f"Requests with step errors (including handled errors): {len(failures)}/{len(rows)}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--out", type=Path, help="Single run directory. Required for --live.")
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=3)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    cases = read("tests.jsonl")
    if args.smoke and not args.live:
        parser.error("--smoke requires --live and a new --out directory")
    if args.live and not args.out:
        parser.error("--live requires a new --out directory")
    root = args.out
    if args.live:
        if root.exists():
            parser.error("Choose a new --out directory to preserve existing results")
        from scripts.benchmark import run
        todo = list(jobs(cases))
        if args.smoke:
            todo = [j for j in todo if j[0]["id"] in ("metier-01", "AG-10") and j[2] == 1]
        root.mkdir(parents=True, exist_ok=False)
        with (root / "raw.jsonl").open("x", encoding="utf8") as raw, \
                (root / "traces.jsonl").open("x", encoding="utf8") as traces:
            for i, row in enumerate(run(todo, args.workers), 1):
                trace = {k: row[k] for k in ("id", "level", "attempt", "seconds", "tokens")}
                trace["steps"] = row.pop("trace")
                for obj, stream in ((row, raw), (trace, traces)):
                    print(json.dumps(obj, ensure_ascii=False), file=stream, flush=True)
                print(i, row["id"], row["level"], row["tokens"], row.get("error", "ok"), flush=True)
    for directory in ([root] if root else PUBLISHED):
        replay(cases, directory)


if __name__ == "__main__":
    main()
