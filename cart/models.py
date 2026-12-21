from django.conf import settings
from django.db import models
from django.db.models import Q


class Cart(models.Model):
    """A shopping cart owned by exactly ONE identity: a user OR a guest token.

    The cart never stores prices. Prices are always read live from Product.
    A cart row is only created when the first item is added (see services.py).
    """

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"                      # currently in use
        CONVERTED = "converted", "Converted (paid)"      # a purchase succeeded; kept for history
        MERGED = "merged", "Merged into user cart"       # guest cart moved into a user cart

    # Owner type 1: a logged-in user (null for guest carts)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="carts",
    )
    # Owner type 2: a guest identified by a random token (null for user carts)
    guest_token = models.CharField(max_length=64, null=True, blank=True)

    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            # Rule: a user can have only ONE active cart (old converted carts are allowed).
            models.UniqueConstraint(
                fields=["user"],
                condition=Q(status="active", user__isnull=False),
                name="cart_one_active_cart_per_user",
            ),
            # Same rule for a guest token.
            models.UniqueConstraint(
                fields=["guest_token"],
                condition=Q(status="active", guest_token__isnull=False),
                name="cart_one_active_cart_per_guest_token",
            ),
            # A cart must have exactly one owner: (user and no token) OR (token and no user).
            models.CheckConstraint(
                condition=(
                    (Q(user__isnull=False) & Q(guest_token__isnull=True))
                    | (Q(user__isnull=True) & Q(guest_token__isnull=False))
                ),
                name="cart_exactly_one_owner",
            ),
        ]

    def __str__(self):
        owner = f"user={self.user_id}" if self.user_id else f"guest={self.guest_token}"
        return f"Cart#{self.pk} ({owner}, {self.status})"


class CartItem(models.Model):
    """One product line inside a cart, with its quantity."""

    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name="items")
    # PROTECT: a product that is inside a cart cannot be deleted (use is_active=False instead).
    # related_name="+" means we don't need product.<something> to reach cart items.
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            # One row per product per cart: adding again must increase the quantity, not add a row.
            models.UniqueConstraint(fields=["cart", "product"], name="cartitem_unique_product_per_cart"),
            # Quantity must be at least 1 (to remove an item we delete the row).
            models.CheckConstraint(condition=Q(quantity__gt=0), name="cartitem_quantity_gt_0"),
        ]

    def __str__(self):
        return f"{self.quantity} x product {self.product_id} in cart {self.cart_id}"
