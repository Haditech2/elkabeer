from decimal import Decimal
from django.conf import settings
from django.db import models
from django.db.models import Sum
from django.utils.text import slugify


class Committee(models.Model):
    """Standing estate committees for El-Kabir Police Housing Estate."""

    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=140, unique=True, blank=True)
    head = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='headed_committees',
    )
    members = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name='committees_joined',
    )
    mandate = models.TextField()
    meeting_schedule = models.CharField(max_length=160, blank=True)
    contact_info = models.CharField(max_length=160, blank=True)
    status_update = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Announcement(models.Model):
    """Estate announcements, notices, and upcoming activities."""

    class Category(models.TextChoices):
        ANNOUNCEMENT = 'announcement', 'Announcement'
        NOTICE = 'notice', 'Official Notice'
        ACTIVITY = 'activity', 'Upcoming Activity'

    class Priority(models.TextChoices):
        NORMAL = 'normal', 'Standard'
        IMPORTANT = 'important', 'Important'
        URGENT = 'urgent', 'Urgent'

    title = models.CharField(max_length=200)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.ANNOUNCEMENT)
    priority = models.CharField(max_length=20, choices=Priority.choices, default=Priority.NORMAL)
    body = models.TextField()
    event_date = models.DateTimeField(null=True, blank=True)
    event_location = models.CharField(max_length=160, blank=True)
    attachment = models.FileField(upload_to='announcements/', null=True, blank=True)
    publish_at = models.DateTimeField(null=True, blank=True)
    is_pinned = models.BooleanField(default=False)
    is_published = models.BooleanField(default=True)
    is_archived = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name='announcements',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-is_pinned', '-created_at']

    def __str__(self):
        return self.title


class EnquiryReport(models.Model):
    """Resident enquiries, complaints, and estate issue reports."""

    class EnquiryType(models.TextChoices):
        ENQUIRY = 'enquiry', 'General Enquiry'
        ISSUE_REPORT = 'issue_report', 'Issue / Maintenance Report'
        SUGGESTION = 'suggestion', 'Suggestion'

    class Status(models.TextChoices):
        OPEN = 'open', 'Submitted'
        IN_REVIEW = 'in_review', 'Under Review'
        ASSIGNED = 'assigned', 'Assigned'
        IN_PROGRESS = 'in_progress', 'In Progress'
        RESOLVED = 'resolved', 'Resolved'
        CLOSED = 'closed', 'Closed'

    member = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='enquiries',
    )
    committee = models.ForeignKey(
        Committee,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='enquiries',
    )
    enquiry_type = models.CharField(max_length=20, choices=EnquiryType.choices, default=EnquiryType.ENQUIRY)
    subject = models.CharField(max_length=180)
    message = models.TextField()
    attachment = models.FileField(upload_to='enquiries/', null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    response = models.TextField(blank=True)
    internal_notes = models.TextField(blank=True, help_text='Internal notes visible only to admins and committee heads.')
    responded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='responded_enquiries',
    )
    responded_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.subject} ({self.get_status_display()})'


class FundingRequest(models.Model):
    """Committee funding request with multi-step review, forwarding, return, and approval."""

    class Priority(models.TextChoices):
        LOW = 'low', 'Low'
        NORMAL = 'normal', 'Normal'
        HIGH = 'high', 'High'
        URGENT = 'urgent', 'Urgent'

    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        SUBMITTED = 'submitted', 'Submitted'
        UNDER_REVIEW = 'under_review', 'Under Administrative Review'
        RETURNED = 'returned', 'Returned for Correction'
        FORWARDED = 'forwarded', 'Forwarded to Financial Officer'
        FINANCIAL_REVIEW = 'financial_review', 'Financial Review'
        AWAITING_FINAL = 'awaiting_final', 'Awaiting Final Approval'
        APPROVED = 'approved', 'Approved'
        REJECTED = 'rejected', 'Rejected'
        SPENDING_IN_PROGRESS = 'spending_in_progress', 'Spending in Progress'
        COMPLETED = 'completed', 'Completed'
        CLOSED = 'closed', 'Closed'

    request_code = models.CharField(max_length=32, unique=True, blank=True)
    committee = models.ForeignKey(
        Committee,
        on_delete=models.CASCADE,
        related_name='funding_requests',
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='submitted_funding_requests',
    )
    title = models.CharField(max_length=200)
    purpose = models.TextField()
    detailed_justification = models.TextField(blank=True)
    breakdown = models.TextField(blank=True)
    supporting_document = models.FileField(upload_to='funding_docs/', null=True, blank=True)
    priority = models.CharField(max_length=16, choices=Priority.choices, default=Priority.NORMAL)
    expected_date = models.DateField(null=True, blank=True)
    additional_comments = models.TextField(blank=True)
    amount_requested = models.DecimalField(max_digits=12, decimal_places=2)
    amount_approved = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SUBMITTED)
    assigned_officer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='assigned_funding_requests',
    )
    current_comment = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='reviewed_funding_requests',
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']

    def save(self, *args, **kwargs):
        is_new = self.pk is None
        super().save(*args, **kwargs)
        if is_new and not self.request_code:
            self.request_code = f'FR-{self.created_at.strftime("%Y")}-{self.pk:04d}'
            FundingRequest.objects.filter(pk=self.pk).update(request_code=self.request_code)

    def __str__(self):
        return f'{self.request_code or "FR"} — {self.title}'

    @property
    def total_spent(self) -> Decimal:
        agg = self.spending_updates.aggregate(total=Sum('amount_spent'))
        return agg['total'] or Decimal('0.00')

    @property
    def remaining_balance(self) -> Decimal:
        approved = self.amount_approved if self.amount_approved is not None else self.amount_requested
        return max(Decimal('0.00'), approved - self.total_spent)


class FundingWorkflowLog(models.Model):
    """Detailed audit of every action and financial officer comment on a funding request."""

    class Action(models.TextChoices):
        DRAFTED = 'drafted', 'Saved Draft'
        SUBMITTED = 'submitted', 'Submitted'
        RESUBMITTED = 'resubmitted', 'Corrected & Resubmitted'
        ADMIN_REVIEW = 'admin_review', 'Administrative Review'
        FORWARDED = 'forwarded', 'Forwarded for Financial Review'
        COMMENTED = 'commented', 'Financial Officer Comment'
        RECOMMENDED = 'recommended', 'Forwarded to Final Approver'
        RETURNED = 'returned', 'Returned for Correction'
        APPROVED = 'approved', 'Final Approval'
        REJECTED = 'rejected', 'Rejected'
        COMPLETED = 'completed', 'Marked Completed'
        CLOSED = 'closed', 'Closed'

    funding_request = models.ForeignKey(
        FundingRequest,
        on_delete=models.CASCADE,
        related_name='workflow_logs',
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name='funding_workflow_actions',
    )
    actor_role = models.CharField(max_length=100, blank=True)
    action = models.CharField(max_length=20, choices=Action.choices)
    previous_status = models.CharField(max_length=30, blank=True)
    new_status = models.CharField(max_length=30, blank=True)
    forwarded_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='funding_forwards_received',
    )
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']


class FundingSpendingUpdate(models.Model):
    """Spending updates and disbursement utilization records for approved funding requests."""

    funding_request = models.ForeignKey(
        FundingRequest,
        on_delete=models.CASCADE,
        related_name='spending_updates',
    )
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name='posted_spending_updates',
    )
    title = models.CharField(max_length=180)
    amount_spent = models.DecimalField(max_digits=12, decimal_places=2)
    vendor_or_payee = models.CharField(max_length=150, blank=True)
    receipt_reference = models.CharField(max_length=100, blank=True)
    supporting_document = models.FileField(upload_to='spending_docs/', null=True, blank=True)
    notes = models.TextField()
    spent_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-spent_date', '-created_at']


class AuditLog(models.Model):
    """System-wide audit trail showing who submitted, changed, or approved key records."""

    class Category(models.TextChoices):
        MEMBERSHIP = 'membership', 'Membership & Residence'
        PAYMENT = 'payment', 'Payments & Reconciliation'
        FUNDING = 'funding', 'Committee Funding'
        COMMITTEE = 'committee', 'Committees'
        COMMUNICATION = 'communication', 'Announcements & Events'
        ENQUIRY = 'enquiry', 'Enquiries & Issues'
        GATE_ACCESS = 'gate_access', 'Estate Gate Access'

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='audit_logs',
    )
    actor_name = models.CharField(max_length=150)
    actor_role = models.CharField(max_length=80, blank=True)
    action = models.CharField(max_length=64)
    category = models.CharField(max_length=30, choices=Category.choices)
    target_type = models.CharField(max_length=80)
    target_id = models.CharField(max_length=64, blank=True)
    summary = models.CharField(max_length=300)
    details = models.TextField(blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'[{self.created_at:%Y-%m-%d %H:%M}] {self.actor_name}: {self.summary}'


class PortalNotification(models.Model):
    """In-app notifications for approvals, funding actions, enquiry replies, and security alerts."""

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notifications',
    )
    title = models.CharField(max_length=160)
    message = models.CharField(max_length=280)
    link_url = models.CharField(max_length=240, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.recipient.full_name}: {self.title}'


class ChatMessage(models.Model):
    """Estate community chatroom messages where members drop notices and updates."""

    class Topic(models.TextChoices):
        GENERAL = 'general', 'General Update'
        ALERT = 'alert', 'Member Alert'
        UTILITY = 'utility', 'Light & Water'
        LOST_FOUND = 'lost_found', 'Lost & Found'
        QUESTION = 'question', 'Neighbour Question'

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='chat_messages',
    )
    topic = models.CharField(max_length=20, choices=Topic.choices, default=Topic.GENERAL)
    message = models.TextField(max_length=1000)
    is_pinned = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-is_pinned', 'created_at']

    def __str__(self):
        return f'{self.author.full_name}: {self.message[:40]}'


class PortalSettings(models.Model):
    """Configurable estate portal governance and contact settings."""

    estate_name = models.CharField(max_length=160, default='El-Kabir Police Housing Estate')
    estate_location = models.CharField(max_length=160, default='Keffi, Nasarawa State')
    secretariat_phone = models.CharField(max_length=30, default='08030000001')
    chairman_phone = models.CharField(max_length=30, default='08030000002')
    security_desk_phone = models.CharField(max_length=30, default='08030000030')
    financial_approval_authority = models.CharField(
        max_length=180,
        default='Super Admin and Second Super Admin (Estate Chairman)',
    )
    payment_fee_note = models.CharField(
        max_length=240,
        default='Paystack Nigeria: 1.5% + NGN 100 (NGN 100 waived below NGN 2,500; capped at NGN 2,000).',
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='updated_portal_settings',
    )
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.estate_name

    @classmethod
    def get_solo(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class EstateEmailLog(models.Model):
    """Audit history of general broadcasts and single-member emails sent by admins."""

    class DispatchMode(models.TextChoices):
        ALL_APPROVED = 'all_approved', 'All Verified Members'
        RESIDENT_OWNERS = 'resident_owner', 'Resident House Owners'
        LANDLORDS = 'non_resident_landlord', 'Non-Resident Landlords'
        TENANTS = 'tenant', 'Tenants'
        COMMITTEE_HEADS = 'committee_heads', 'Committee Heads'
        SINGLE = 'single', 'Single Member / Direct Email'

    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='sent_estate_emails',
    )
    dispatch_mode = models.CharField(max_length=30, choices=DispatchMode.choices, default=DispatchMode.ALL_APPROVED)
    recipient_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='received_estate_emails',
    )
    recipient_summary = models.CharField(max_length=255)
    recipients_count = models.PositiveIntegerField(default=0)
    subject = models.CharField(max_length=200)
    body = models.TextField()
    also_notify_in_app = models.BooleanField(default=True)
    status = models.CharField(max_length=20, default='sent')
    error_message = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.subject} ({self.recipients_count} recipients)'

