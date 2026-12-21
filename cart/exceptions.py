class CartError(Exception):
    """Base class for all cart errors. Catch this to catch any cart problem."""


class InvalidQuantityError(CartError):
    """Quantity is not a positive integer."""


class ProductNotAvailableError(CartError):
    """Product does not exist or is not active."""


class InsufficientStockError(CartError):
    """Asked for more than the available stock."""

    def __init__(self, product_id, requested, available):
        super().__init__(f"Requested {requested} of product {product_id} but only {available} in stock.")
        # Keep the numbers so the API can return them to the client later.
        self.product_id = product_id
        self.requested = requested
        self.available = available


class CartIdentityError(CartError):
    """Exactly one of `user` / `guest_token` must be provided."""


class CartItemNotFoundError(CartError):
    """The product is not in the cart."""


class CartNotActiveError(CartError):
    """سبد دیگر فعال نیست (مثلاً قبلاً خرید شده) و نباید تغییر کند."""
