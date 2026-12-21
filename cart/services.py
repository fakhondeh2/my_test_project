"""توابع «نوشتن» سبد خرید: افزودن، تغییر تعداد، حذف.

قرارداد پروژه: selectors فقط می‌خوانند، services تغییر می‌دهند.
"""
from django.db import transaction

from catalog.models import Product

from . import selectors
from .exceptions import (
    CartItemNotFoundError,
    CartNotActiveError,
    InsufficientStockError,
    InvalidQuantityError,
    ProductNotAvailableError,
)
from .models import Cart, CartItem


# --------------------------------------------------------------------------- #
# توابع کمکی (با _ شروع می‌شوند یعنی فقط داخل همین فایل استفاده می‌شوند)
# --------------------------------------------------------------------------- #
def _validate_quantity(quantity):
    """تعداد باید عدد صحیح مثبت باشد. (bool هم در پایتون نوعی int است، پس جدا رد می‌شود)"""
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise InvalidQuantityError(f"Invalid quantity: {quantity!r}. Must be a positive integer.")
    return quantity


def _get_sellable_product(product_id):
    """محصول باید وجود داشته باشد و فعال باشد، وگرنه خطا."""
    try:
        product = Product.objects.get(pk=product_id)
    except Product.DoesNotExist:
        raise ProductNotAvailableError(f"Product {product_id} does not exist.") from None
    if not product.is_active:
        raise ProductNotAvailableError(f"Product {product_id} is not active.")
    return product


def _ensure_stock(product, requested):
    """اگر تعداد درخواستی از موجودی بیشتر باشد خطا می‌دهد. (رزرو موجودی نداریم، فقط چک می‌کنیم)"""
    if requested > product.stock_quantity:
        raise InsufficientStockError(product.pk, requested, product.stock_quantity)


def _ensure_cart_is_active(cart):
    if cart.status != Cart.Status.ACTIVE:
        raise CartNotActiveError(f"Cart {cart.pk} is not active.")


# --------------------------------------------------------------------------- #
# عملیات اصلی
# --------------------------------------------------------------------------- #
@transaction.atomic
def add_item(*, product_id, quantity, user=None, guest_token=None):
    """محصول را به سبد اضافه می‌کند. اگر قبلاً در سبد بود، تعدادش زیاد می‌شود.

    همه‌ی چک‌ها قبل از هر نوشتن انجام می‌شوند؛ پس اگر خطا بدهد
    نه سبدی ساخته می‌شود و نه چیزی تغییر می‌کند.
    """
    # 1) ورودی‌ها را چک کن (هنوز به دیتابیس چیزی نمی‌نویسیم)
    selectors.validate_identity(user, guest_token)
    quantity = _validate_quantity(quantity)
    product = _get_sellable_product(product_id)

    # 2) ببین سبد فعال و ردیف این محصول از قبل هست یا نه
    cart = selectors.get_active_cart(user=user, guest_token=guest_token)
    item = None
    current_quantity = 0
    if cart is not None:
        item = CartItem.objects.filter(cart=cart, product=product).first()
        if item is not None:
            current_quantity = item.quantity

    # 3) موجودی را برای «تعداد فعلی + تعداد جدید» چک کن. اگر کم بود همین‌جا خطا می‌دهد
    _ensure_stock(product, current_quantity + quantity)

    # 4) حالا مطمئنیم می‌شود؛ اگر سبد نبود، همین الان (با اولین محصول) می‌سازیم
    if cart is None:
        if user is not None:
            cart = Cart.objects.create(user=user)
        else:
            cart = Cart.objects.create(guest_token=guest_token)

    # 5) یا تعداد ردیف قبلی را زیاد کن، یا ردیف جدید بساز
    if item is None:
        return CartItem.objects.create(cart=cart, product=product, quantity=quantity)
    item.quantity += quantity
    item.save(update_fields=["quantity", "updated_at"])
    return item


@transaction.atomic
def update_cart_item_quantity(*, cart, product_id, quantity):
    """تعداد یک محصول داخل سبد را روی عدد جدید «تنظیم» می‌کند (جمع نمی‌کند).

    برای حذف محصول از remove_item استفاده کن؛ تعداد صفر قبول نمی‌شود.
    """
    quantity = _validate_quantity(quantity)
    _ensure_cart_is_active(cart)

    try:
        item = CartItem.objects.get(cart=cart, product_id=product_id)
    except CartItem.DoesNotExist:
        raise CartItemNotFoundError(f"Product {product_id} is not in the cart.") from None

    product = _get_sellable_product(product_id)
    _ensure_stock(product, quantity)

    item.quantity = quantity
    item.save(update_fields=["quantity", "updated_at"])
    return item


@transaction.atomic
def remove_item(*, cart, product_id):
    """ردیف محصول را کلاً از سبد حذف می‌کند."""
    _ensure_cart_is_active(cart)
    deleted_count, _ = CartItem.objects.filter(cart=cart, product_id=product_id).delete()
    if deleted_count == 0:
        raise CartItemNotFoundError(f"Product {product_id} is not in the cart.")
