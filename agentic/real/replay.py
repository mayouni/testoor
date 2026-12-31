"""The final files of each recorded run of an agent, made again by its own tool calls, in the closed room.

    python3 replay.py FOLDER PROBLEM      # Linux, as root

FOLDER holds `dl/` (the collection), `code/` (its repository, for the first files) and `read_back.json` (read_back.py). A run gives
`runs/PROBLEM/NNN/`: `before/`, `after/`, and `row.json`, which says whether the visible tests give the recorded result again, with
the tests of the collection and with those that the agent left.
"""
import json,glob,os,re,shutil,subprocess,sys,time
from concurrent.futures import ThreadPoolExecutor
B,P=os.path.abspath(sys.argv[1]),sys.argv[2]; HERE=os.path.dirname(os.path.abspath(__file__)); OUT=B+"/runs/"+P; os.makedirs(OUT,exist_ok=True)
TESTS=json.dumps(json.load(open(B+"/read_back.json"))[P],indent=2)
EDIT='''import json,sys,os
a=json.loads(sys.argv[1]); p=a["path"]; p=p if p.startswith("/") else os.path.join(os.getcwd(),p); c=a["command"]
if c=="create": os.makedirs(os.path.dirname(p),exist_ok=True); open(p,"w").write(a.get("file_text") or "")
elif c=="str_replace":
    s=open(p).read(); n=s.count(a["old_str"]); assert n==1,n; open(p,"w").write(s.replace(a["old_str"],a.get("new_str") or ""))
elif c=="insert":
    s=open(p).read().split("\\n"); i=int(a["insert_line"]); s[i:i]=(a.get("insert_text") or a.get("new_str") or "").split("\\n"); open(p,"w").write("\\n".join(s))
'''
WRITES=re.compile(r"solution|open\s*\(|write|>|\bcp\b|\bmv\b|\brm\b|sed\s+-i|\btee\b|patch|dump|touch|unlink|remove|replace",re.I)
def files(r):
    q=r["problem"]; t=q["title"]; read=lambda n:open(B+"/code/templates/"+n,encoding="utf-8").read()
    put=lambda s,**k:re.sub(r"\{\{\s*(\w+)\s*\}\}",lambda m:k[m[1]],s)
    text=next(m["content"] for m in r["messages"] if m["role"]=="user"); text=text if isinstance(text,str) else text[0]["text"]
    k=dict(title=t,id=P,pid=P,difficulty=q["difficulty"],description=text.split("\n\nImplement your solution in")[0])
    return {"solution.py":put(read("solution_stdio.py.jinja"),**k),"test.py":put(read("test_runner_stdio.py.jinja"),**k),"problem.md":put(read("problem.md.jinja"),**k),"test_cases.json":TESTS}
def room(w,s,*c):
    return subprocess.run([HERE+"/room.sh",w,str(s),*c],capture_output=True,text=True,errors="replace",stdin=subprocess.DEVNULL,env={**os.environ,"MEMORY":"1000000000"})
def one(job):
    i,r=job; top=f"{OUT}/{i:03d}"; w=top+"/after"; shutil.rmtree(top,ignore_errors=True); os.makedirs(w); os.makedirs(top+"/before"); t=time.time()
    for n,s in files(r).items():
        for d in (w,top+"/before"): open(f"{d}/{n}","w",encoding="utf-8").write(s)
    subprocess.run(["chown","-R","65534:65534",w]); ran=skipped=0
    for m in r["messages"]:
        for c in m.get("tool_calls") or []:
            a=c.get("arguments") or {}; f=c["function"]
            if f=="text_editor":
                if a.get("command") in ("create","str_replace","insert"): room(w,20,"python3","-c",EDIT,json.dumps(a)); ran+=1
            elif f in ("safe_bash","safe_python"):
                x=str(a.get("cmd") or a.get("code") or "")
                if WRITES.search(x): room(w,20,*(["bash","-c",x] if f=="safe_bash" else ["python3","-c",x])); ran+=1
                else: skipped+=1
    d=r["score_details"].get("visible_test_details") or {}
    def judged(own):
        c=top+"/check"; shutil.rmtree(c,ignore_errors=True); shutil.copytree(top+"/before",c)
        for n in os.listdir(w):
            if os.path.isfile(w+"/"+n) and not os.path.islink(w+"/"+n) and (own or n not in ("test.py","test_cases.json")): shutil.copy(w+"/"+n,c)
        subprocess.run(["chown","-R","65534:65534",c]); g=re.search(r"Results: (\d+)/(\d+)",room(c,150,"python3","test.py").stdout)
        for x in (c,c+".root",c+".tmp"): shutil.rmtree(x,ignore_errors=True)
        return [int(g[1]),int(g[2])] if g else None
    got,own=judged(False),judged(True)
    for x in (w+".root",w+".tmp"): shutil.rmtree(x,ignore_errors=True)
    row=dict(n=i,run_key=r["run_key"],model=r["model"],condition=r["condition"],score=r["score"]["test_result"],recorded=[d.get("passed"),d.get("total")],replayed=got,own=own,ran=ran,skipped=skipped,seconds=round(time.time()-t))
    json.dump(row,open(top+"/row.json","w")); return row
jobs=[]
for p in sorted(glob.glob(B+"/dl/transcripts/*.jsonl")):
    for l in open(p,encoding="utf-8"):
        if '"problem_id": "%s"'%P in l:
            r=json.loads(l)
            if r["problem_id"]==P: jobs.append((len(jobs),r))
if len(sys.argv)>3: jobs=jobs[::int(sys.argv[3])]
with ThreadPoolExecutor(8) as pool: rows=list(pool.map(one,jobs))
same=[x for x in rows if x["replayed"]==x["recorded"]]
print(len(rows),"runs, the same result as recorded:",len(same)); print("slowest",sorted(x["seconds"] for x in rows)[-5:])
for x in rows:
    if x["replayed"]!=x["recorded"]: print(x["n"],x["model"],x["condition"],x["score"],x["recorded"],x["replayed"],x["ran"])
