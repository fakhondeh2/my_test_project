from decimal import Decimal

from django.contrib.auth import get_user_model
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

    def test_checkout_creates_order_and_second_call_reuses_it(self):
        self.fill_cart()
        self.client.force_authenticate(self.user)

        first = self.client.post(ORDERS)
        self.assertEqual(first.status_code, 201)
        self.assertTrue(first.data["created"])
        order = first.data["order"]
        self.assertEqual(order["status"], "pending_payment")
        self.assertEqual(order["total_amount"], "27.75")
        self.assertEqual(len(order["items"]), 2)
        self.assertEqual(order["items"][0]["unit_price"], "10.50")
        self.assertEqual(order["items"][0]["line_total"], "21.00")

        second = self.client.post(ORDERS)
        self.assertEqual(second.status_code, 200)
        self.assertFalse(second.data["created"])
        self.assertEqual(second.data["order"]["id"], order["id"])
        self.assertEqual(Order.objects.count(), 1)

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
