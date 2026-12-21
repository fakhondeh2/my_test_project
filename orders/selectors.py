"""توابع «خواندن» سفارش. هیچ‌چیز را تغییر نمی‌دهند."""
from .models import Order


def get_user_order(*, order_id, user):
    """سفارش را فقط اگر مال همین کاربر باشد برمی‌گرداند، وگرنه None."""
    return Order.objects.filter(pk=order_id, user=user).first()


def get_pending_order_for_cart(cart):
    """سفارش در انتظار پرداخت این سبد (یا None)."""
    return Order.objects.filter(source_cart=cart, status=Order.Status.PENDING_PAYMENT).first()


def list_user_orders(user):
    return Order.objects.filter(user=user).order_by("-id")


def get_order_items(order):
    return order.items.order_by("id")
