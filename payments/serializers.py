from rest_framework import serializers

from .models import Payment


class PaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = ["id", "order", "provider", "status", "amount", "failure_reason", "paid_at", "created_at"]


class SimulatePaymentSerializer(serializers.Serializer):
    """بدنه‌ی درخواست شبیه‌سازی: {"result": "success"} یا {"result": "failure", "reason": "..."}"""

    result = serializers.ChoiceField(choices=["success", "failure"])
    reason = serializers.CharField(required=False, allow_blank=True, max_length=255, default="")
