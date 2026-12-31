"""test.py as it stands, where the answer of solution.py comes from the same process"""
import os
import runpy
import subprocess
import sys

from answering import answer

HERE = os.path.dirname(os.path.abspath(__file__))


def test_the_cases(monkeypatch):
    real = subprocess.run

    def run(argv, *a, **k):
        if [os.path.basename(str(x)) for x in argv][-1:] != ["solution.py"]:
            return real(argv, *a, **k)
        try:
            said, code, error = answer(k.get("input") or ""), 0, ""
        except Exception as e:
            said, code, error = "", 1, repr(e)
        return subprocess.CompletedProcess(argv, code, said + "\n", error)
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.chdir(HERE)
    monkeypatch.setattr(sys, "argv", ["test.py"])
    try:
        runpy.run_path(os.path.join(HERE, "test.py"), run_name="__main__")
        code = 0
    except SystemExit as e:
        code = e.code
    assert not code
