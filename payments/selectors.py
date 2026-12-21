"""توابع «خواندن» پرداخت. هیچ‌چیز را تغییر نمی‌دهند."""
from .models import Payment


def get_user_payment(*, payment_id, user):
    """پرداخت را فقط اگر سفارشش مال همین کاربر باشد برمی‌گرداند، وگرنه None."""
    return Payment.objects.filter(pk=payment_id, order__user=user).select_related("order").first()


def get_pending_payment_for_order(order):
    return Payment.objects.filter(order=order, status=Payment.Status.PENDING).first()


def get_payments_for_order(order):
    return Payment.objects.filter(order=order).order_by("-id")
