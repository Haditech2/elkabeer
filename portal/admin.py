from django.contrib import admin
from .models import (
    Announcement,
    AuditLog,
    ChatMessage,
    Committee,
    EnquiryReport,
    FundingRequest,
    FundingSpendingUpdate,
    FundingWorkflowLog,
    PortalNotification,
)


@admin.register(Committee)
class CommitteeAdmin(admin.ModelAdmin):
    list_display = ('name', 'head', 'meeting_schedule', 'updated_at')
    prepopulated_fields = {'slug': ('name',)}


@admin.register(Announcement)
class AnnouncementAdmin(admin.ModelAdmin):
    list_display = ('title', 'category', 'priority', 'is_pinned', 'is_published', 'created_at')
    list_filter = ('category', 'priority', 'is_pinned', 'is_published')


@admin.register(EnquiryReport)
class EnquiryReportAdmin(admin.ModelAdmin):
    list_display = ('subject', 'member', 'committee', 'enquiry_type', 'status', 'created_at')
    list_filter = ('enquiry_type', 'status', 'committee')


@admin.register(FundingRequest)
class FundingRequestAdmin(admin.ModelAdmin):
    list_display = ('request_code', 'title', 'committee', 'amount_requested', 'amount_approved', 'status', 'assigned_officer')
    list_filter = ('status', 'committee')


admin.site.register(FundingWorkflowLog)
admin.site.register(FundingSpendingUpdate)


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'actor_name', 'category', 'action', 'summary')
    list_filter = ('category', 'action')


@admin.register(PortalNotification)
class PortalNotificationAdmin(admin.ModelAdmin):
    list_display = ('recipient', 'title', 'is_read', 'created_at')
    list_filter = ('is_read',)


@admin.register(ChatMessage)
class ChatMessageAdmin(admin.ModelAdmin):
    list_display = ('author', 'topic', 'is_pinned', 'created_at')
    list_filter = ('topic', 'is_pinned')
