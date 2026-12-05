from app.models import Order


def total(order: Order):
    """Total amount for an order."""
    amount = 0.0
    for item in order.items:
        amount += item.quantity * item.unit_price * 1.0
    return amount
