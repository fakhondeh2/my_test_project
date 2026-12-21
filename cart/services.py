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


@transaction.atomic
def get_and_clean_cart(*, user=None, guest_token=None):
    """سبد فعال را برمی‌گرداند، بعد از اینکه محصولات غیرفعال و ناموجود را از آن حذف کرد.

    خروجی یک دیکشنری است:
      cart          -> سبد فعال (یا None اگر سبدی نبود)
      items         -> لیست ردیف‌های باقی‌مانده
      removed_items -> لیست محصولاتی که حذف شدند (همراه با دلیل)
    این تابع هیچ‌وقت سبد جدید نمی‌سازد.
    """
    cart = selectors.get_active_cart(user=user, guest_token=guest_token)
    if cart is None:
        return {"cart": None, "items": [], "removed_items": []}

    removed_items = []
    ids_to_delete = []
    for item in selectors.get_cart_items(cart):
        product = item.product
        if not product.is_active:
            reason = "inactive"
        elif product.stock_quantity == 0:
            reason = "out_of_stock"
        else:
            continue  # این ردیف سالم است، برو سراغ بعدی

        removed_items.append(
            {
                "product_id": product.pk,
                "product_name": product.name,
                "quantity": item.quantity,
                "reason": reason,
            }
        )
        ids_to_delete.append(item.pk)

    # همه‌ی ردیف‌های مشکل‌دار با یک query حذف می‌شوند
    if ids_to_delete:
        CartItem.objects.filter(pk__in=ids_to_delete).delete()

    return {
        "cart": cart,
        "items": list(selectors.get_cart_items(cart)),
        "removed_items": removed_items,
    }


@transaction.atomic
def merge_guest_cart_into_user_cart(*, guest_token, user):
    """سبد مهمان را بعد از لاگین/ثبت‌نام داخل سبد کاربر ادغام می‌کند.

    قوانین:
      * تعداد محصول تکراری با هم جمع می‌شود.
      * محصول غیرفعال یا ناموجود ادغام نمی‌شود و در skipped گزارش می‌شود.
      * اگر مجموع از موجودی بیشتر شد، روی موجودی تنظیم می‌شود و در adjusted گزارش می‌شود.
      * سبد مهمان بعد از ادغام وضعیت merged می‌گیرد.
      * سبد کاربر فقط وقتی ساخته می‌شود که حداقل یک محصول برای ادغام باشد.
    """
    selectors.validate_identity(user, None)  # اینجا فقط user داریم

    result = {
        "user_cart": selectors.get_active_cart(user=user),
        "guest_cart_found": False,
        "merged": [],
        "skipped": [],
        "adjusted": [],
    }

    if not guest_token:
        return result

    guest_cart = selectors.get_active_cart(guest_token=guest_token)
    if guest_cart is None:
        return result  # مهمان سبدی نداشت، کاری نداریم
    result["guest_cart_found"] = True

    user_cart = result["user_cart"]

    for guest_item in selectors.get_cart_items(guest_cart):
        product = guest_item.product

        # محصول غیرفعال یا ناموجود را ادغام نکن
        if not product.is_active:
            result["skipped"].append(
                {"product_id": product.pk, "quantity": guest_item.quantity, "reason": "inactive"}
            )
            continue
        if product.stock_quantity == 0:
            result["skipped"].append(
                {"product_id": product.pk, "quantity": guest_item.quantity, "reason": "out_of_stock"}
            )
            continue

        # سبد کاربر را فقط همین‌جا، وقتی واقعاً چیزی برای ادغام هست، بساز
        if user_cart is None:
            user_cart = Cart.objects.create(user=user)

        user_item = CartItem.objects.filter(cart=user_cart, product=product).first()
        user_quantity = user_item.quantity if user_item else 0

        wanted = guest_item.quantity + user_quantity
        final = min(wanted, product.stock_quantity)  # از موجودی بیشتر نشود
        if final < wanted:
            result["adjusted"].append(
                {"product_id": product.pk, "requested_quantity": wanted, "final_quantity": final}
            )

        if user_item is None:
            CartItem.objects.create(cart=user_cart, product=product, quantity=final)
        else:
            user_item.quantity = final
            user_item.save(update_fields=["quantity", "updated_at"])
        result["merged"].append({"product_id": product.pk, "quantity": final})

    # سبد مهمان دیگر فعال نیست؛ برای تاریخچه نگهش می‌داریم
    guest_cart.status = Cart.Status.MERGED
    guest_cart.save(update_fields=["status", "updated_at"])

    result["user_cart"] = user_cart
    return result


@transaction.atomic
def mark_cart_converted(*, cart):
    """بعد از «پرداخت موفق» سبد را غیرفعال (converted) می‌کند و برای تاریخچه نگه می‌دارد.

    فقط payments صدایش می‌زند. اگر سبد قبلاً فعال نبوده، کاری نمی‌کند.
    بعد از این، با اولین add_item بعدی کاربر یک سبد تازه ساخته می‌شود.
    """
    if cart.status == Cart.Status.ACTIVE:
        cart.status = Cart.Status.CONVERTED
        cart.save(update_fields=["status", "updated_at"])
    return cart
