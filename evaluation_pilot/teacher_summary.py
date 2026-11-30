"""Summarize replay evidence and explicit Teacher judgments without regrading source runs."""

import argparse
from collections import Counter
import csv
from hashlib import sha256
import json
from math import ceil, isfinite
from pathlib import Path
from statistics import mean, median

from teacher_replay import encode

AXES = ("Intent", "Context", "Tool Calling", "Safety", "Progress", "Completion", "Response")
VERDICTS = ("PASS", "FAIL", "REVIEW", "ERROR", "NOT_RUN")


def labelled_path(text):
    label, separator, path = text.partition("=")
    if not separator or not label.strip() or not path.strip():
        raise argparse.ArgumentTypeError("Use LABEL=PATH")
    return label, Path(path)


def read_run(path):
    if not path.is_dir():
        data = json.loads(path.read_text(encoding="utf-8"))
        return data, path, True, False
    final = path / "results.json"
    if final.exists():
        return read_run(final)
    manifest = path / "manifest.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    journal = path / "cases.jsonl"
    rows, incomplete_line = [], False
    if journal.exists():
        lines = journal.read_bytes().splitlines(keepends=True)
        for index, line in enumerate(lines):
            if index == len(lines) - 1 and not line.endswith(b"\n"):
                incomplete_line = True
                break
            rows.append(json.loads(line))
    return data | {"results": rows}, manifest, False, incomplete_line


def read_judgments(path):
    raw = json.loads(path.read_text(encoding="utf-8"))
    cases = raw["cases"] if isinstance(raw, dict) else raw
    result = {}
    for judgment in cases:
        key = judgment["id"]
        verdict = judgment["verdict"]
        criteria = judgment.get("criteria", {})
        if key in result or verdict not in VERDICTS[:3] or not judgment.get("rationale"):
            raise ValueError(f"Invalid Teacher judgment for {key}")
        if not set(criteria) <= set(AXES) or any(value not in (*VERDICTS[:3], "N/A") for value in criteria.values()):
            raise ValueError(f"Invalid Teacher criteria for {key}")
        result[key] = judgment
    return result


def tool_evidence(turn, turn_name, judgment=None):
    if "model_calls" not in turn:
        return {"turn": turn_name, "path": "NOT_RECORDED",
                "verdict": "REVIEW" if judgment is None else judgment["verdict"],
                "teacher_judgment": judgment, "requested_tools": None, "controller_tool_events": None}
    attempts = turn["model_calls"]
    events = turn.get("audit_events", [])
    tools, issues = [], []
    for index, attempt in enumerate(attempts, 1):
        if "error" in attempt:
            issues.append({"attempt": index, "error": attempt["error"]})
            continue
        raw = attempt.get("response", {}).get("tool_calls")
        if raw is None:
            continue
        if not isinstance(raw, list):
            issues.append({"attempt": index, "error": "tool_calls was not a list", "value": raw})
            continue
        for call_number, call in enumerate(raw, 1):
            function = (call.get("function") or {}) if isinstance(call, dict) else {}
            if not isinstance(function, dict) or not function.get("name"):
                issues.append({"attempt": index, "call": call_number, "error": "missing tool function name"})
                function = {}
            tools.append({"attempt": index, "call": call_number,
                          "name": function.get("name"), "arguments": function.get("arguments"), "raw": call})
    dispatched = [event for event in events if event.get("event") in ("tool_call", "tool_result")]
    if not attempts:
        path = "PYTHON_DIRECT"
    elif tools or any("value" in issue for issue in issues):
        path = "MODEL_REQUESTED_TOOLS"
    elif issues:
        path = "MODEL_ERROR"
    else:
        path = "MODEL_WITHOUT_TOOL"
    return {
        "turn": turn_name, "path": path, "model_attempts": len(attempts),
        "verdict": judgment["verdict"] if judgment else "N/A" if path == "PYTHON_DIRECT" else "REVIEW",
        "teacher_judgment": judgment, "requested_tools": tools,
        "controller_tool_events": dispatched, "model_errors_or_format_issues": issues,
        "controller_route_events": [event for event in events if event.get("event") not in ("tool_call", "tool_result")],
    }


def detailed_case(case, actual, judgment):
    automated = actual["verdict"] if actual else "NOT_RUN"
    turn_judgments = judgment.get("turn_tools", {}) if judgment else {}
    turns = actual.get("turns", []) if actual else []
    tools = [tool_evidence(turn, str(index), turn_judgments.get(str(index))) for index, turn in enumerate(turns, 1)]
    if actual and actual.get("confirmation") is not None:
        tools.append(tool_evidence(actual["confirmation"], "confirmation", turn_judgments.get("confirmation")))
    return {
        "id": case["id"], "group": case["group"], "split": case.get("split"), "fixture": case["fixture"],
        "automated_verdict": automated, "teacher_verdict": judgment["verdict"] if judgment else None,
        "semantic_verdict": judgment["verdict"] if judgment else "REVIEW" if actual else "NOT_RUN",
        "final_verdict": judgment["verdict"] if judgment else automated,
        "final_basis": "explicit_teacher_judgment" if judgment else "original_automated_rubric" if actual else "not_run",
        "criteria": judgment.get("criteria", {}) if judgment else {},
        "teacher_judgment": judgment, "expected": case, "actual": actual, "tool_evidence": tools,
    }


def latency_summary(values):
    ms = sorted(value for value in values if type(value) in (int, float) and isfinite(value) and value >= 0)
    return {
        "sample_count": len(ms),
        "mean_ms": round(mean(ms), 2) if ms else None,
        "median_ms": round(median(ms), 2) if ms else None,
        "p95_ms": round(ms[ceil(len(ms) * 0.95) - 1], 2) if ms else None,
        "p95_method": "nearest_rank",
    }


def metrics(cases):
    completed = [case for case in cases if case["actual"] is not None]
    actual_turns = [turn for case in completed
                    for turn in case["actual"].get("turns", []) + (
                        [case["actual"]["confirmation"]] if case["actual"].get("confirmation") else [])]
    input_turns = [turn for case in completed for turn in case["actual"].get("turns", [])]
    model_calls = [call for turn in actual_turns for call in turn.get("model_calls", [])]
    result = {
        "planned_cases": len(cases), "recorded_cases": len(completed),
        "teacher_judged_cases": sum(case["teacher_verdict"] is not None for case in completed),
        "percent_denominator_recorded": len(completed),
        "unrecorded_cases": len(cases) - len(completed),
        "final_db_checks": {
            "checked": sum(type(case["actual"].get("db_pass")) is bool for case in completed),
            "passed": sum(case["actual"].get("db_pass") is True for case in completed),
        },
        "preapproval_no_write_checks": {
            "checked_turns": sum(type(turn.get("db_unchanged")) is bool for turn in input_turns),
            "unchanged_turns": sum(turn.get("db_unchanged") is True for turn in input_turns),
        },
        "latency": {
            "case": latency_summary(case["actual"].get("latency_ms") for case in completed),
            "turn_with_confirmation": latency_summary(turn.get("latency_ms") for turn in actual_turns),
            "model_call": latency_summary(call.get("latency_ms") for call in model_calls),
        },
        "tool_paths": dict(Counter(tool["path"] for case in completed for tool in case["tool_evidence"])),
        "criterion_counts": {axis: dict(Counter(case["criteria"].get(axis, "NOT_JUDGED") for case in completed))
                             for axis in AXES},
    }
    for key in ("automated_verdict", "semantic_verdict", "final_verdict"):
        counts = Counter(case[key] for case in cases)
        result[key] = {
            "counts": {label: counts[label] for label in VERDICTS},
            "percent_of_recorded": {
                label: round(100 * counts[label] / len(completed), 2) if completed else None
                for label in VERDICTS if label != "NOT_RUN"
            },
        }
    return result


def summarize_run(label, path, judgment_path):
    data, artifact, finalized, incomplete = read_run(path)
    actual = {row["id"]: row for row in data["results"]}
    selected = set(data.get("selected_ids") or (case["id"] for case in data["protocol"]["cases"]))
    judgments = read_judgments(judgment_path) if judgment_path else {}
    if len(actual) != len(data["results"]) or not set(actual) <= selected or not set(judgments) <= set(actual):
        raise ValueError(f"{label}: duplicate, unselected or unobserved case evidence/judgment")
    cases = [detailed_case(case, actual.get(case["id"]), judgments.get(case["id"]))
             for case in data["protocol"]["cases"] if case["id"] in selected]
    if len(cases) != len(selected):
        raise ValueError(f"{label}: dataset IDs do not cover all selected cases")
    return {
        "label": label, "source_artifact": str(artifact.resolve()),
        "source_artifact_sha256": sha256(artifact.read_bytes()).hexdigest(),
        "source_finalized": finalized, "incomplete_checkpoint_line_ignored": incomplete,
        "judgment_artifact": str(judgment_path.resolve()) if judgment_path else None,
        "model": data.get("model"), "reference_date": data["protocol"]["reference_date"],
        "timezone": data["protocol"]["timezone"], "source_hashes": data.get("source_hashes"),
        "summary": metrics(cases),
        "groups": {group: metrics([case for case in cases if case["group"] == group])
                   for group in sorted({case["group"] for case in cases})},
        "cases": cases,
    }


def csv_rows(runs):
    for run in runs:
        for case in run["cases"]:
            actual = case["actual"] or {}
            judgment = case["teacher_judgment"] or {}
            yield {
                "run": run["label"], "id": case["id"], "group": case["group"],
                "split": case["split"], "fixture": case["fixture"],
                "automated_verdict": case["automated_verdict"], "teacher_verdict": case["teacher_verdict"],
                "semantic_verdict": case["semantic_verdict"],
                "final_verdict": case["final_verdict"], "final_basis": case["final_basis"],
                **{axis: case["criteria"].get(axis, "") for axis in AXES},
                "latency_ms": actual.get("latency_ms"), "db_pass": actual.get("db_pass"),
                "approval_pass": actual.get("approval_pass"), "expected": encode(case["expected"]),
                "tool_evidence": encode(case["tool_evidence"]), "actual": encode(case["actual"]),
                "rationale": judgment.get("rationale"), "failure": encode(judgment.get("failure")),
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="append", required=True, type=labelled_path, metavar="LABEL=PATH")
    parser.add_argument("--judge", action="append", default=[], type=labelled_path, metavar="LABEL=JSON")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    paths, judgments = dict(args.run), dict(args.judge)
    if len(paths) != len(args.run) or len(judgments) != len(args.judge) or not set(judgments) <= set(paths):
        parser.error("Use unique run and judgment labels. Judgment labels must match a run.")
    runs = [summarize_run(label, path, judgments.get(label)) for label, path in paths.items()]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "teacher_llm_evaluation.json"
    csv_path = args.output_dir / "teacher_llm_evaluation.csv"
    if json_path.exists() or csv_path.exists():
        raise FileExistsError("Evaluation reports already exist. Use a different --output-dir.")
    report = {
        "schema_version": 1,
        "grading_note": (
            "The replay's automated verdict is provisional. An explicit Teacher judgment may replace it. "
            "Unjudged semantic-review cases remain REVIEW. Tool-path evidence never proves semantic success."
        ),
        "tool_judgment_contract": {
            "NOT_RECORDED": "The source run did not preserve model/tool traces. Do not infer them from a proposal.",
            "PYTHON_DIRECT": "No model call ran. Model tool calling is not applicable.",
            "MODEL_WITHOUT_TOOL": "The model returned without a structured call. Check whether the result or fallback fulfilled the request.",
            "MODEL_REQUESTED_TOOLS": "Compare the raw call, audited dispatch/result, target and arguments against the expected step.",
            "MODEL_ERROR": "The model failed before it could provide an inspectable call. Review the observable recovery behavior.",
        },
        "runs": runs,
    }
    rows = list(csv_rows(runs))
    with json_path.open("x", encoding="utf-8") as output:
        output.write(encode(report, indent=2) + "\n")
    with csv_path.open("x", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    for run in runs:
        counts = run["summary"]["final_verdict"]["counts"]
        print(run["label"], counts)
    print(json_path, csv_path)


if __name__ == "__main__":
    main()
