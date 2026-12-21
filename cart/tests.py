from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from catalog.models import Product

from . import selectors, services
from .exceptions import (
    CartIdentityError,
    CartItemNotFoundError,
    CartNotActiveError,
    InsufficientStockError,
    InvalidQuantityError,
    ProductNotAvailableError,
)
from .models import Cart, CartItem


def make_product(sku="P1", price="10.00", stock=10, active=True):
    # ساخت سریع محصول برای تست‌ها
    return Product.objects.create(
        name=f"Product {sku}", sku=sku, price=Decimal(price), stock_quantity=stock, is_active=active
    )


class AddItemTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="u1", password="x")
        self.product = make_product(stock=5)

    def test_first_add_creates_cart_and_second_add_increases_quantity(self):
        # قبل از اولین افزودن، هیچ سبدی نباید وجود داشته باشد
        self.assertEqual(Cart.objects.count(), 0)
        services.add_item(product_id=self.product.pk, quantity=2, user=self.user)
        item = services.add_item(product_id=self.product.pk, quantity=1, user=self.user)
        self.assertEqual(Cart.objects.count(), 1)
        self.assertEqual(CartItem.objects.count(), 1)  # ردیف جدید نساخته، تعداد زیاد شده
        self.assertEqual(item.quantity, 3)

    def test_guest_cart_works(self):
        services.add_item(product_id=self.product.pk, quantity=1, guest_token="g1")
        cart = selectors.get_active_cart(guest_token="g1")
        self.assertEqual(cart.guest_token, "g1")

    def test_insufficient_stock_changes_nothing_and_creates_no_cart(self):
        with self.assertRaises(InsufficientStockError):
            services.add_item(product_id=self.product.pk, quantity=6, user=self.user)
        self.assertEqual(Cart.objects.count(), 0)

    def test_increase_beyond_stock_keeps_old_quantity(self):
        services.add_item(product_id=self.product.pk, quantity=4, user=self.user)
        with self.assertRaises(InsufficientStockError):
            services.add_item(product_id=self.product.pk, quantity=2, user=self.user)  # 4+2 > 5
        self.assertEqual(CartItem.objects.get().quantity, 4)

    def test_invalid_inputs(self):
        for bad in (0, -1, 1.5, "2", True):
            with self.assertRaises(InvalidQuantityError):
                services.add_item(product_id=self.product.pk, quantity=bad, user=self.user)
        with self.assertRaises(ProductNotAvailableError):
            services.add_item(product_id=9999, quantity=1, user=self.user)
        inactive = make_product(sku="OFF", active=False)
        with self.assertRaises(ProductNotAvailableError):
            services.add_item(product_id=inactive.pk, quantity=1, user=self.user)
        with self.assertRaises(CartIdentityError):  # نه user، نه guest_token
            services.add_item(product_id=self.product.pk, quantity=1)
        self.assertEqual(Cart.objects.count(), 0)  # با هیچ‌کدام سبدی ساخته نشد


class UpdateAndRemoveTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="u1", password="x")
        self.product = make_product(stock=5)
        services.add_item(product_id=self.product.pk, quantity=3, user=self.user)
        self.cart = selectors.get_active_cart(user=self.user)

    def test_update_sets_absolute_quantity(self):
        item = services.update_cart_item_quantity(cart=self.cart, product_id=self.product.pk, quantity=1)
        self.assertEqual(item.quantity, 1)  # ۳ بود، شد ۱ (نه ۴)

    def test_update_rejects_zero_and_too_much_and_missing_item(self):
        with self.assertRaises(InvalidQuantityError):
            services.update_cart_item_quantity(cart=self.cart, product_id=self.product.pk, quantity=0)
        with self.assertRaises(InsufficientStockError):
            services.update_cart_item_quantity(cart=self.cart, product_id=self.product.pk, quantity=6)
        other = make_product(sku="P2")
        with self.assertRaises(CartItemNotFoundError):
            services.update_cart_item_quantity(cart=self.cart, product_id=other.pk, quantity=1)
        self.assertEqual(CartItem.objects.get().quantity, 3)  # هیچ‌کدام چیزی را عوض نکردند

    def test_remove_item(self):
        services.remove_item(cart=self.cart, product_id=self.product.pk)
        self.assertEqual(CartItem.objects.count(), 0)
        with self.assertRaises(CartItemNotFoundError):
            services.remove_item(cart=self.cart, product_id=self.product.pk)

    def test_converted_cart_cannot_be_changed(self):
        self.cart.status = Cart.Status.CONVERTED
        self.cart.save()
        with self.assertRaises(CartNotActiveError):
            services.remove_item(cart=self.cart, product_id=self.product.pk)
        with self.assertRaises(CartNotActiveError):
            services.update_cart_item_quantity(cart=self.cart, product_id=self.product.pk, quantity=1)


class GetAndCleanCartTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="u1", password="x")

    def test_removes_inactive_and_out_of_stock_and_reports_them(self):
        good = make_product(sku="GOOD", stock=5)
        gone = make_product(sku="GONE", stock=5)
        off = make_product(sku="OFF", stock=5)
        for p in (good, gone, off):
            services.add_item(product_id=p.pk, quantity=2, user=self.user)
        # بعد از افزودن، موجودی یکی صفر و یکی غیرفعال می‌شود
        Product.objects.filter(pk=gone.pk).update(stock_quantity=0)
        Product.objects.filter(pk=off.pk).update(is_active=False)

        result = services.get_and_clean_cart(user=self.user)

        self.assertEqual([i.product_id for i in result["items"]], [good.pk])
        reasons = {r["product_id"]: r["reason"] for r in result["removed_items"]}
        self.assertEqual(reasons, {gone.pk: "out_of_stock", off.pk: "inactive"})
        self.assertEqual(CartItem.objects.count(), 1)

    def test_no_cart_returns_empty_and_creates_nothing(self):
        result = services.get_and_clean_cart(user=self.user)
        self.assertIsNone(result["cart"])
        self.assertEqual(result["items"], [])
        self.assertEqual(Cart.objects.count(), 0)


class MergeTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="u1", password="x")
        self.a = make_product(sku="A", stock=10)
        self.b = make_product(sku="B", stock=10)
        self.c = make_product(sku="C", stock=10)

    def test_sums_quantities_keeps_all_items_and_retires_guest_cart(self):
        # مهمان: A=2, B=1  | کاربر: A=3, C=2   ->  A=5, B=1, C=2
        services.add_item(product_id=self.a.pk, quantity=2, guest_token="g1")
        services.add_item(product_id=self.b.pk, quantity=1, guest_token="g1")
        services.add_item(product_id=self.a.pk, quantity=3, user=self.user)
        services.add_item(product_id=self.c.pk, quantity=2, user=self.user)

        result = services.merge_guest_cart_into_user_cart(guest_token="g1", user=self.user)

        quantities = {i.product_id: i.quantity for i in selectors.get_cart_items(result["user_cart"])}
        self.assertEqual(quantities, {self.a.pk: 5, self.b.pk: 1, self.c.pk: 2})
        self.assertEqual(Cart.objects.filter(status=Cart.Status.MERGED).count(), 1)
        self.assertIsNone(selectors.get_active_cart(guest_token="g1"))
        self.assertEqual(Cart.objects.filter(user=self.user, status=Cart.Status.ACTIVE).count(), 1)

    def test_guest_items_move_when_user_has_no_cart(self):
        services.add_item(product_id=self.a.pk, quantity=2, guest_token="g1")
        result = services.merge_guest_cart_into_user_cart(guest_token="g1", user=self.user)
        self.assertEqual(result["user_cart"].user, self.user)
        self.assertEqual(CartItem.objects.filter(cart=result["user_cart"]).get().quantity, 2)

    def test_clamps_to_stock_and_skips_unavailable(self):
        services.add_item(product_id=self.a.pk, quantity=6, guest_token="g1")
        services.add_item(product_id=self.b.pk, quantity=1, guest_token="g1")
        services.add_item(product_id=self.c.pk, quantity=1, guest_token="g1")
        services.add_item(product_id=self.a.pk, quantity=6, user=self.user)
        Product.objects.filter(pk=self.b.pk).update(stock_quantity=0)
        Product.objects.filter(pk=self.c.pk).update(is_active=False)

        result = services.merge_guest_cart_into_user_cart(guest_token="g1", user=self.user)

        # A: 6+6=12 ولی موجودی ۱۰ است -> ۱۰
        self.assertEqual(result["adjusted"], [{"product_id": self.a.pk, "requested_quantity": 12, "final_quantity": 10}])
        reasons = {s["product_id"]: s["reason"] for s in result["skipped"]}
        self.assertEqual(reasons, {self.b.pk: "out_of_stock", self.c.pk: "inactive"})
        self.assertEqual(CartItem.objects.filter(cart=result["user_cart"]).get().quantity, 10)

    def test_no_guest_cart_or_no_token_creates_nothing(self):
        result = services.merge_guest_cart_into_user_cart(guest_token="nope", user=self.user)
        self.assertFalse(result["guest_cart_found"])
        result = services.merge_guest_cart_into_user_cart(guest_token="", user=self.user)
        self.assertFalse(result["guest_cart_found"])
        self.assertEqual(Cart.objects.count(), 0)

    def test_all_guest_items_unavailable_creates_no_user_cart(self):
        services.add_item(product_id=self.a.pk, quantity=1, guest_token="g1")
        Product.objects.filter(pk=self.a.pk).update(stock_quantity=0)
        result = services.merge_guest_cart_into_user_cart(guest_token="g1", user=self.user)
        self.assertIsNone(result["user_cart"])
        self.assertEqual(Cart.objects.filter(user=self.user).count(), 0)
        self.assertEqual(Cart.objects.filter(status=Cart.Status.MERGED).count(), 1)
