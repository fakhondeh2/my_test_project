"""Viewهای API سفارش. مثل cart: view منطق ندارد؛ فقط سرویس را صدا می‌زند و خطا را به HTTP تبدیل می‌کند.

همه‌ی این آدرس‌ها فقط برای کاربر لاگین‌شده‌اند (مهمان سفارش ندارد).
"""
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from cart.exceptions import CartError, InsufficientStockError
from cart.views import ERROR_STATUS as CART_ERROR_STATUS

from . import selectors, services
from .exceptions import (
    EmptyCartError,
    InvalidOrderStateError,
    OrderError,
    OrderExpiredError,
    OrderNotFoundError,
    OrderUnchangedError,
)
from .serializers import OrderSerializer

# خطاهای سبد (مثل موجودی ناکافی) + خطاهای سفارش -> کد HTTP
ERROR_STATUS = {
    **CART_ERROR_STATUS,
    EmptyCartError: status.HTTP_400_BAD_REQUEST,
    OrderNotFoundError: status.HTTP_404_NOT_FOUND,
    InvalidOrderStateError: status.HTTP_409_CONFLICT,
    OrderUnchangedError: status.HTTP_409_CONFLICT,
    OrderExpiredError: status.HTTP_409_CONFLICT,
}


def error_response(exc, status_map=ERROR_STATUS):
    """خطای سرویس را به پاسخ JSON تبدیل می‌کند (اپ payments هم از همین استفاده می‌کند)."""
    data = {"error": type(exc).__name__, "detail": str(exc)}
    if isinstance(exc, InsufficientStockError):
        data.update(product_id=exc.product_id, requested=exc.requested, available=exc.available)
    return Response(data, status=status_map.get(type(exc), status.HTTP_400_BAD_REQUEST))


class OrderListCreateView(APIView):
    """GET /api/orders/   -> لیست سفارش‌های خود کاربر
    POST /api/orders/  -> checkout: ساخت سفارش از سبد فعال
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        services.expire_overdue_orders(user=request.user)  # سفارش‌های دیرشده expired شوند
        orders = selectors.list_user_orders(request.user).prefetch_related("items")
        return Response(OrderSerializer(orders, many=True).data)

    def post(self, request):
        try:
            result = services.create_order_from_cart(user=request.user)
        except (CartError, OrderError) as exc:
            return error_response(exc)
        # replaced_order_id: اگر سبد عوض شده بود، شماره‌ی سفارش قبلیِ لغوشده؛ وگرنه None
        return Response(
            {
                "order": OrderSerializer(result["order"]).data,
                "replaced_order_id": result["replaced_order_id"],
                "removed_cart_items": result["removed_cart_items"],
            },
            status=status.HTTP_201_CREATED,
        )


class OrderDetailView(APIView):
    """GET /api/orders/<id>/  -> جزئیات یک سفارش (فقط اگر مال خود کاربر باشد)"""

    permission_classes = [IsAuthenticated]

    def get(self, request, order_id):
        services.expire_overdue_orders(user=request.user)
        order = selectors.get_user_order(order_id=order_id, user=request.user)
        if order is None:
            return error_response(OrderNotFoundError(f"Order {order_id} not found."))
        return Response(OrderSerializer(order).data)


class OrderCancelView(APIView):
    """POST /api/orders/<id>/cancel/  -> لغو سفارش در انتظار پرداخت"""

    permission_classes = [IsAuthenticated]

    def post(self, request, order_id):
        try:
            order = services.cancel_pending_order(order_id=order_id, user=request.user)
        except (CartError, OrderError) as exc:
            return error_response(exc)
        return Response(OrderSerializer(order).data)
