from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APITestCase

from cart import services as cart_services
from catalog.models import Product

from .models import Order

ORDERS = "/api/orders/"


def make_product(sku="P1", price="10.50", stock=5):
    return Product.objects.create(name=f"Product {sku}", sku=sku, price=Decimal(price), stock_quantity=stock)


class OrderApiTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="u1", password="x")
        self.other = get_user_model().objects.create_user(username="u2", password="x")
        self.p1 = make_product("P1", "10.50", 5)
        self.p2 = make_product("P2", "2.25", 5)

    def fill_cart(self, user=None):
        user = user or self.user
        cart_services.add_item(product_id=self.p1.pk, quantity=2, user=user)
        cart_services.add_item(product_id=self.p2.pk, quantity=3, user=user)

    def test_requires_login(self):
        self.assertIn(self.client.post(ORDERS).status_code, (401, 403))
        self.assertIn(self.client.get(ORDERS).status_code, (401, 403))

    def test_checkout_creates_order(self):
        self.fill_cart()
        self.client.force_authenticate(self.user)

        first = self.client.post(ORDERS)
        self.assertEqual(first.status_code, 201)
        self.assertIsNone(first.data["replaced_order_id"])
        order = first.data["order"]
        self.assertEqual(order["status"], "pending_payment")
        self.assertIsNotNone(order["expires_at"])
        self.assertEqual(order["total_amount"], "27.75")
        self.assertEqual(len(order["items"]), 2)
        self.assertEqual(order["items"][0]["unit_price"], "10.50")
        self.assertEqual(order["items"][0]["line_total"], "21.00")

    def test_same_cart_again_is_409_and_changed_cart_replaces_order(self):
        self.fill_cart()
        self.client.force_authenticate(self.user)
        first = self.client.post(ORDERS).data["order"]

        again = self.client.post(ORDERS)  # سبد عوض نشده
        self.assertEqual(again.status_code, 409)
        self.assertEqual(again.data["error"], "OrderUnchangedError")
        self.assertEqual(Order.objects.count(), 1)

        cart_services.add_item(product_id=self.p1.pk, quantity=1, user=self.user)  # سبد عوض شد
        changed = self.client.post(ORDERS)
        self.assertEqual(changed.status_code, 201)
        self.assertEqual(changed.data["replaced_order_id"], first["id"])
        self.assertNotEqual(changed.data["order"]["id"], first["id"])
        self.assertEqual(self.client.get(f"{ORDERS}{first['id']}/").data["status"], "cancelled")

    def test_overdue_order_shows_as_expired_in_list_and_detail(self):
        self.fill_cart()
        self.client.force_authenticate(self.user)
        order_id = self.client.post(ORDERS).data["order"]["id"]
        Order.objects.filter(pk=order_id).update(expires_at=timezone.now() - timedelta(seconds=1))

        self.assertEqual(self.client.get(f"{ORDERS}{order_id}/").data["status"], "expired")
        self.assertEqual(self.client.get(ORDERS).data[0]["status"], "expired")
        self.assertEqual(self.client.post(f"{ORDERS}{order_id}/cancel/").status_code, 409)

    def test_checkout_empty_cart_is_400(self):
        self.client.force_authenticate(self.user)
        response = self.client.post(ORDERS)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["error"], "EmptyCartError")

    def test_checkout_with_too_much_quantity_is_409_with_numbers(self):
        self.fill_cart()
        Product.objects.filter(pk=self.p1.pk).update(stock_quantity=1)  # سبد ۲ تا دارد
        self.client.force_authenticate(self.user)
        response = self.client.post(ORDERS)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["requested"], 2)
        self.assertEqual(response.data["available"], 1)
        self.assertEqual(Order.objects.count(), 0)

    def test_list_and_detail_show_only_own_orders(self):
        self.fill_cart()
        self.fill_cart(self.other)
        self.client.force_authenticate(self.user)
        mine = self.client.post(ORDERS).data["order"]
        self.client.force_authenticate(self.other)
        theirs = self.client.post(ORDERS).data["order"]

        self.client.force_authenticate(self.user)
        listing = self.client.get(ORDERS)
        self.assertEqual([o["id"] for o in listing.data], [mine["id"]])
        self.assertEqual(self.client.get(f"{ORDERS}{mine['id']}/").status_code, 200)
        self.assertEqual(self.client.get(f"{ORDERS}{theirs['id']}/").status_code, 404)  # سفارش دیگران

    def test_cancel(self):
        self.fill_cart()
        self.client.force_authenticate(self.user)
        order_id = self.client.post(ORDERS).data["order"]["id"]

        response = self.client.post(f"{ORDERS}{order_id}/cancel/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "cancelled")
        self.assertEqual(self.client.post(f"{ORDERS}{order_id}/cancel/").status_code, 409)  # بار دوم

        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.post(f"{ORDERS}{order_id}/cancel/").status_code, 404)
