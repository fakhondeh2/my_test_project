"""Viewهای API سبد خرید.

viewها منطق کسب‌وکار ندارند؛ فقط:
  1) هویت (کاربر یا مهمان) را از درخواست پیدا می‌کنند،
  2) سرویس مناسب را صدا می‌زنند،
  3) خطاهای سرویس را به پاسخ HTTP تبدیل می‌کنند.
"""
from decimal import Decimal

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import selectors, services
from .exceptions import (
    CartError,
    CartIdentityError,
    CartItemNotFoundError,
    CartNotActiveError,
    InsufficientStockError,
    InvalidQuantityError,
    ProductNotAvailableError,
)
from .serializers import AddItemSerializer, CartItemSerializer, UpdateItemSerializer

GUEST_TOKEN_HEADER = "X-Guest-Token"
MAX_TOKEN_LENGTH = 64  # باید با max_length فیلد Cart.guest_token یکی باشد

# هر خطای سرویس به چه کد HTTP تبدیل شود
ERROR_STATUS = {
    InvalidQuantityError: status.HTTP_400_BAD_REQUEST,
    CartIdentityError: status.HTTP_400_BAD_REQUEST,
    ProductNotAvailableError: status.HTTP_404_NOT_FOUND,
    CartItemNotFoundError: status.HTTP_404_NOT_FOUND,
    InsufficientStockError: status.HTTP_409_CONFLICT,
    CartNotActiveError: status.HTTP_409_CONFLICT,
}


# --------------------------------------------------------------------------- #
# توابع کمکی
# --------------------------------------------------------------------------- #
def get_guest_token(request):
    """توکن مهمان را از هدر می‌خواند (اگر نبود رشته‌ی خالی)."""
    token = request.headers.get(GUEST_TOKEN_HEADER, "").strip()
    if len(token) > MAX_TOKEN_LENGTH:
        raise CartIdentityError(f"{GUEST_TOKEN_HEADER} must be at most {MAX_TOKEN_LENGTH} characters.")
    return token


def get_identity(request):
    """هویت درخواست‌دهنده را برمی‌گرداند: {"user": ...} یا {"guest_token": ...}.

    کاربر لاگین‌شده همیشه اولویت دارد و هدر مهمان نادیده گرفته می‌شود.
    """
    if request.user.is_authenticated:
        return {"user": request.user}
    token = get_guest_token(request)
    if token:
        return {"guest_token": token}
    raise CartIdentityError(f"Log in or send the {GUEST_TOKEN_HEADER} header.")


def error_response(exc):
    """خطای سرویس را به پاسخ JSON با کد HTTP مناسب تبدیل می‌کند."""
    data = {"error": type(exc).__name__, "detail": str(exc)}
    if isinstance(exc, InsufficientStockError):
        # اعداد را هم می‌فرستیم تا کلاینت بتواند پیام دقیق نشان بدهد
        data.update(product_id=exc.product_id, requested=exc.requested, available=exc.available)
    return Response(data, status=ERROR_STATUS.get(type(exc), status.HTTP_400_BAD_REQUEST))


def cart_data(cart, removed_items=None):
    """خروجی استاندارد سبد: ردیف‌ها، جمع کل و (اختیاری) محصولات حذف‌شده."""
    if cart is None:
        items, total = [], Decimal("0.00")
    else:
        items = list(selectors.get_cart_items(cart))
        total = selectors.calculate_cart_total(cart)
    return {
        "cart_id": cart.pk if cart else None,
        "items": CartItemSerializer(items, many=True).data,
        "total": str(total),
        "removed_items": removed_items or [],
    }


def get_cart_or_raise(identity, product_id):
    """سبد فعال را می‌دهد؛ اگر سبدی نیست یعنی آن محصول هم در سبد نیست."""
    cart = selectors.get_active_cart(**identity)
    if cart is None:
        raise CartItemNotFoundError(f"Product {product_id} is not in the cart.")
    return cart


# --------------------------------------------------------------------------- #
# Viewها
# --------------------------------------------------------------------------- #
class CartView(APIView):
    """GET /api/cart/  -> نمایش سبد (محصولات غیرفعال/ناموجود حذف می‌شوند)."""

    def get(self, request):
        try:
            identity = get_identity(request)
            result = services.get_and_clean_cart(**identity)
        except CartError as exc:
            return error_response(exc)
        return Response(cart_data(result["cart"], result["removed_items"]))


class CartItemsView(APIView):
    """POST /api/cart/items/  -> افزودن محصول به سبد."""

    def post(self, request):
        serializer = AddItemSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)  # خطای ورودی -> خودکار ۴۰۰
        try:
            identity = get_identity(request)
            services.add_item(
                product_id=serializer.validated_data["product_id"],
                quantity=serializer.validated_data["quantity"],
                **identity,
            )
            cart = selectors.get_active_cart(**identity)
        except CartError as exc:
            return error_response(exc)
        return Response(cart_data(cart), status=status.HTTP_201_CREATED)


class CartItemDetailView(APIView):
    """PATCH /api/cart/items/<product_id>/  -> تنظیم تعداد
    DELETE /api/cart/items/<product_id>/  -> حذف محصول از سبد
    """

    def patch(self, request, product_id):
        serializer = UpdateItemSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            identity = get_identity(request)
            cart = get_cart_or_raise(identity, product_id)
            services.update_cart_item_quantity(
                cart=cart, product_id=product_id, quantity=serializer.validated_data["quantity"]
            )
        except CartError as exc:
            return error_response(exc)
        return Response(cart_data(cart))

    def delete(self, request, product_id):
        try:
            identity = get_identity(request)
            cart = get_cart_or_raise(identity, product_id)
            services.remove_item(cart=cart, product_id=product_id)
        except CartError as exc:
            return error_response(exc)
        return Response(cart_data(cart))


class CartMergeView(APIView):
    """POST /api/cart/merge/  -> ادغام سبد مهمان در سبد کاربر (بعد از لاگین صدا زده شود).

    کاربر باید لاگین باشد و توکن مهمان قبلی را در هدر بفرستد.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            guest_token = get_guest_token(request)
            if not guest_token:
                raise CartIdentityError(f"Send the {GUEST_TOKEN_HEADER} header.")
            result = services.merge_guest_cart_into_user_cart(guest_token=guest_token, user=request.user)
        except CartError as exc:
            return error_response(exc)
        return Response(
            {
                "guest_cart_found": result["guest_cart_found"],
                "merged": result["merged"],
                "skipped": result["skipped"],
                "adjusted": result["adjusted"],
                "cart": cart_data(result["user_cart"]),
            }
        )
