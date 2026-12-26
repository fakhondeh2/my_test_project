from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from cart import selectors as cart_selectors
from cart import services as cart_services
from cart.exceptions import InsufficientStockError
from cart.models import Cart
from catalog.models import Product
from orders import services as order_services
from orders.exceptions import OrderExpiredError, OrderNotFoundError
from orders.models import Order

from . import services
from .exceptions import (
    InvalidPaymentStateError,
    OrderNotPayableError,
    PaymentAmountMismatchError,
)
from .models import Payment


def make_product(sku="P1", price="10.00", stock=10):
    return Product.objects.create(name=f"Product {sku}", sku=sku, price=Decimal(price), stock_quantity=stock)


class PaymentTestBase(TestCase):
    """آماده‌سازی مشترک: کاربر، دو محصول، و سفارش «در انتظار پرداخت» (جمع کل 27.75)."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(username="u1", password="x")
        self.other = get_user_model().objects.create_user(username="u2", password="x")
        self.p1 = make_product("P1", "10.50", 5)
        self.p2 = make_product("P2", "2.25", 5)
        cart_services.add_item(product_id=self.p1.pk, quantity=2, user=self.user)
        cart_services.add_item(product_id=self.p2.pk, quantity=3, user=self.user)
        self.order = order_services.create_order_from_cart(user=self.user)["order"]

    def stock(self, product):
        product.refresh_from_db()
        return product.stock_quantity


class InitiatePaymentTests(PaymentTestBase):
    def test_creates_pending_payment_with_order_total(self):
        payment = services.initiate_payment(order_id=self.order.pk, user=self.user)
        self.assertEqual(payment.status, Payment.Status.PENDING)
        self.assertEqual(payment.amount, Decimal("27.75"))

    def test_second_call_returns_same_payment(self):
        first = services.initiate_payment(order_id=self.order.pk, user=self.user)
        second = services.initiate_payment(order_id=self.order.pk, user=self.user)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Payment.objects.count(), 1)

    def test_changed_cart_makes_old_order_unpayable_and_new_order_payable(self):
        old_payment = services.initiate_payment(order_id=self.order.pk, user=self.user)
        cart_services.add_item(product_id=self.p2.pk, quantity=1, user=self.user)  # سبد عوض شد
        new_order = order_services.create_order_from_cart(user=self.user)["order"]  # قبلی cancelled می‌شود

        with self.assertRaises(OrderNotPayableError):
            services.initiate_payment(order_id=self.order.pk, user=self.user)
        # پرداخت باز سفارش لغوشده هم دیگر نمی‌تواند موفق شود
        with self.assertRaises(OrderNotPayableError):
            services.finalize_payment_and_order(payment_id=old_payment.pk, verified_amount=old_payment.amount)

        new_payment = services.initiate_payment(order_id=new_order.pk, user=self.user)
        self.assertEqual(new_payment.amount, Decimal("30.00"))

    def test_expired_order_cannot_be_paid(self):
        Order.objects.filter(pk=self.order.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        with self.assertRaises(OrderExpiredError):
            services.initiate_payment(order_id=self.order.pk, user=self.user)
        self.assertEqual(Payment.objects.count(), 0)

    def test_other_users_order_and_unpayable_order(self):
        with self.assertRaises(OrderNotFoundError):
            services.initiate_payment(order_id=self.order.pk, user=self.other)
        order_services.cancel_pending_order(order_id=self.order.pk, user=self.user)
        with self.assertRaises(OrderNotPayableError):
            services.initiate_payment(order_id=self.order.pk, user=self.user)


class SuccessfulPaymentTests(PaymentTestBase):
    def setUp(self):
        super().setUp()
        self.payment = services.initiate_payment(order_id=self.order.pk, user=self.user)

    def test_success_updates_everything(self):
        result = services.finalize_payment_and_order(payment_id=self.payment.pk, verified_amount="27.75")

        self.assertFalse(result["already_paid"])
        self.assertEqual(result["payment"].status, Payment.Status.PAID)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PAID)
        self.assertIsNotNone(self.order.paid_at)
        self.assertEqual(self.stock(self.p1), 3)  # 5 - 2
        self.assertEqual(self.stock(self.p2), 2)  # 5 - 3
        self.assertEqual(Cart.objects.get().status, Cart.Status.CONVERTED)

    def test_new_cart_is_created_on_next_add_after_purchase(self):
        services.finalize_payment_and_order(payment_id=self.payment.pk, verified_amount="27.75")
        self.assertIsNone(cart_selectors.get_active_cart(user=self.user))  # خودکار سبد جدید نمی‌سازد
        cart_services.add_item(product_id=self.p1.pk, quantity=1, user=self.user)
        self.assertEqual(Cart.objects.count(), 2)  # قدیمی (converted) + جدید (active)
        self.assertEqual(Cart.objects.filter(status=Cart.Status.ACTIVE).count(), 1)

    def test_order_keeps_snapshot_price_even_if_product_price_changes_before_payment(self):
        Product.objects.filter(pk=self.p1.pk).update(price=Decimal("99.00"))
        services.finalize_payment_and_order(payment_id=self.payment.pk, verified_amount="27.75")
        self.assertEqual(self.order.items.get(product=self.p1).unit_price, Decimal("10.50"))

    def test_finalize_twice_is_safe(self):
        services.finalize_payment_and_order(payment_id=self.payment.pk, verified_amount="27.75")
        again = services.finalize_payment_and_order(payment_id=self.payment.pk, verified_amount="27.75")
        self.assertTrue(again["already_paid"])
        self.assertEqual(self.stock(self.p1), 3)  # موجودی فقط یک بار کم شده

    def test_wrong_amount_changes_nothing(self):
        with self.assertRaises(PaymentAmountMismatchError):
            services.finalize_payment_and_order(payment_id=self.payment.pk, verified_amount="1.00")
        self.assert_nothing_changed()

    def test_stock_gone_before_payment_changes_nothing(self):
        Product.objects.filter(pk=self.p2.pk).update(stock_quantity=1)  # سفارش ۳ تا می‌خواهد
        with self.assertRaises(InsufficientStockError):
            services.finalize_payment_and_order(payment_id=self.payment.pk, verified_amount="27.75")
        self.assertEqual(self.stock(self.p1), 5)  # حتی محصول اول هم کم نشد
        self.assertEqual(self.stock(self.p2), 1)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PENDING_PAYMENT)
        self.assertEqual(Cart.objects.get().status, Cart.Status.ACTIVE)

    def test_cancelled_order_cannot_be_paid(self):
        order_services.cancel_pending_order(order_id=self.order.pk, user=self.user)
        with self.assertRaises(OrderNotPayableError):
            services.finalize_payment_and_order(payment_id=self.payment.pk, verified_amount="27.75")
        self.assertEqual(self.stock(self.p1), 5)

    def assert_nothing_changed(self):
        self.assertEqual(self.stock(self.p1), 5)
        self.assertEqual(self.stock(self.p2), 5)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PENDING_PAYMENT)
        self.assertEqual(Cart.objects.get().status, Cart.Status.ACTIVE)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.PENDING)

    def test_success_after_deadline_is_rejected_and_nothing_changes(self):
        payment = services.initiate_payment(order_id=self.order.pk, user=self.user)
        Order.objects.filter(pk=self.order.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        with self.assertRaises(OrderExpiredError):
            services.finalize_payment_and_order(payment_id=payment.pk, verified_amount=payment.amount)
        self.assertEqual(self.stock(self.p1), 5)
        self.assertEqual(Cart.objects.get().status, Cart.Status.ACTIVE)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PENDING)


class UnsuccessfulPaymentTests(PaymentTestBase):
    def test_failed_payment_leaves_cart_order_and_stock_untouched(self):
        payment = services.initiate_payment(order_id=self.order.pk, user=self.user)
        failed = services.record_unsuccessful_payment(payment_id=payment.pk, reason="card declined")

        self.assertEqual(failed.status, Payment.Status.FAILED)
        self.assertEqual(failed.failure_reason, "card declined")
        self.assertEqual(Cart.objects.get().status, Cart.Status.ACTIVE)  # سبد غیرفعال نشد
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PENDING_PAYMENT)
        self.assertEqual(self.stock(self.p1), 5)

    def test_can_retry_after_failure_with_a_new_payment(self):
        first = services.initiate_payment(order_id=self.order.pk, user=self.user)
        services.record_unsuccessful_payment(payment_id=first.pk)
        second = services.initiate_payment(order_id=self.order.pk, user=self.user)
        self.assertNotEqual(first.pk, second.pk)
        services.finalize_payment_and_order(payment_id=second.pk, verified_amount="27.75")
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PAID)

    def test_cannot_fail_a_paid_payment_or_pay_a_failed_one(self):
        paid = services.initiate_payment(order_id=self.order.pk, user=self.user)
        services.finalize_payment_and_order(payment_id=paid.pk, verified_amount="27.75")
        with self.assertRaises(InvalidPaymentStateError):
            services.record_unsuccessful_payment(payment_id=paid.pk)

        cart_services.add_item(product_id=self.p1.pk, quantity=1, user=self.user)
        order2 = order_services.create_order_from_cart(user=self.user)["order"]
        failed = services.initiate_payment(order_id=order2.pk, user=self.user)
        services.record_unsuccessful_payment(payment_id=failed.pk)
        with self.assertRaises(InvalidPaymentStateError):
            services.finalize_payment_and_order(payment_id=failed.pk, verified_amount="10.50")
