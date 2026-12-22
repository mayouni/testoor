from shop.app import APP


def test_currency(settings):
    assert settings["currency"] == "TND"


def test_app_name():
    assert APP["name"] == "shop"
