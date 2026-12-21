from django.urls import path

from . import views

# همه‌ی این آدرس‌ها با پیشوند api/cart/ در config/urls.py وصل می‌شوند
urlpatterns = [
    path("", views.CartView.as_view(), name="cart-detail"),
    path("items/", views.CartItemsView.as_view(), name="cart-items"),
    path("items/<int:product_id>/", views.CartItemDetailView.as_view(), name="cart-item-detail"),
    path("merge/", views.CartMergeView.as_view(), name="cart-merge"),
]
