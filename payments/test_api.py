from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from cart.models import Cart
from catalog.models import Product
from orders.models import Order

GUEST = {"HTTP_X_GUEST_TOKEN": "guest-token-1"}


def make_product(sku="P1", price="10.50", stock=5):
    return Product.objects.create(name=f"Product {sku}", sku=sku, price=Decimal(price), stock_quantity=stock)


class PaymentApiTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="u1", password="x")
        self.other = get_user_model().objects.create_user(username="u2", password="x")
        self.p1 = make_product("P1", "10.50", 5)
        self.client.force_authenticate(self.user)
        # سبد را از طریق خود API پر می‌کنیم، بعد checkout
        self.client.post("/api/cart/items/", {"product_id": self.p1.pk, "quantity": 2}, format="json")
        self.order_id = self.client.post("/api/orders/").data["order"]["id"]

    def pay(self):
        return self.client.post(f"/api/orders/{self.order_id}/pay/")

    def simulate(self, payment_id, **body):
        return self.client.post(f"/api/payments/{payment_id}/simulate/", body, format="json")

    def test_pay_creates_pending_payment_and_repeat_returns_same(self):
        first = self.pay()
        self.assertEqual(first.status_code, 201)
        self.assertEqual(first.data["status"], "pending")
        self.assertEqual(first.data["amount"], "21.00")
        self.assertEqual(self.pay().data["id"], first.data["id"])

    def test_pay_other_users_or_cancelled_order(self):
        self.client.force_authenticate(self.other)
        self.assertEqual(self.pay().status_code, 404)
        self.client.force_authenticate(self.user)
        self.client.post(f"/api/orders/{self.order_id}/cancel/")
        self.assertEqual(self.pay().status_code, 409)

    def test_pay_expired_order_is_409(self):
        Order.objects.filter(pk=self.order_id).update(expires_at=timezone.now() - timedelta(seconds=1))
        response = self.pay()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Order.objects.get().status, Order.Status.EXPIRED)  # انقضا ذخیره شد

    def test_pay_requires_login(self):
        self.client.force_authenticate(None)
        self.assertIn(self.pay().status_code, (401, 403))

    def test_simulate_is_disabled_when_not_debug(self):
        payment_id = self.pay().data["id"]
        self.assertEqual(self.simulate(payment_id, result="success").status_code, 404)
        self.assertEqual(Order.objects.get().status, Order.Status.PENDING_PAYMENT)  # هیچ‌چیز عوض نشد

    @override_settings(DEBUG=True)
    def test_full_successful_flow(self):
        payment_id = self.pay().data["id"]
        response = self.simulate(payment_id, result="success")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["payment"]["status"], "paid")
        self.assertEqual(response.data["order"]["status"], "paid")
        self.p1.refresh_from_db()
        self.assertEqual(self.p1.stock_quantity, 3)
        self.assertEqual(Cart.objects.get().status, Cart.Status.CONVERTED)

        # بعد از خرید سبد فعالی نیست؛ نمایش سبد خالی است
        cart = self.client.get("/api/cart/")
        self.assertEqual(cart.data["items"], [])
        # اولین افزودن بعدی، سبد تازه می‌سازد
        self.client.post("/api/cart/items/", {"product_id": self.p1.pk, "quantity": 1}, format="json")
        self.assertEqual(Cart.objects.filter(status=Cart.Status.ACTIVE).count(), 1)
        self.assertEqual(Cart.objects.count(), 2)

        # شبیه‌سازی دوباره‌ی همان پرداخت: موجودی دوباره کم نمی‌شود
        again = self.simulate(payment_id, result="success")
        self.assertTrue(again.data["already_paid"])
        self.p1.refresh_from_db()
        self.assertEqual(self.p1.stock_quantity, 3)

    @override_settings(DEBUG=True)
    def test_failed_payment_keeps_cart_active_and_retry_works(self):
        payment_id = self.pay().data["id"]
        failed = self.simulate(payment_id, result="failure", reason="card declined")
        self.assertEqual(failed.status_code, 200)
        self.assertEqual(failed.data["payment"]["status"], "failed")
        self.assertEqual(Cart.objects.get().status, Cart.Status.ACTIVE)
        self.assertEqual(Order.objects.get().status, Order.Status.PENDING_PAYMENT)

        # پرداخت ناموفق را نمی‌شود موفق کرد
        self.assertEqual(self.simulate(payment_id, result="success").status_code, 409)

        # ولی می‌شود دوباره پرداخت را شروع کرد و این‌بار موفق شد
        retry_id = self.pay().data["id"]
        self.assertNotEqual(retry_id, payment_id)
        self.assertEqual(self.simulate(retry_id, result="success").data["order"]["status"], "paid")

    @override_settings(DEBUG=True)
    def test_stock_gone_before_payment_is_409_and_nothing_changes(self):
        payment_id = self.pay().data["id"]
        Product.objects.filter(pk=self.p1.pk).update(stock_quantity=1)  # سفارش ۲ تا می‌خواهد
        response = self.simulate(payment_id, result="success")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["available"], 1)
        self.assertEqual(Order.objects.get().status, Order.Status.PENDING_PAYMENT)
        self.assertEqual(Cart.objects.get().status, Cart.Status.ACTIVE)

    @override_settings(DEBUG=True)
    def test_simulate_validation_and_ownership(self):
        payment_id = self.pay().data["id"]
        self.assertEqual(self.simulate(payment_id, result="maybe").status_code, 400)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.simulate(payment_id, result="success").status_code, 404)
        self.assertEqual(self.simulate(9999, result="success").status_code, 404)
