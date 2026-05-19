import pytest

from eumdac.order import Order
from eumdac.tailor_models import Chain
from tests.base import FakeProduct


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
