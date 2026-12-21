class PaymentError(Exception):
    """کلاس پایه‌ی همه‌ی خطاهای پرداخت."""


class PaymentNotFoundError(PaymentError):
    """پرداختی با این شماره پیدا نشد."""


class OrderNotPayableError(PaymentError):
    """سفارش در وضعیتی نیست که بشود پرداخت کرد (مثلاً لغو یا قبلاً پرداخت شده)."""


class InvalidPaymentStateError(PaymentError):
    """این کار در وضعیت فعلی پرداخت مجاز نیست."""


class PaymentAmountMismatchError(PaymentError):
    """مبلغ تأییدشده با مبلغ سفارش یکی نیست."""

    def __init__(self, expected, verified):
        super().__init__(f"Verified amount {verified} does not match expected {expected}.")
        self.expected = expected
        self.verified = verified
