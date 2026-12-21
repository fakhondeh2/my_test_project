from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from cart import selectors as cart_selectors
from cart import services as cart_services
from cart.exceptions import InsufficientStockError
from cart.models import Cart, CartItem
from catalog.models import Product

from . import services
from .exceptions import EmptyCartError, InvalidOrderStateError, OrderNotFoundError
from .models import Order, OrderItem


def make_product(sku="P1", price="10.00", stock=10, active=True):
    return Product.objects.create(
        name=f"Product {sku}", sku=sku, price=Decimal(price), stock_quantity=stock, is_active=active
    )


class CreateOrderTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="u1", password="x")
        self.p1 = make_product("P1", "10.50", 5)
        self.p2 = make_product("P2", "2.25", 5)

    def add(self, product, quantity):
        cart_services.add_item(product_id=product.pk, quantity=quantity, user=self.user)

    def test_creates_pending_order_with_snapshot_and_changes_nothing_else(self):
        self.add(self.p1, 2)
        self.add(self.p2, 3)

        result = services.create_order_from_cart(user=self.user)

        order = result["order"]
        self.assertTrue(result["created"])
        self.assertEqual(order.status, Order.Status.PENDING_PAYMENT)
        self.assertEqual(order.total_amount, Decimal("27.75"))
        self.assertEqual(order.items.count(), 2)
        # موجودی کم نشده و سبد هنوز فعال است (فقط پرداخت موفق این کارها را می‌کند)
        self.p1.refresh_from_db()
        self.assertEqual(self.p1.stock_quantity, 5)
        self.assertEqual(Cart.objects.get().status, Cart.Status.ACTIVE)

    def test_price_snapshot_does_not_change_when_product_price_changes(self):
        self.add(self.p1, 2)
        order = services.create_order_from_cart(user=self.user)["order"]

        Product.objects.filter(pk=self.p1.pk).update(price=Decimal("99.00"))

        # سفارش همان قیمت قدیمی را دارد ...
        self.assertEqual(order.items.get().unit_price, Decimal("10.50"))
        self.assertEqual(order.items.get().line_total, Decimal("21.00"))
        # ... ولی سبد از قیمت جدید استفاده می‌کند
        cart = cart_selectors.get_active_cart(user=self.user)
        self.assertEqual(cart_selectors.calculate_cart_total(cart), Decimal("198.00"))

    def test_empty_or_missing_cart_raises(self):
        with self.assertRaises(EmptyCartError):
            services.create_order_from_cart(user=self.user)  # اصلاً سبدی نیست
        self.assertEqual(Order.objects.count(), 0)

    def test_insufficient_stock_raises_and_creates_no_order(self):
        self.add(self.p1, 5)
        Product.objects.filter(pk=self.p1.pk).update(stock_quantity=3)  # بعد از افزودن موجودی کم شد
        with self.assertRaises(InsufficientStockError):
            services.create_order_from_cart(user=self.user)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(CartItem.objects.get().quantity, 5)  # سبد دست‌نخورده

    def test_zero_stock_item_is_removed_and_rest_is_ordered(self):
        self.add(self.p1, 1)
        self.add(self.p2, 1)
        Product.objects.filter(pk=self.p2.pk).update(stock_quantity=0)

        result = services.create_order_from_cart(user=self.user)

        self.assertEqual([i.product_id for i in result["order"].items.all()], [self.p1.pk])
        self.assertEqual(result["removed_cart_items"][0]["product_id"], self.p2.pk)
        self.assertEqual(CartItem.objects.count(), 1)  # از سبد هم حذف شد

    def test_all_items_out_of_stock_raises_but_cleanup_stays(self):
        self.add(self.p1, 1)
        Product.objects.filter(pk=self.p1.pk).update(stock_quantity=0)
        with self.assertRaises(EmptyCartError):
            services.create_order_from_cart(user=self.user)
        self.assertEqual(CartItem.objects.count(), 0)  # حذف محصول ناموجود برنگشت

    def test_second_checkout_reuses_pending_order_and_refreshes_it(self):
        self.add(self.p1, 1)
        first = services.create_order_from_cart(user=self.user)
        again = services.create_order_from_cart(user=self.user)
        self.assertFalse(again["created"])
        self.assertEqual(again["order"].pk, first["order"].pk)
        self.assertEqual(Order.objects.count(), 1)

        # سبد عوض شد -> همان سفارش با محتوای جدید به‌روز می‌شود، نه سفارش دوم
        self.add(self.p2, 2)
        updated = services.create_order_from_cart(user=self.user)["order"]
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(updated.items.count(), 2)
        self.assertEqual(updated.total_amount, Decimal("15.00"))  # 10.50 + 2*2.25
        self.assertEqual(OrderItem.objects.count(), 2)  # ردیف‌های قدیمی تکراری نشدند


class CancelOrderTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="u1", password="x")
        self.other = get_user_model().objects.create_user(username="u2", password="x")
        self.p1 = make_product("P1", "10.00", 5)
        cart_services.add_item(product_id=self.p1.pk, quantity=1, user=self.user)
        self.order = services.create_order_from_cart(user=self.user)["order"]

    def test_cancel_then_new_checkout_creates_new_order(self):
        cancelled = services.cancel_pending_order(order_id=self.order.pk, user=self.user)
        self.assertEqual(cancelled.status, Order.Status.CANCELLED)
        self.assertIsNotNone(cancelled.cancelled_at)
        self.assertEqual(Cart.objects.get().status, Cart.Status.ACTIVE)  # سبد دست‌نخورده

        again = services.create_order_from_cart(user=self.user)
        self.assertTrue(again["created"])
        self.assertNotEqual(again["order"].pk, self.order.pk)

    def test_cannot_cancel_twice_or_paid_or_other_users_order(self):
        services.cancel_pending_order(order_id=self.order.pk, user=self.user)
        with self.assertRaises(InvalidOrderStateError):
            services.cancel_pending_order(order_id=self.order.pk, user=self.user)

        paid = Order.objects.create(user=self.user, total_amount=Decimal("1.00"), status=Order.Status.PAID)
        with self.assertRaises(InvalidOrderStateError):
            services.cancel_pending_order(order_id=paid.pk, user=self.user)

        with self.assertRaises(OrderNotFoundError):
            services.cancel_pending_order(order_id=paid.pk, user=self.other)
