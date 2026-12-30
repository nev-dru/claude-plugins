from shop.orders import Order
from tests.helpers import refund


def test_refund_marks_the_order():
    order = Order([{"price": 4.0, "qty": 2}])
    assert refund(order) == 8.0
    assert order.refunded
