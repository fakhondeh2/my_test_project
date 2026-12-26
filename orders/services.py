"""توابع «نوشتن» سفارش: ساخت سفارش از سبد و لغو سفارش."""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from cart import services as cart_services
from cart.exceptions import InsufficientStockError

from . import selectors
from .exceptions import EmptyCartError, InvalidOrderStateError, OrderNotFoundError, OrderUnchangedError
from .models import Order, OrderItem


def create_order_from_cart(*, user):
    """سبد فعال کاربر را به سفارش «در انتظار پرداخت» تبدیل می‌کند (checkout).

    مراحل:
      1) محصولات غیرفعال/ناموجود از سبد حذف می‌شوند.
      2) اگر سبد خالی شد -> EmptyCartError.
      3) اگر تعداد درخواستی یک محصول از موجودی بیشتر است -> InsufficientStockError.
      4) اگر برای این سبد سفارش «در انتظار پرداخت» از قبل هست:
           * مهلتش تمام شده  -> expired می‌شود و سفارش تازه ساخته می‌شود.
           * محتوای سبد عین سفارش است -> OrderUnchangedError (سفارش تکراری نمی‌سازیم).
           * محتوای سبد فرق کرده (کالا اضافه/کم شده، تعداد یا قیمت عوض شده)
             -> سفارش قبلی cancelled می‌شود و سفارش تازه ساخته می‌شود.
      5) سفارش تازه با قیمت‌های همین لحظه (snapshot) و مهلت پرداخت ساخته می‌شود.

    نکته: موجودی کم نمی‌شود و سبد هم غیرفعال نمی‌شود؛ این‌ها فقط بعد از پرداخت موفق است.

    خروجی: {"order": ..., "replaced_order_id": شماره‌ی سفارش لغوشده یا None, "removed_cart_items": [...]}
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
    # «امضای» سبد فعلی: برای هر محصول (تعداد، قیمت). با امضای سفارش قبلی مقایسه می‌شود
    cart_signature = {item.product_id: (item.quantity, item.product.price) for item in items}

    replaced_order_id = None
    now = timezone.now()

    with transaction.atomic():
        old_order = selectors.get_pending_order_for_cart(cart, for_update=True)

        if old_order is not None:
            if old_order.is_expired:
                old_order.status = Order.Status.EXPIRED
                old_order.save(update_fields=["status", "updated_at"])
            else:
                order_signature = {
                    oi.product_id: (oi.quantity, oi.unit_price) for oi in old_order.items.all()
                }
                if order_signature == cart_signature:
                    raise OrderUnchangedError(old_order.pk)
                # سبد عوض شده: سفارش قبلی لغو می‌شود (قبل از ساخت سفارش تازه، به‌خاطر constraint)
                old_order.status = Order.Status.CANCELLED
                old_order.cancelled_at = now
                old_order.save(update_fields=["status", "cancelled_at", "updated_at"])
                replaced_order_id = old_order.pk

        order = Order.objects.create(
            user=user,
            source_cart=cart,
            total_amount=total,
            expires_at=now + timedelta(minutes=settings.ORDER_PAYMENT_TIMEOUT_MINUTES),
        )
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

    return {"order": order, "replaced_order_id": replaced_order_id, "removed_cart_items": cleanup["removed_items"]}


def expire_overdue_orders(*, user=None):
    """همه‌ی سفارش‌های «در انتظار پرداخت» که مهلتشان تمام شده را expired می‌کند.

    اگر user داده شود فقط سفارش‌های همان کاربر. تعداد سفارش‌های منقضی‌شده را برمی‌گرداند.
    این تابع عمداً داخل transaction نیست تا انقضا حتی وقتی کار بعدی خطا بدهد ذخیره بماند.
    """
    queryset = Order.objects.filter(
        status=Order.Status.PENDING_PAYMENT, expires_at__isnull=False, expires_at__lte=timezone.now()
    )
    if user is not None:
        queryset = queryset.filter(user=user)
    return queryset.update(status=Order.Status.EXPIRED, updated_at=timezone.now())


def cancel_pending_order(*, order_id, user):
    """سفارش «در انتظار پرداخت» را لغو می‌کند. سبد دست‌نخورده می‌ماند.

    اگر مهلت سفارش تمام شده باشد، اول expired ثبت می‌شود و لغو مجاز نیست (InvalidOrderStateError).
    """
    expire_overdue_orders(user=user)  # بیرون از transaction؛ انقضا ذخیره بماند
    return _cancel_pending_order(order_id=order_id, user=user)


@transaction.atomic
def _cancel_pending_order(*, order_id, user):
    order = selectors.get_user_order(order_id=order_id, user=user)
    if order is None:
        raise OrderNotFoundError(f"Order {order_id} not found.")
    if order.status != Order.Status.PENDING_PAYMENT:
        raise InvalidOrderStateError(order.pk, order.status, Order.Status.PENDING_PAYMENT)

    order.status = Order.Status.CANCELLED
    order.cancelled_at = timezone.now()
    order.save(update_fields=["status", "cancelled_at", "updated_at"])
    return order
