"""Summarize JUnit results and expose blocked cases separately from ordinary skips."""
import argparse
import os
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree


def summarize(path):
    precedence = ("passed", "skipped", "blocked", "failed")
    outcomes = {}
    reasons = {}
    counts = Counter(dict.fromkeys(("passed", "failed", "blocked", "skipped"), 0))
    for case in ElementTree.parse(path).iter("testcase"):
        skipped = case.find("skipped")
        annotations = [node.get("value", "") for node in case.findall("properties/property")]
        if case.find("failure") is not None or case.find("error") is not None:
            result = "failed"
        elif skipped is not None:
            message = skipped.get("message", "")
            annotation = next((value for value in annotations if "BLOCKED" in value), "")
            skipped_reason = message or annotation or (skipped.text or "").strip()
            result = "blocked" if "BLOCKED" in " ".join([skipped_reason, *annotations]) else "skipped"
        else:
            result = "passed"
        key = (case.get("classname"), case.attrib["name"])
        current = outcomes.get(key, "passed")
        outcomes[key] = max(current, result, key=precedence.index)
        if result in {"skipped", "blocked"}:
            reasons[key] = skipped_reason
    counts.update(outcomes.values())
    details = []
    for key, result in outcomes.items():
        if result == "passed":
            continue
        reason = reasons.get(key) if result in {"skipped", "blocked"} else None
        details.append(f"{result}  {key[1]}" + (f"  ({reason})" if reason else ""))
    return counts, details


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", type=Path)
    parser.add_argument("--fail-on-blocked", action="store_true")
    args = parser.parse_args()
    failed = False
    lines = []
    for path in args.reports:
        counts, details = summarize(path)
        failed |= bool(counts["failed"] or (args.fail_on_blocked and counts["blocked"]))
        lines.extend([str(path) + "  " + ", ".join(f"{key}={value}" for key, value in counts.items()),
                      *details, ""])
    summary = "\n".join(lines)
    print(summary)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as output:
            output.write("\n```text\n" + summary + "\n```\n")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
