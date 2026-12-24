from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from catalog.models import Product
from orders import services as order_services
from payments import services as payment_services

from . import services as cart_services
from .models import Cart


class AdminPagesTests(TestCase):
    """مطمئن می‌شود صفحه‌ی همه‌ی مدل‌ها در admin بدون خطا باز می‌شود."""

    def setUp(self):
        User = get_user_model()
        self.admin_user = User.objects.create_superuser(username="admin", password="x")
        user = User.objects.create_user(username="u1", password="x")
        product = Product.objects.create(name="P", sku="P1", price=Decimal("5.00"), stock_quantity=5)
        cart_services.add_item(product_id=product.pk, quantity=1, user=user)            # سبد کاربر
        cart_services.add_item(product_id=product.pk, quantity=2, guest_token="g1")     # سبد مهمان
        order = order_services.create_order_from_cart(user=user)["order"]
        self.payment = payment_services.initiate_payment(order_id=order.pk, user=user)
        self.order = order
        self.client.force_login(self.admin_user)

    def test_changelist_pages_open(self):
        for name in ("catalog_product", "cart_cart", "cart_cartitem", "orders_order", "payments_payment"):
            response = self.client.get(f"/admin/{name.replace('_', '/', 1)}/")
            self.assertEqual(response.status_code, 200, name)

    def test_detail_pages_open(self):
        cart = Cart.objects.first()
        self.assertEqual(self.client.get(f"/admin/cart/cart/{cart.pk}/change/").status_code, 200)
        self.assertEqual(self.client.get(f"/admin/orders/order/{self.order.pk}/change/").status_code, 200)
        self.assertEqual(self.client.get(f"/admin/payments/payment/{self.payment.pk}/change/").status_code, 200)

    def test_cart_list_shows_owner_and_item_count(self):
        html = self.client.get("/admin/cart/cart/").content.decode()
        self.assertIn("guest: g1", html)
        self.assertIn("u1", html)
