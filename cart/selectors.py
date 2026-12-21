"""Read-only functions for the cart. Nothing here changes the database."""
from decimal import Decimal

from .exceptions import CartIdentityError
from .models import Cart


def validate_identity(user, guest_token):
    """Make sure we got exactly one of: a user, or a guest_token."""
    has_user = user is not None
    has_guest = bool(guest_token)
    if has_user == has_guest:  # both given, or neither given
        raise CartIdentityError("Provide exactly one of `user` or `guest_token`.")


def get_active_cart(*, user=None, guest_token=None):
    """Return the active cart of this identity, or None. Never creates a cart."""
    validate_identity(user, guest_token)
    carts = Cart.objects.filter(status=Cart.Status.ACTIVE)
    if user is not None:
        return carts.filter(user=user).first()
    return carts.filter(guest_token=guest_token).first()


def get_cart_items(cart):
    """All items of a cart, with their products loaded in the same query."""
    return cart.items.select_related("product").order_by("product_id")


def calculate_cart_total(cart):
    """Sum of price * quantity, using the CURRENT product prices."""
    total = Decimal("0.00")
    for item in get_cart_items(cart):
        total += item.product.price * item.quantity
    return total
