from django.conf import settings
from django.db import models


class EstateCharge(models.Model):
    """Approved estate dues, levies, and charges payable by members."""

    class Category(models.TextChoices):
        SECURITY_DUE = 'security_due', 'Security & Gate Due'
        DEVELOPMENT_LEVY = 'development_levy', 'Development Levy'
        SANITATION = 'sanitation', 'Environmental & Sanitation'
        INFRASTRUCTURE = 'infrastructure', 'Light & Infrastructure Levy'
        OTHER = 'other', 'Other Estate Charge'

    class TargetRelationship(models.TextChoices):
        ALL = 'all', 'All Estate Members'
        RESIDENT_OWNER = 'resident_owner', 'Resident House Owners Only'
        NON_RESIDENT_LANDLORD = 'non_resident_landlord', 'Non-Resident Landlords Only'
        TENANT = 'tenant', 'Tenants Only'

    title = models.CharField(max_length=180)
    category = models.CharField(max_length=30, choices=Category.choices, default=Category.SECURITY_DUE)
    description = models.TextField()
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    due_date = models.DateField(null=True, blank=True)
    target_relationship = models.CharField(
        max_length=30,
        choices=TargetRelationship.choices,
        default=TargetRelationship.ALL,
    )
    is_mandatory = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name='created_charges',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-is_active', 'due_date', '-created_at']

    def __str__(self):
        return f'{self.title} (₦{self.amount:,.2f})'

    def applies_to(self, user) -> bool:
        if self.target_relationship == self.TargetRelationship.ALL:
            return True
        return user.property_relationship == self.target_relationship


class MemberPayment(models.Model):
    """Tracks member payment transactions and receipts without ever storing card details."""

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        SUCCESS = 'success', 'Successful'
        FAILED = 'failed', 'Failed'

    member = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='payments',
    )
    charge = models.ForeignKey(
        EstateCharge,
        on_delete=models.PROTECT,
        related_name='payments',
    )
    reference = models.CharField(max_length=64, unique=True)
    receipt_number = models.CharField(max_length=64, unique=True, null=True, blank=True)

    base_amount = models.DecimalField(max_digits=12, decimal_places=2)
    gateway_fee = models.DecimalField(max_digits=10, decimal_places=2)
    total_amount = models.DecimalField(max_digits=12, decimal_places=2)

    payment_service = models.CharField(max_length=80, default='Paystack (Nigeria)')
    channel = models.CharField(max_length=40, blank=True)
    masked_instrument = models.CharField(max_length=80, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    gateway_response = models.CharField(max_length=255, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    is_reconciled = models.BooleanField(default=False)
    reconciled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='reconciled_payments',
    )
    reconciled_at = models.DateTimeField(null=True, blank=True)
    reconciliation_note = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.reference} — {self.member.full_name} — {self.get_status_display()}'
