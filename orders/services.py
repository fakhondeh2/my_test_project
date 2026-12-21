"""توابع «نوشتن» سفارش: ساخت سفارش از سبد و لغو سفارش."""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from cart import services as cart_services
from cart.exceptions import InsufficientStockError

from . import selectors
from .exceptions import EmptyCartError, InvalidOrderStateError, OrderNotFoundError
from .models import Order, OrderItem


def create_order_from_cart(*, user):
    """سبد فعال کاربر را به سفارش «در انتظار پرداخت» تبدیل می‌کند (checkout).

    مراحل:
      1) محصولات غیرفعال/ناموجود از سبد حذف می‌شوند.
      2) اگر سبد خالی شد -> EmptyCartError.
      3) اگر تعداد درخواستی یک محصول از موجودی بیشتر است -> InsufficientStockError.
      4) سفارش با قیمت‌های همین لحظه (snapshot) ساخته می‌شود.

    نکته‌ها:
      * موجودی کم نمی‌شود و سبد هم غیرفعال نمی‌شود؛ این‌ها فقط بعد از پرداخت موفق است.
      * اگر برای این سبد از قبل سفارش «در انتظار پرداخت» هست، سفارش جدید نمی‌سازیم؛
        همان را با محتوای فعلی سبد به‌روز می‌کنیم (جلوگیری از سفارش در جریان تکراری).

    خروجی: {"order": ..., "created": True/False, "removed_cart_items": [...]}
    """
    # مرحله ۱ عمداً بیرون از transaction.atomic پایین است. اگر بعدش خطا بدهیم
    # (مثلاً موجودی ناکافی)، حذف محصولات ناموجود از سبد برنگردد.
    cleanup = cart_services.get_and_clean_cart(user=user)
    cart = cleanup["cart"]
    items = cleanup["items"]

    if cart is None or not items:
        raise EmptyCartError("Cart is empty (after removing unavailable items).")

    for item in items:
        if item.quantity > item.product.stock_quantity:
            raise InsufficientStockError(item.product_id, item.quantity, item.product.stock_quantity)

    total = sum((item.product.price * item.quantity for item in items), Decimal("0.00"))

    with transaction.atomic():
        order = selectors.get_pending_order_for_cart(cart)
        created = order is None
        if created:
            order = Order.objects.create(user=user, source_cart=cart, total_amount=total)
        else:
            # سفارش قبلی را با محتوای فعلی سبد دوباره می‌سازیم
            order.total_amount = total
            order.save(update_fields=["total_amount", "updated_at"])
            order.items.all().delete()

        OrderItem.objects.bulk_create(
            [
                OrderItem(
                    order=order,
                    product=item.product,
                    product_name=item.product.name,
                    quantity=item.quantity,
                    unit_price=item.product.price,  # قیمت همین لحظه ثبت و ثابت می‌شود
                )
                for item in items
            ]
        )

    return {"order": order, "created": created, "removed_cart_items": cleanup["removed_items"]}


@transaction.atomic
def cancel_pending_order(*, order_id, user):
    """سفارش «در انتظار پرداخت» را لغو می‌کند. سبد دست‌نخورده می‌ماند."""
    order = selectors.get_user_order(order_id=order_id, user=user)
    if order is None:
        raise OrderNotFoundError(f"Order {order_id} not found.")
    if order.status != Order.Status.PENDING_PAYMENT:
        raise InvalidOrderStateError(order.pk, order.status, Order.Status.PENDING_PAYMENT)

    order.status = Order.Status.CANCELLED
    order.cancelled_at = timezone.now()
    order.save(update_fields=["status", "cancelled_at", "updated_at"])
    return order
