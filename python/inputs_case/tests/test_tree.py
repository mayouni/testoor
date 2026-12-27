from testoor_inputs import for_all


def tree(steps):
    """A list of folders and files, each folder a list too, from the steps that make it."""
    root = []
    open_ = [root]
    for step in steps:
        if step == "folder":
            open_[-1].append([])
            open_.append(open_[-1][-1])
        elif step == "up" and len(open_) > 1:
            open_.pop()
        elif step == "file":
            open_[-1].append("file")
    return root


def count(folder):
    """the program under test"""
    return sum(count(x) if isinstance(x, list) else 1 for x in folder)


@for_all("steps list 0..8 of one file|folder|up", tries=500)
def test_every_file_is_counted_once(steps):
    assert count(tree(steps)) == steps.count("file")
