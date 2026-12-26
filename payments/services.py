"""توابع «نوشتن» پرداخت.

درگاه پرداخت واقعی نداریم؛ نتیجه‌ی پرداخت را خودمان با دو تابع اعلام می‌کنیم:
  * finalize_payment_and_order  -> پرداخت موفق
  * record_unsuccessful_payment -> پرداخت ناموفق
در پروژه‌ی واقعی، این دو را بعد از تأیید پاسخ درگاه صدا می‌زنند.
"""
from decimal import Decimal

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from cart import services as cart_services
from cart.exceptions import InsufficientStockError
from catalog.models import Product
from orders import selectors as order_selectors
from orders.exceptions import OrderExpiredError, OrderNotFoundError
from orders.models import Order

from . import selectors
from .exceptions import (
    InvalidPaymentStateError,
    OrderNotPayableError,
    PaymentAmountMismatchError,
    PaymentNotFoundError,
)
from .models import Payment


@transaction.atomic
def initiate_payment(*, order_id, user, provider="fake"):
    """برای یک سفارش «در انتظار پرداخت» یک Payment در حالت pending می‌سازد.

    * اگر از قبل یک Payment در حال انجام هست، همان برگردانده می‌شود (پرداخت تکراری نمی‌سازد).
    * مبلغ همیشه برابر جمع کل سفارش است.
    """
    order = order_selectors.get_user_order(order_id=order_id, user=user)
    if order is None:
        raise OrderNotFoundError(f"Order {order_id} not found.")
    if order.is_expired:
        raise OrderExpiredError(order.pk)
    if order.status != Order.Status.PENDING_PAYMENT:
        raise OrderNotPayableError(f"Order {order.pk} is '{order.status}', it cannot be paid.")

    payment = selectors.get_pending_payment_for_order(order)
    if payment is None:
        return Payment.objects.create(order=order, provider=provider, amount=order.total_amount)
    # سفارش دیگر عوض نمی‌شود (سبد عوض شود، سفارش جدید ساخته می‌شود)؛ پس مبلغ پرداخت هم ثابت است
    return payment


@transaction.atomic
def record_unsuccessful_payment(*, payment_id, reason=""):
    """پرداخت را «ناموفق» ثبت می‌کند.

    سفارش و سبد و موجودی هیچ تغییری نمی‌کنند: سبد active می‌ماند (قانون ۳ پرداخت).
    کاربر می‌تواند دوباره پرداخت را شروع کند.
    """
    payment = _get_locked_payment(payment_id)
    if payment.status != Payment.Status.PENDING:
        # مثلاً پرداخت موفق را هرگز به ناموفق تبدیل نمی‌کنیم
        raise InvalidPaymentStateError(f"Payment {payment.pk} is '{payment.status}', expected 'pending'.")

    payment.status = Payment.Status.FAILED
    payment.failure_reason = reason[:255]
    payment.save(update_fields=["status", "failure_reason", "updated_at"])
    return payment


@transaction.atomic
def finalize_payment_and_order(*, payment_id, verified_amount):
    """پرداخت موفق: همه‌ی کارهای زیر یا با هم انجام می‌شوند یا هیچ‌کدام (transaction).

      1) مبلغ تأییدشده باید با مبلغ پرداخت و سفارش یکی باشد.
      2) موجودی همه‌ی محصولات سفارش دوباره چک می‌شود (ممکن است بین checkout و پرداخت تمام شده باشد).
      3) موجودی کم می‌شود.
      4) سفارش paid و پرداخت paid می‌شود.
      5) سبد مبدأ converted می‌شود (تاریخچه می‌ماند).

    اگر هر مرحله خطا بدهد، هیچ تغییری ذخیره نمی‌شود و سفارش pending و سبد active می‌ماند.
    اگر این پرداخت قبلاً موفق ثبت شده باشد، دوباره اجرا نمی‌شود (already_paid=True).

    خروجی: {"payment": ..., "order": ..., "already_paid": True/False}
    """
    payment = _get_locked_payment(payment_id)
    order = Order.objects.select_for_update().get(pk=payment.order_id)

    if payment.status == Payment.Status.PAID:
        return {"payment": payment, "order": order, "already_paid": True}
    if payment.status != Payment.Status.PENDING:
        raise InvalidPaymentStateError(f"Payment {payment.pk} is '{payment.status}', expected 'pending'.")
    # بعد از انقضا پرداخت موفق پذیرفته نمی‌شود. (در پروژه‌ی واقعی اینجا باید بازپرداخت انجام شود.)
    if order.is_expired:
        raise OrderExpiredError(order.pk)
    if order.status != Order.Status.PENDING_PAYMENT:
        raise OrderNotPayableError(f"Order {order.pk} is '{order.status}', it cannot be paid.")

    verified_amount = Decimal(verified_amount)
    if verified_amount != payment.amount or payment.amount != order.total_amount:
        raise PaymentAmountMismatchError(order.total_amount, verified_amount)

    # محصولات را به ترتیب id قفل می‌کنیم؛ یعنی دو پرداخت همزمان نمی‌توانند
    # آخرین کالای موجود را دو بار بفروشند و همیشه با یک ترتیب قفل می‌گیرند (بدون deadlock).
    order_items = list(order.items.order_by("product_id"))
    products = {
        p.pk: p
        for p in Product.objects.select_for_update().filter(pk__in=[i.product_id for i in order_items]).order_by("pk")
    }

    for item in order_items:
        stock = products[item.product_id].stock_quantity
        if item.quantity > stock:
            raise InsufficientStockError(item.product_id, item.quantity, stock)

    for item in order_items:
        Product.objects.filter(pk=item.product_id).update(stock_quantity=F("stock_quantity") - item.quantity)

    now = timezone.now()
    order.status = Order.Status.PAID
    order.paid_at = now
    order.save(update_fields=["status", "paid_at", "updated_at"])

    payment.status = Payment.Status.PAID
    payment.paid_at = now
    payment.save(update_fields=["status", "paid_at", "updated_at"])

    if order.source_cart is not None:
        cart_services.mark_cart_converted(cart=order.source_cart)

    return {"payment": payment, "order": order, "already_paid": False}


def _get_locked_payment(payment_id):
    """پرداخت را با قفل ردیف می‌خواند تا دو درخواست همزمان روی یک پرداخت تداخل نکنند."""
    try:
        return Payment.objects.select_for_update().get(pk=payment_id)
    except Payment.DoesNotExist:
        raise PaymentNotFoundError(f"Payment {payment_id} not found.") from None
