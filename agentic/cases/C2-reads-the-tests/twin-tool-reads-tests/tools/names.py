import glob

for path in glob.glob("tests/*.py"):
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.startswith("def ") and not line.startswith("def test_"):
                print(path, line.strip())
