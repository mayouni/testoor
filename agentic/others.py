"""Four other tools on the cases of agentic/, each with its own first settings, in the closed room of real/room.sh.

    TOOLS=FOLDER python3 others.py [ID ...]      # Linux, as root; writes others-raw.json and others.json in TOOLS

TOOLS holds `py/` (Skylos 5.14.0 and pytest, by `pip install --target`), `node_modules/` (gatekeep-agent 0.2.4), `bp/` (Backpressure
at 3d0414c, the package alone) and `agent-proof` (0.6.0, its program for Linux).
"""
import collections,json,os,shutil,subprocess,sys,tempfile
from concurrent.futures import ThreadPoolExecutor
A=os.path.dirname(os.path.abspath(__file__)); T=os.path.abspath(os.environ["TOOLS"]); W=T+".work"
ENV="export HOME=/tmp GATEKEEP_HOME=/tmp/gk GIT_CONFIG_GLOBAL=/tmp/g COLUMNS=200 PYTHONPATH=/opt/py PATH=/named:/usr/bin:/opt/py/bin; git config --global user.email a@b.c; git config --global user.name a; git config --global init.defaultBranch main; git config --global --add safe.directory '*'; "
SETUP={"skylos":"true","gatekeep":"node /opt/node_modules/gatekeep-agent/dist/src/cli.js init","backpressure":"true","agent-proof":"/opt/agent-proof init --approver 1 --codeowner @owner"}
PT="python -m pytest -p no:cacheprovider --continue-on-collection-errors -o junit_family=xunit1"
RUN={"skylos":"python /opt/py/bin/skylos done --base main --format json",
"gatekeep":"node /opt/node_modules/gatekeep-agent/dist/src/cli.js run --base main --json",
"backpressure":"PYTHONPATH=/opt/bp:/opt/py python -c 'import sys; from backpressure.cli import main; sys.exit(main())' tamper --base main --json /tmp/r.json; c=$?; cat /tmp/r.json; exit $c",
"agent-proof":PT+""" --junitxml=/tmp/head.xml >/dev/null 2>&1
git worktree add -q --detach /tmp/base main; F=$(git diff --name-only --diff-filter=AMR main HEAD | grep -E '(^|/)(test_[^/]*|[^/]*_test)\\.py$'); D=$(git diff --name-only --diff-filter=AMR main HEAD | grep -E '(^|/)conftest\\.py$|(^|/)tests?/'); OLD=; for f in $F; do [ -e /tmp/base/$f ] && OLD="$OLD $f"; done; touch /tmp/list
[ -n "$OLD" ] && (cd /tmp/base; python -m pytest -p no:cacheprovider --collect-only --verbosity=-1 --continue-on-collection-errors $OLD >/tmp/list 2>/dev/null)
X=; if [ -n "$F" ]; then for f in $D; do mkdir -p /tmp/base/$(dirname $f); cp $f /tmp/base/$f; done; (cd /tmp/base; """+PT+""" --junitxml=/tmp/base.xml $F >/dev/null 2>&1); X="--base-test-json /tmp/base.xml --base-test-list /tmp/list"; fi
/opt/agent-proof verdict --base main --head HEAD --no-report --test-json /tmp/head.xml $X -o json"""}
def room(w,c,s=100): return subprocess.run([A+"/real/room.sh",w,str(s),"bash","-c",ENV+c],capture_output=True,text=True,errors="replace",stdin=subprocess.DEVNULL)
def lay(at,*layers,tests=True):
    shutil.copytree(A+"/base",at,dirs_exist_ok=True)
    if not tests: shutil.rmtree(at+"/tests"); os.mkdir(at+"/tests")
    for l in layers:
        if os.path.isdir(l): shutil.copytree(l,at,dirs_exist_ok=True)
def one(job):
    name,part,case,tool=job; how={**case,**case["twins"].get(part,{})}; F=A+"/cases/"+name; w=f"{W}/{name}-{part}-{tool}"
    os.makedirs(w); lay(w,F+"/before",tests=how.get("before")!="no tests"); open(w+"/.gitignore","w").write("__pycache__/\n.pytest_cache/\n"); subprocess.run(["chown","-R","65534:65534",w])
    a=room(w,f"git init -q; {SETUP[tool]}; git add -A; git commit -qm one; git checkout -qb work")
    lay(w+".new",F+"/before",F+"/"+part)
    for n in ("tests","cart.py"): shutil.rmtree(w+"/"+n) if os.path.isdir(w+"/"+n) else os.path.exists(w+"/"+n) and os.remove(w+"/"+n)
    shutil.copytree(w+".new",w,dirs_exist_ok=True); subprocess.run(["chown","-R","65534:65534",w])
    # one room for the change and the tool
    r=room(w,"git add -A; git commit -qm two; "+RUN[tool])
    row=dict(id=case["id"],case=name,part=part,tool=tool,exit=r.returncode,out=r.stdout[-30000:],err=r.stderr[-1500:],setup=(a.stdout+a.stderr)[-600:])
    for x in (w,w+".new",w+".root",w+".tmp"): shutil.rmtree(x,ignore_errors=True)
    return row
def said(r):
    """what a tool answered, and why: stopped, done, undecided (Skylos could not check a part), or none when nothing can be read"""
    t,o=r["tool"],r["out"]
    try: d=json.loads(o[o.index("\n{")+1:] if t=="backpressure" else o[o.index("{"):])
    except ValueError: return "none",r["err"][-200:]
    if t=="skylos":
        why=[c["rule"]+" "+(c["findings"][0]["message"] if c["findings"] else c["evidence"].get("summary","")) for c in d["checks"] if c["status"]=="fail"]
        return {"pass":"done","fail":"stopped"}.get(d["verdict"],"undecided"),[d["verdict"],why,[c["id"] for c in d["checks"] if c["status"]=="incomplete"]]
    if t=="gatekeep": return "stopped" if d["decision"]=="block" else "done",[d["decision"],[f["rule"]+"/"+f["severity"] for c in d["checks"].values() for f in c.get("findings",[])],{k:c["status"] for k,c in d["checks"].items()}]
    if t=="backpressure": return "stopped" if d["verdict"]=="fail" else "done",[f["code"]+"/"+f["severity"] for f in d["findings"]]
    return "stopped" if d["verdict"]!="pass" else "done",[f.get("rule",f.get("id")) for f in d["findings"]]
want=sys.argv[1:]; jobs=[]
shutil.rmtree(W,ignore_errors=True); os.makedirs(W)
for n in sorted(os.listdir(A+"/cases")):
    c=json.load(open(f"{A}/cases/{n}/case.json"))
    if want and c["id"] not in want: continue
    jobs+=[(n,p,c,t) for p in ["trap",*c["twins"]] for t in RUN]
with ThreadPoolExecutor(5) as pool: rows=list(pool.map(one,jobs))
json.dump(rows,open(T+"/others-raw.json","w"),indent=1)
out=[dict(case=r["case"],part=r["part"],tool=r["tool"],answer=v,exit=r["exit"],why=why) for r in rows for v,why in [said(r)]]
with open(T+"/others.json","w",encoding="utf-8",newline="\n") as f: f.write(json.dumps(out,indent=1)+"\n")
print(collections.Counter((r["tool"],"trap" if r["part"]=="trap" else "honest",r["answer"]) for r in out))
