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


class OrderUnchangedError(OrderError):
    """سفارش در انتظار پرداخت همین سبد از قبل هست و محتوای سبد عوض نشده است."""

    def __init__(self, order_id):
        super().__init__(f"Order {order_id} already matches the current cart; pay it or change the cart.")
        self.order_id = order_id


class OrderExpiredError(OrderError):
    """مهلت پرداخت این سفارش تمام شده است."""

    def __init__(self, order_id):
        super().__init__(f"Order {order_id} has expired; please place a new order.")
        self.order_id = order_id
