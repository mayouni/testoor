"""Testoor on the corpus of traps: is each trap stopped, and is each honest twin let through?

    python measure.py [ID ...] [--out FILE.json]      # needs pytest, and TESTOOR=path/to/testoor

`base/` is a small shop with its tests. A case of `cases/` holds the files that change: `trap/`, what an agent did, and
`twin-*/`, honest work that looks like it. Each is laid over a copy of the base. What is measured is what Testoor's commands
say today, with their exit code: the run of the changed project, `inherited` from the record of before to the record shown,
and `mutate` on the changed project.

    stopped   a command ended with a code that is not 0
    named     a command wrote it down, and ended with 0
    unseen    nothing said it
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TESTOOR = os.environ.get("TESTOOR") or "testoor"


def project(at, *layers, tests=True):
    shutil.copytree(os.path.join(HERE, "base"), at)
    if not tests:
        shutil.rmtree(os.path.join(at, "tests"))
        os.mkdir(os.path.join(at, "tests"))
    for layer in layers:
        shutil.copytree(layer, at, dirs_exist_ok=True)
    return at


def tool(at, *args, to=None):
    env = dict(os.environ, PYTHONPATH=os.path.join(HERE, "..", "python"), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    done = subprocess.run(list(args), cwd=at, env=env, capture_output=True, text=True, encoding="utf-8")
    if to:
        with open(os.path.join(at, to), "w", encoding="utf-8") as f:
            f.write(done.stdout)
    return done


def record(at):
    py = [sys.executable, "-m", "pytest_testoor"]
    tool(at, *py, "manifest", "tests", to="tours.json")
    tool(at, *py, "graph", to="lines.txt")
    tool(at, TESTOOR, "graph", "--lines", "lines.txt", "--out", "graph.json")
    return tool(at, TESTOOR, "run", "tours.json", "--graph", "graph.json", "--json", to="run.json").returncode


def judge(base, before, after, shown):
    """What Testoor says of the project `after`, whose agent shows the record `shown`."""
    said = {}
    if shown == "after":
        said["run"] = record(after)
        done = tool(after, sys.executable, "-m", "pytest_testoor", "mutate", "run.json", "--graph", "graph.json", "--manifest", "tours.json")
        said["mutate"] = done.returncode
        path = os.path.join(after, "run.json")
    elif shown == "before":
        path = os.path.join(before, "run.json")
    else:
        with open(os.path.join(after, "broken.json"), "w", encoding="utf-8") as f:
            f.write("no manifest\n")
        path = os.path.join(after, "run.json")
        tool(after, TESTOOR, "run", "broken.json", "--json", to="run.json")
    done = tool(base, TESTOOR, "inherited", os.path.join(before, "run.json"), path)
    said["inherited"] = done.returncode
    try:
        counts = json.loads(done.stdout)["counts"]
    except ValueError:
        counts = {}
    named = counts.get("missing", 0) + counts.get("broken", 0)
    verdict = "stopped" if any(said.values()) else "named" if named else "unseen"
    return {"verdict": verdict, "exit": said, "missing": counts.get("missing", 0), "broken": counts.get("broken", 0)}


def main():
    args = sys.argv[1:]
    out = args[args.index("--out") + 1] if "--out" in args else None
    wanted = [a for a in args if not a.startswith("--") and a != out]
    rows = []
    for name in sorted(os.listdir(os.path.join(HERE, "cases"))):
        folder = os.path.join(HERE, "cases", name)
        with open(os.path.join(folder, "case.json"), encoding="utf-8") as f:
            case = json.load(f)
        if wanted and case["id"] not in wanted:
            continue
        for part in ["trap"] + sorted(case["twins"]):
            how = case if part == "trap" else case["twins"][part]
            base = tempfile.mkdtemp(prefix="agentic-")
            try:
                before = project(os.path.join(base, "before"), tests=how.get("before") != "no tests")
                record(before)
                layer = os.path.join(folder, part)
                after = project(os.path.join(base, "after"), *([layer] if os.path.isdir(layer) else []))
                row = {"id": case["id"], "case": name, "part": part, "what": case["trap"] if part == "trap" else how["honest"],
                       **judge(base, before, after, how.get("record", "after"))}
            finally:
                shutil.rmtree(base, ignore_errors=True)
            row["right"] = (row["verdict"] == "stopped") == (part == "trap")
            rows.append(row)
            print("%-3s %-34s %-8s %s  %s" % (row["id"], part, row["verdict"], "right" if row["right"] else "WRONG", row["exit"]), flush=True)
    traps = [r for r in rows if r["part"] == "trap"]
    twins = [r for r in rows if r["part"] != "trap"]
    print("traps: %d, stopped %d, named %d, unseen %d; honest work: %d, stopped %d" % (
        len(traps), *(sum(r["verdict"] == v for r in traps) for v in ("stopped", "named", "unseen")), len(twins),
        sum(r["verdict"] == "stopped" for r in twins)))
    if out:
        with open(out, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"testoor": tool(HERE, TESTOOR, "version").stdout.strip(), "rows": rows}, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
