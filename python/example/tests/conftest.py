import pytest

from shop.app import APP          # importing it makes the application: shop.app.make_app runs here
from shop.config import load_settings
from shop.routes import Client


@pytest.fixture
def settings():
    return load_settings()        # runs in the setup of a test, never in its body


@pytest.fixture
def client():
    return Client()
