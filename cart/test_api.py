from decimal import Decimal

from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from catalog.models import Product

from .models import Cart, CartItem

CART = "/api/cart/"
ITEMS = "/api/cart/items/"
MERGE = "/api/cart/merge/"
GUEST = {"HTTP_X_GUEST_TOKEN": "guest-token-1"}  # هدر X-Guest-Token در تست‌ها این‌طور نوشته می‌شود


def make_product(sku="P1", price="10.50", stock=10, active=True):
    return Product.objects.create(
        name=f"Product {sku}", sku=sku, price=Decimal(price), stock_quantity=stock, is_active=active
    )


class GuestCartApiTests(APITestCase):
    def setUp(self):
        self.p1 = make_product("P1", "10.50", 5)
        self.p2 = make_product("P2", "2.25", 5)

    def test_add_items_and_get_cart_with_total(self):
        self.client.post(ITEMS, {"product_id": self.p1.pk, "quantity": 2}, format="json", **GUEST)
        response = self.client.post(ITEMS, {"product_id": self.p2.pk, "quantity": 3}, format="json", **GUEST)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["total"], "27.75")  # 2*10.50 + 3*2.25

        response = self.client.get(CART, **GUEST)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["items"]), 2)
        self.assertEqual(response.data["items"][0]["line_total"], "21.00")

    def test_same_product_twice_increases_quantity(self):
        self.client.post(ITEMS, {"product_id": self.p1.pk, "quantity": 2}, format="json", **GUEST)
        response = self.client.post(ITEMS, {"product_id": self.p1.pk, "quantity": 1}, format="json", **GUEST)
        self.assertEqual(response.data["items"][0]["quantity"], 3)

    def test_missing_header_is_400_and_creates_no_cart(self):
        response = self.client.post(ITEMS, {"product_id": self.p1.pk, "quantity": 1}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Cart.objects.count(), 0)

    def test_too_long_token_is_400(self):
        response = self.client.get(CART, HTTP_X_GUEST_TOKEN="x" * 65)
        self.assertEqual(response.status_code, 400)

    def test_insufficient_stock_is_409_with_numbers_and_cart_unchanged(self):
        response = self.client.post(ITEMS, {"product_id": self.p1.pk, "quantity": 6}, format="json", **GUEST)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["requested"], 6)
        self.assertEqual(response.data["available"], 5)
        self.assertEqual(Cart.objects.count(), 0)

    def test_bad_input_and_unknown_product(self):
        bad = self.client.post(ITEMS, {"product_id": self.p1.pk, "quantity": 0}, format="json", **GUEST)
        self.assertEqual(bad.status_code, 400)
        missing = self.client.post(ITEMS, {"product_id": 9999, "quantity": 1}, format="json", **GUEST)
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(Cart.objects.count(), 0)

    def test_update_and_remove(self):
        self.client.post(ITEMS, {"product_id": self.p1.pk, "quantity": 3}, format="json", **GUEST)
        url = f"{ITEMS}{self.p1.pk}/"

        response = self.client.patch(url, {"quantity": 1}, format="json", **GUEST)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["items"][0]["quantity"], 1)  # تنظیم شد، جمع نشد

        too_much = self.client.patch(url, {"quantity": 99}, format="json", **GUEST)
        self.assertEqual(too_much.status_code, 409)

        response = self.client.delete(url, **GUEST)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["items"], [])
        self.assertEqual(self.client.delete(url, **GUEST).status_code, 404)  # بار دوم: دیگر نیست

    def test_update_or_remove_without_any_cart_is_404(self):
        url = f"{ITEMS}{self.p1.pk}/"
        self.assertEqual(self.client.patch(url, {"quantity": 1}, format="json", **GUEST).status_code, 404)
        self.assertEqual(self.client.delete(url, **GUEST).status_code, 404)

    def test_get_cart_removes_unavailable_and_reports(self):
        self.client.post(ITEMS, {"product_id": self.p1.pk, "quantity": 1}, format="json", **GUEST)
        self.client.post(ITEMS, {"product_id": self.p2.pk, "quantity": 1}, format="json", **GUEST)
        Product.objects.filter(pk=self.p2.pk).update(stock_quantity=0)

        response = self.client.get(CART, **GUEST)
        self.assertEqual([i["product_id"] for i in response.data["items"]], [self.p1.pk])
        self.assertEqual(response.data["removed_items"][0]["reason"], "out_of_stock")

    def test_get_cart_without_cart_is_empty_and_creates_nothing(self):
        response = self.client.get(CART, **GUEST)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["items"], [])
        self.assertEqual(Cart.objects.count(), 0)


class UserCartApiTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="u1", password="x")
        self.p1 = make_product("P1", "10.00", 10)
        self.p2 = make_product("P2", "5.00", 10)

    def test_logged_in_user_uses_user_cart_and_ignores_guest_header(self):
        self.client.force_authenticate(self.user)
        self.client.post(ITEMS, {"product_id": self.p1.pk, "quantity": 2}, format="json", **GUEST)
        cart = Cart.objects.get()
        self.assertEqual(cart.user, self.user)
        self.assertIsNone(cart.guest_token)

    def test_merge_after_login(self):
        # 1) مهمان دو محصول در سبد می‌گذارد
        self.client.post(ITEMS, {"product_id": self.p1.pk, "quantity": 2}, format="json", **GUEST)
        self.client.post(ITEMS, {"product_id": self.p2.pk, "quantity": 1}, format="json", **GUEST)
        # 2) کاربر لاگین می‌کند و قبلاً هم p1 در سبدش داشته
        self.client.force_authenticate(self.user)
        self.client.post(ITEMS, {"product_id": self.p1.pk, "quantity": 3}, format="json")
        # 3) ادغام
        response = self.client.post(MERGE, **GUEST)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["guest_cart_found"])
        quantities = {i["product_id"]: i["quantity"] for i in response.data["cart"]["items"]}
        self.assertEqual(quantities, {self.p1.pk: 5, self.p2.pk: 1})
        self.assertEqual(response.data["cart"]["total"], "55.00")
        self.assertEqual(Cart.objects.filter(status=Cart.Status.MERGED).count(), 1)

    def test_merge_requires_login_and_header(self):
        self.assertIn(self.client.post(MERGE, **GUEST).status_code, (401, 403))  # لاگین نیست
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.post(MERGE).status_code, 400)  # هدر ندارد
        self.assertEqual(CartItem.objects.count(), 0)
