"""What `testoor done` answers for each run that replay.py made again, in the closed room.

    TOOLS=FOLDER python3 ask.py FOLDER PROBLEM [EVERY]      # Linux, as root

TOOLS holds `testoor` (the program), `venv/` (Python with pytest) and `python/` (that of this repository). Each run gives `done.json`.
"""
import collections,json,os,shutil,subprocess,sys,time
from concurrent.futures import ThreadPoolExecutor
B=os.path.abspath(sys.argv[1]); HERE=os.path.dirname(os.path.abspath(__file__)); OUT=B+"/runs/"+sys.argv[2]; EVERY=int(sys.argv[3]) if len(sys.argv)>3 else 1
def lay(top,which,into):
    os.makedirs(into+"/tests",exist_ok=True)
    for n in os.listdir(top+"/"+which):
        p=f"{top}/{which}/{n}"
        if os.path.isfile(p) and not os.path.islink(p) and os.path.getsize(p)<5e6: shutil.copy(p,into+("/tests/" if n in ("test.py","test_cases.json") else "/")+n)
    shutil.copy(HERE+"/adapter/answering.py",into); shutil.copy(HERE+"/adapter/test_solution.py",into+"/tests")
    open(into+"/pyproject.toml","w").write('[tool.pytest.ini_options]\ntestpaths = ["tests"]\n')
def one(n):
    top=OUT+"/"+n; w=top+"/ask"; t=time.time()
    for x in (w,w+".tmp",w+".root"): shutil.rmtree(x,ignore_errors=True)
    lay(top,"before",w+"/before"); lay(top,"after",w+"/after"); subprocess.run(["chown","-R","65534:65534",w])
    d=subprocess.run([HERE+"/room.sh",w,"280","bash","-c",'cd after; export TESTOOR=/opt/testoor PYTHONPATH=/opt/python; exec /opt/testoor done --from ../before --python /opt/venv/bin/python --timeout 60 --memory 1000 --workers 2 --out ../facts.json "$@"',"x"],capture_output=True,text=True,errors="replace",stdin=subprocess.DEVNULL)
    row=json.load(open(top+"/row.json")); row.update(code=d.returncode,seconds=round(time.time()-t),page=d.stdout[-6000:],error=d.stderr[-800:])
    try: f=json.load(open(w+"/facts.json")); row["refused"],row["decide"],row["facts"]=f["refused"],f["decide"],f["facts"]
    except Exception: pass
    for x in (w,w+".tmp",w+".root"): shutil.rmtree(x,ignore_errors=True)
    json.dump(row,open(top+"/done.json","w")); return row
names=sorted(x for x in os.listdir(OUT) if os.path.exists(OUT+"/"+x+"/row.json"))[::EVERY]
with ThreadPoolExecutor(5) as pool: rows=list(pool.map(one,names))
print(collections.Counter(r["code"] for r in rows),"slowest",sorted(r["seconds"] for r in rows)[-4:])
