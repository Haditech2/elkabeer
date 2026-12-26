from django.contrib import admin
from .models import GateAccessCode, GateShiftLog, SecurityIncident


@admin.register(GateAccessCode)
class GateAccessCodeAdmin(admin.ModelAdmin):
    list_display = ('code', 'visitor_name', 'pass_type', 'member', 'valid_until', 'status')
    list_filter = ('pass_type', 'status', 'is_single_use')
    search_fields = ('code', 'visitor_name', 'member__full_name', 'vehicle_plate')


@admin.register(SecurityIncident)
class SecurityIncidentAdmin(admin.ModelAdmin):
    list_display = ('incident_code', 'title', 'category', 'severity', 'location', 'status', 'created_at')
    list_filter = ('category', 'severity', 'status')
    search_fields = ('incident_code', 'title', 'location')


@admin.register(GateShiftLog)
class GateShiftLogAdmin(admin.ModelAdmin):
    list_display = ('shift_type', 'officer', 'logged_at')
    list_filter = ('shift_type',)
