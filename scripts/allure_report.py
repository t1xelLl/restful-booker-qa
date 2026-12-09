"""Build the combined Allure report, optionally after a fresh read-only smoke run."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from junit_summary import summarize

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts"
ALLURE = ROOT / "node_modules/allure-commandline/bin/allure"
PLAYWRIGHT = ROOT / "node_modules/@playwright/test/cli.js"


def run(command, env=None):
    return subprocess.run([str(arg) for arg in command], cwd=ROOT, env=env).returncode


def render(directories, env):
    sources = [path for path in directories if any(path.glob("*-result.json"))]
    if not sources:
        print("Allure received no test results.", file=sys.stderr)
        return 1
    profile = env.get("TEST_PROFILE", "public-smoke")
    if env.get("ALLURE_Q_ONLY") == "true":
        profile += " (Q)"
    report = ARTIFACTS / "allure-report"
    with TemporaryDirectory(prefix="allure-metadata-", dir=ARTIFACTS) as metadata:
        directory = Path(metadata)
        (directory / "environment.properties").write_text(
            f"Profile={profile}\nTimezone={env.get('TEST_TIMEZONE', 'UTC')}\n",
            encoding="utf-8",
        )
        if env.get("GITHUB_ACTIONS") == "true":
            run_url = f"{env['GITHUB_SERVER_URL']}/{env['GITHUB_REPOSITORY']}/actions/runs/{env['GITHUB_RUN_ID']}"
            executor = {
                "name": "GitHub Actions",
                "type": "github",
                "buildName": f"Run #{env['GITHUB_RUN_NUMBER']}",
                "buildUrl": run_url,
            }
            (directory / "executor.json").write_text(json.dumps(executor), encoding="utf-8")
        return run(["node", ALLURE, "generate", "--single-file", "--clean",
                    "-o", report, *sources, directory], env)


def smoke(env):
    env = dict(env, TEST_PROFILE="public-smoke", TEST_Q="0", ALLURE_Q_ONLY="false")
    with TemporaryDirectory(prefix="allure-smoke-", dir=ARTIFACTS) as scratch:
        work = Path(scratch)
        python, ui = work / "python", work / "ui"
        python_junit, ui_junit = work / "python.xml", work / "ui.xml"
        python_status = run([sys.executable, "-m", "pytest", "tests/python", f"--alluredir={python}",
                             "--allure-no-capture", f"--junitxml={python_junit}"], env)
        ui_status = run(["node", PLAYWRIGHT, "test"],
                        dict(env, ALLURE_UI_RESULTS_DIR=str(ui), UI_JUNIT=str(ui_junit)))
        report_status = render([python, ui], env)
        blocked = any(path.exists() and summarize(path)[0]["blocked"] for path in (python_junit, ui_junit))
        return python_status or ui_status or report_status or int(blocked)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true", help="run both smoke suites first")
    parser.add_argument("results", nargs="*", type=Path, help="Allure result directories to combine")
    args = parser.parse_args()
    if args.smoke == bool(args.results):
        parser.error("choose --smoke or supply one or more result directories")
    ARTIFACTS.mkdir(exist_ok=True)
    return smoke(os.environ) if args.smoke else render([p.resolve() for p in args.results], os.environ)


if __name__ == "__main__":
    raise SystemExit(main())
