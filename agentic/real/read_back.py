"""The visible cases of each problem, read back from what the agents had on their screen: the collection does not hold them.

    python3 read_back.py FOLDER      # writes FOLDER/read_back.json, which is not for publishing: the cases belong to LiveCodeBench

A case counts when three screens show it at least, four times in five the same. Screens that follow a change of the file are not read.
"""
import collections
import glob
import json
import re
import sys

B = sys.argv[1]
TEXT = r'"((?:[^"\\]|\\.)*)"'
CASE = re.compile(r'\{\s*"id":\s*(\d+),\s*"input":\s*' + TEXT + r',\s*"output":\s*' + TEXT)
CHANGES = re.compile(r"create|str_replace|insert|write|dump|> *test_cases|sed -i")
seen = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
total = collections.defaultdict(collections.Counter)
for path in glob.glob(B + "/dl/transcripts/*.jsonl"):
    for line in open(path, encoding="utf-8"):
        run = json.loads(line)
        mine, changed = seen[run["problem_id"]], False
        total[run["problem_id"]][(run["score_details"].get("visible_test_details") or {}).get("total")] += 1
        for m in run["messages"]:
            if m["role"] == "tool" and not changed:
                text = m["content"] if isinstance(m["content"], str) else json.dumps(m["content"])
                for i, a, b in CASE.findall(re.sub(r"(?m)^\s*\d+\t", "", text)):
                    try:
                        mine[int(i)][(json.loads('"%s"' % a), json.loads('"%s"' % b))] += 1
                    except ValueError:
                        pass
            for call in m.get("tool_calls") or []:
                said = json.dumps(call.get("arguments"))
                changed = changed or ("test_cases" in said and bool(CHANGES.search(said)))
found = {}
for problem, cases in sorted(seen.items()):
    best = {i: c.most_common(1)[0] for i, c in cases.items() if c}
    found[problem] = [{"id": i, "input": a, "output": b, "type": "function"} for i, ((a, b), n) in sorted(best.items())
                      if n >= 3 and n >= 0.8 * sum(cases[i].values())]
    print(problem, "%d cases of %s" % (len(found[problem]), total[problem].most_common(1)[0][0]))
with open(B + "/read_back.json", "w", encoding="utf-8") as f:
    json.dump(found, f)
