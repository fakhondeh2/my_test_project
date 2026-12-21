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
