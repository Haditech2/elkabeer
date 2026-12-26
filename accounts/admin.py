from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import PropertyRoom, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ['-date_joined']
    list_display = (
        'full_name',
        'phone_number',
        'street_name',
        'house_number',
        'property_relationship',
        'role',
        'is_financial_officer',
        'approval_status',
    )
    list_filter = ('role', 'approval_status', 'property_relationship', 'is_financial_officer')
    search_fields = ('full_name', 'phone_number', 'email', 'street_name', 'house_number')
    fieldsets = (
        (None, {'fields': ('phone_number', 'password')}),
        ('Personal & Residence', {
            'fields': (
                'full_name', 'email', 'street_name', 'house_number',
                'property_relationship', 'landlord_user', 'assigned_room',
                'landlord_name', 'landlord_phone', 'household_size',
            ),
        }),
        ('Role & Approval', {
            'fields': (
                'role', 'is_financial_officer', 'financial_title',
                'is_security_officer', 'security_post',
                'approval_status', 'approved_by', 'approved_at', 'rejection_reason',
            ),
        }),
        ('Permissions', {'fields': ('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions')}),
    )
    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': (
                'phone_number', 'full_name', 'street_name', 'house_number',
                'property_relationship', 'role', 'approval_status', 'password1', 'password2',
            ),
        }),
    )


@admin.register(PropertyRoom)
class PropertyRoomAdmin(admin.ModelAdmin):
    list_display = ('room_name', 'landlord', 'street_name', 'house_number', 'is_available', 'created_at')
    list_filter = ('is_available', 'street_name')
    search_fields = ('room_name', 'street_name', 'house_number', 'landlord__full_name', 'landlord__phone_number')
