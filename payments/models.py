from django.db import models
from django.db.models import Q


class Payment(models.Model):
    """یک تلاش برای پرداخت یک سفارش.

    یک سفارش می‌تواند چند Payment داشته باشد (مثلاً اولی ناموفق، دومی موفق)،
    ولی در هر لحظه فقط یکی در حالت pending.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"   # شروع شده، هنوز نتیجه‌ای نیست
        PAID = "paid", "Paid"            # موفق
        FAILED = "failed", "Failed"      # ناموفق

    # PROTECT: سفارشی که پرداخت دارد نباید حذف شود
    order = models.ForeignKey("orders.Order", on_delete=models.PROTECT, related_name="payments")
    provider = models.CharField(max_length=32, default="fake")  # فعلاً درگاه شبیه‌سازی‌شده
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    failure_reason = models.CharField(max_length=255, blank=True, default="")
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-id"]
        constraints = [
            # قانون: برای هر سفارش فقط یک پرداخت در حال انجام (pending)
            models.UniqueConstraint(
                fields=["order"],
                condition=Q(status="pending"),
                name="payment_one_pending_per_order",
            ),
            models.CheckConstraint(condition=Q(amount__gte=0), name="payment_amount_gte_0"),
        ]

    def __str__(self):
        return f"Payment#{self.pk} order={self.order_id} ({self.status})"
