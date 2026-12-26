"""Viewهای API پرداخت.

درگاه واقعی نداریم، پس نتیجه‌ی پرداخت را با یک endpoint «شبیه‌سازی» اعلام می‌کنیم.
این endpoint فقط در حالت DEBUG کار می‌کند؛ وگرنه هر کاربری می‌توانست سفارش خودش را
بدون پرداخت «پرداخت‌شده» کند!
"""
from django.conf import settings
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from cart.exceptions import CartError
from orders.exceptions import OrderError
from orders import services as order_services
from orders.serializers import OrderSerializer
from orders.views import ERROR_STATUS as ORDER_ERROR_STATUS
from orders.views import error_response

from . import selectors, services
from .exceptions import (
    InvalidPaymentStateError,
    OrderNotPayableError,
    PaymentAmountMismatchError,
    PaymentError,
    PaymentNotFoundError,
)
from .serializers import PaymentSerializer, SimulatePaymentSerializer

ERROR_STATUS = {
    **ORDER_ERROR_STATUS,
    PaymentNotFoundError: status.HTTP_404_NOT_FOUND,
    OrderNotPayableError: status.HTTP_409_CONFLICT,
    InvalidPaymentStateError: status.HTTP_409_CONFLICT,
    PaymentAmountMismatchError: status.HTTP_400_BAD_REQUEST,
}
HANDLED_ERRORS = (CartError, OrderError, PaymentError)


class PayOrderView(APIView):
    """POST /api/orders/<order_id>/pay/  -> شروع پرداخت برای یک سفارش در انتظار پرداخت"""

    permission_classes = [IsAuthenticated]

    def post(self, request, order_id):
        order_services.expire_overdue_orders(user=request.user)  # انقضا بیرون از transaction ذخیره شود
        try:
            payment = services.initiate_payment(order_id=order_id, user=request.user)
        except HANDLED_ERRORS as exc:
            return error_response(exc, ERROR_STATUS)
        return Response(PaymentSerializer(payment).data, status=status.HTTP_201_CREATED)


class SimulatePaymentView(APIView):
    """POST /api/payments/<payment_id>/simulate/  -> اعلام نتیجه‌ی پرداخت (فقط برای تست)

    بدنه: {"result": "success"} یا {"result": "failure", "reason": "..."}
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, payment_id):
        if not settings.DEBUG:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = SimulatePaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            payment = selectors.get_user_payment(payment_id=payment_id, user=request.user)
            if payment is None:
                raise PaymentNotFoundError(f"Payment {payment_id} not found.")

            if serializer.validated_data["result"] == "success":
                # درگاه «مبلغ تأییدشده» را می‌فرستد؛ اینجا همان مبلغ خود پرداخت را می‌فرستیم
                result = services.finalize_payment_and_order(
                    payment_id=payment.pk, verified_amount=payment.amount
                )
                return Response(
                    {
                        "payment": PaymentSerializer(result["payment"]).data,
                        "order": OrderSerializer(result["order"]).data,
                        "already_paid": result["already_paid"],
                    }
                )

            failed = services.record_unsuccessful_payment(
                payment_id=payment.pk, reason=serializer.validated_data["reason"]
            )
            return Response({"payment": PaymentSerializer(failed).data})
        except HANDLED_ERRORS as exc:
            return error_response(exc, ERROR_STATUS)
