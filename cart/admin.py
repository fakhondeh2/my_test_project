from django.contrib import admin
from django.db.models import Count

from .models import Cart, CartItem


class CartItemInline(admin.TabularInline):
    """ردیف‌های سبد داخل صفحه‌ی خود سبد نمایش داده می‌شوند."""

    model = CartItem
    extra = 0  # ردیف خالی اضافه نشان نده


@admin.register(Cart)
class CartAdmin(admin.ModelAdmin):
    list_display = ("id", "owner", "status", "items_total", "created_at")
    list_filter = ("status",)
    search_fields = ("user__username", "guest_token")
    inlines = [CartItemInline]

    def get_queryset(self, request):
        # تعداد ردیف‌های هر سبد را با یک query می‌شماریم (نه یک query برای هر سبد)
        return super().get_queryset(request).annotate(_items_total=Count("items"))

    @admin.display(description="Owner")
    def owner(self, obj):
        # سبد یا مال کاربر است یا مال مهمان
        return obj.user.username if obj.user_id else f"guest: {obj.guest_token}"

    @admin.display(description="Items", ordering="_items_total")
    def items_total(self, obj):
        return obj._items_total


@admin.register(CartItem)
class CartItemAdmin(admin.ModelAdmin):
    list_display = ("id", "cart", "product", "quantity", "updated_at")
    search_fields = ("product__sku", "product__name")
