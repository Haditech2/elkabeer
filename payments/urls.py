from django.urls import path
from . import views

app_name = 'payments'

urlpatterns = [
    path('', views.payment_center_view, name='payment_center'),
    path('initiate/<int:charge_id>/', views.initiate_payment_view, name='initiate_payment'),
    path('checkout/<str:reference>/', views.sandbox_checkout_view, name='sandbox_checkout'),
    path('callback/', views.paystack_callback_view, name='paystack_callback'),
    path('verify-receipt/', views.verify_receipt_view, name='verify_receipt'),
    path('cancel/<str:reference>/', views.cancel_pending_payment_view, name='cancel_pending_payment'),
    path('receipt/<str:reference>/', views.receipt_view, name='receipt'),
    path('reconcile/', views.reconcile_list_view, name='reconcile_list'),
    path('reconcile/export/', views.export_ledger_csv_view, name='export_ledger_csv'),
    path('reconcile/<str:reference>/', views.reconcile_payment_view, name='reconcile_payment'),
    path('charges/create/', views.create_charge_view, name='create_charge'),
    path('charges/<int:charge_id>/edit/', views.edit_charge_view, name='edit_charge'),
    path('charges/<int:charge_id>/toggle/', views.toggle_charge_view, name='toggle_charge'),
]
