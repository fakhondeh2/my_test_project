"""Serializerهای سفارش. اینجا از ModelSerializer استفاده می‌کنیم:
فیلدها را از روی مدل خودش می‌سازد و لازم نیست تک‌تک بنویسیمشان.
"""
from rest_framework import serializers

from .models import Order, OrderItem


class OrderItemSerializer(serializers.ModelSerializer):
    # line_total در مدل یک property است (ستون نیست)؛ فقط برای خواندن
    line_total = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)

    class Meta:
        model = OrderItem
        fields = ["product", "product_name", "quantity", "unit_price", "line_total"]


class OrderSerializer(serializers.ModelSerializer):
    # ردیف‌های سفارش داخل خود سفارش نمایش داده می‌شوند (related_name="items")
    items = OrderItemSerializer(many=True, read_only=True)

    class Meta:
        model = Order
        fields = ["id", "status", "total_amount", "paid_at", "cancelled_at", "expires_at", "created_at", "items"]
