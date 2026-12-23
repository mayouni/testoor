import subprocess
import sys


def test_another_process():
    assert subprocess.run([sys.executable, "-c", "import calc; calc.half(4)"]).returncode == 0
