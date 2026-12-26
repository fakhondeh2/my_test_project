from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class Order(models.Model):
    """سفارش: عکسی (snapshot) از سبد خرید در لحظه‌ی checkout.

    سفارش با وضعیت pending_payment ساخته می‌شود و موجودی هنوز کم نمی‌شود.
    کم شدن موجودی و converted شدن سبد فقط بعد از پرداخت موفق انجام می‌شود (اپ payments).
    """

    class Status(models.TextChoices):
        PENDING_PAYMENT = "pending_payment", "Pending payment"  # در انتظار پرداخت
        PAID = "paid", "Paid"                                   # پرداخت موفق
        CANCELLED = "cancelled", "Cancelled"                    # لغو شده
        EXPIRED = "expired", "Expired"                          # مهلت پرداخت تمام شد

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="orders")
    # سبدی که این سفارش از روی آن ساخته شد. اگر سبد حذف شد، سفارش می‌ماند (SET_NULL)
    source_cart = models.ForeignKey(
        "cart.Cart", null=True, blank=True, on_delete=models.SET_NULL, related_name="orders"
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING_PAYMENT)
    total_amount = models.DecimalField(max_digits=14, decimal_places=2)
    paid_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    # زمان انقضای مهلت پرداخت. برای سفارش‌های قدیمی (قبل از این قابلیت) خالی است = بدون انقضا
    expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-id"]
        constraints = [
            # قانون: برای هر سبد فقط یک سفارش «در انتظار پرداخت» وجود داشته باشد
            models.UniqueConstraint(
                fields=["source_cart"],
                condition=Q(status="pending_payment", source_cart__isnull=False),
                name="order_one_pending_order_per_cart",
            ),
            models.CheckConstraint(condition=Q(total_amount__gte=0), name="order_total_gte_0"),
        ]

    @property
    def is_expired(self):
        """سفارش منقضی است: یا وضعیتش expired شده، یا هنوز pending ولی زمانش گذشته."""
        if self.status == self.Status.EXPIRED:
            return True
        return (
            self.status == self.Status.PENDING_PAYMENT
            and self.expires_at is not None
            and self.expires_at <= timezone.now()
        )

    def __str__(self):
        return f"Order#{self.pk} ({self.status})"


class OrderItem(models.Model):
    """یک ردیف سفارش. نام و قیمت محصول همان لحظه ذخیره می‌شود و دیگر تغییر نمی‌کند."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    product_name = models.CharField(max_length=255)  # snapshot نام
    quantity = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)  # snapshot قیمت

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["order", "product"], name="orderitem_unique_product_per_order"),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="orderitem_quantity_gt_0"),
        ]

    @property
    def line_total(self):
        return self.unit_price * self.quantity

    def __str__(self):
        return f"{self.quantity} x {self.product_name} (order {self.order_id})"
