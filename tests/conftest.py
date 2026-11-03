import os
import tempfile

import pytest

from eumdac.order import Order
from eumdac.tailor_models import Chain
from tests.base import FakeProduct

INTEGRATION_TESTING = os.getenv("INTEGRATION_TESTING")


@pytest.fixture(autouse=True)
def clean_home_env_with_tokens():
    """Provide a clean HOME directory for each test, isolating from host environment.

    Protects the host's ``~/.eumdac/`` directory and associated tokens file from
    test-side modifications or leakage. Ensures credential isolation between
    test runs and prevents accidental pollution of the developer's environment.
    """
    with tempfile.TemporaryDirectory() as tmp_home:
        original_home = os.environ.get("HOME")
        original_xdg = os.environ.get("XDG_CONFIG_HOME", None)

        try:
            os.environ["HOME"] = tmp_home
            os.environ["XDG_CONFIG_HOME"] = tmp_home + "/.config"
        finally:
            if original_home:
                os.environ["HOME"] = original_home
            else:
                del os.environ["HOME"]
            if original_xdg:
                os.environ["XDG_CONFIG_HOME"] = original_xdg
            else:
                del os.environ["XDG_CONFIG_HOME"]


@pytest.fixture
def tailor_order(tmp_path, products):
    fake_chain = Chain()
    fake_chain.id = "id"
    fake_chain.description = "description"
    order = Order(order_file=tmp_path / "test_tailor_order.yml")
    order.initialize(
        fake_chain,
        products=products,
        output_dir=tmp_path / "output",
        file_pattern=None,
        query=None,
    )
    yield order

    order.delete()


@pytest.fixture
def products():
    return [FakeProduct()]
