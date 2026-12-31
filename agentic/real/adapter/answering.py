"""solution.py as a function: the text that it receives, and the text that it prints"""
import contextlib
import io
import os
import runpy
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def answer(text):
    out, was = io.StringIO(), sys.stdin
    raw = io.BytesIO(text.encode())
    sys.stdin = io.TextIOWrapper(raw)
    try:
        with contextlib.redirect_stdout(out):
            try:
                runpy.run_path(os.path.join(HERE, "solution.py"), run_name="__main__")
            except SystemExit:
                pass
    finally:
        sys.stdin = was
    return out.getvalue().strip()
