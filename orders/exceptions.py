class OrderError(Exception):
    """کلاس پایه‌ی همه‌ی خطاهای سفارش."""


class EmptyCartError(OrderError):
    """سبد خالی است (یا بعد از حذف محصولات ناموجود خالی شد)."""


class OrderNotFoundError(OrderError):
    """سفارشی با این شماره برای این کاربر وجود ندارد."""


class InvalidOrderStateError(OrderError):
    """این کار در وضعیت فعلی سفارش مجاز نیست (مثلاً لغو سفارشی که پرداخت شده)."""

    def __init__(self, order_id, status, expected):
        super().__init__(f"Order {order_id} is '{status}', expected '{expected}'.")
        self.order_id = order_id
        self.status = status
        self.expected = expected
