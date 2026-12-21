"""Serializerها: تبدیل داده‌ی ورودی/خروجی API.

ورودی: JSON درخواست را چک می‌کنند (نوع و حداقل مقدار).
خروجی: ردیف‌های سبد را به JSON تبدیل می‌کنند.
"""
from rest_framework import serializers


class AddItemSerializer(serializers.Serializer):
    """بدنه‌ی درخواست افزودن محصول: {"product_id": 1, "quantity": 2}"""

    product_id = serializers.IntegerField()
    quantity = serializers.IntegerField(min_value=1)


class UpdateItemSerializer(serializers.Serializer):
    """بدنه‌ی درخواست تغییر تعداد: {"quantity": 3}"""

    quantity = serializers.IntegerField(min_value=1)


class CartItemSerializer(serializers.Serializer):
    """خروجی یک ردیف سبد. قیمت‌ها از Product خوانده می‌شوند (سبد قیمت ذخیره نمی‌کند)."""

    product_id = serializers.IntegerField()
    name = serializers.CharField(source="product.name")
    unit_price = serializers.DecimalField(max_digits=12, decimal_places=2, source="product.price")
    quantity = serializers.IntegerField()
    line_total = serializers.SerializerMethodField()

    def get_line_total(self, item):
        # قیمت × تعداد؛ به رشته تبدیل می‌شود تا دقت اعشار حفظ شود
        return str(item.product.price * item.quantity)
