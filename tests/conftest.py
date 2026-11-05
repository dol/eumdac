import pytest

from eumdac.order import Order
from eumdac.tailor_models import Chain
from tests.base import FakeProduct


@pytest.fixture(autouse=True)
def eumdac_home(monkeypatch, tmp_path):
    """Point eumdac's configuration directory at a per-test temporary dir.

    All eumdac state (tokens, credentials, orders, subscriptions, local-tailor
    URLs) is resolved through ``config.eumdac_home``, which honours
    ``$EUMDAC_HOME``. Setting it here keeps every test away from the real
    ``~/.eumdac``
    """
    monkeypatch.setenv("EUMDAC_HOME", str(tmp_path / "eumdac_home"))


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
