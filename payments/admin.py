from django.contrib import admin
from .models import EstateCharge, MemberPayment


@admin.register(EstateCharge)
class EstateChargeAdmin(admin.ModelAdmin):
    list_display = ('title', 'category', 'amount', 'target_relationship', 'due_date', 'is_active')
    list_filter = ('category', 'target_relationship', 'is_active')


@admin.register(MemberPayment)
class MemberPaymentAdmin(admin.ModelAdmin):
    list_display = ('reference', 'receipt_number', 'member', 'charge', 'base_amount', 'gateway_fee', 'status', 'is_reconciled')
    list_filter = ('status', 'is_reconciled', 'channel')
    search_fields = ('reference', 'receipt_number', 'member__full_name', 'member__phone_number')
