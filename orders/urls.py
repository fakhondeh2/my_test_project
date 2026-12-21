from django.urls import path

from . import views

# با پیشوند api/orders/ در config/urls.py وصل می‌شوند
urlpatterns = [
    path("", views.OrderListCreateView.as_view(), name="order-list-create"),
    path("<int:order_id>/", views.OrderDetailView.as_view(), name="order-detail"),
    path("<int:order_id>/cancel/", views.OrderCancelView.as_view(), name="order-cancel"),
]
