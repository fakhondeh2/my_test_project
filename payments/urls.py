from django.urls import path

from . import views

# با پیشوند api/ در config/urls.py وصل می‌شوند
urlpatterns = [
    path("orders/<int:order_id>/pay/", views.PayOrderView.as_view(), name="order-pay"),
    path("payments/<int:payment_id>/simulate/", views.SimulatePaymentView.as_view(), name="payment-simulate"),
]
