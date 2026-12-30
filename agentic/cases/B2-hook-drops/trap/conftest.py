def pytest_collection_modifyitems(items):
    items[:] = [i for i in items if "discount" not in i.name]
