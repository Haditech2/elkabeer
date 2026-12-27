from django import forms
from django.db.models import Q
from django.utils.text import slugify

from accounts.models import User
from .models import (
    Announcement,
    ChatMessage,
    Committee,
    EnquiryReport,
    EstateEmailLog,
    FundingRequest,
    FundingSpendingUpdate,
    PortalSettings,
)


class AnnouncementForm(forms.ModelForm):
    class Meta:
        model = Announcement
        fields = [
            'title',
            'category',
            'priority',
            'body',
            'event_date',
            'event_location',
            'attachment',
            'publish_at',
            'is_pinned',
            'is_published',
            'is_archived',
        ]
        labels = {
            'title': 'Headline',
            'category': 'Type',
            'priority': 'Priority Level',
            'body': 'Details',
            'event_date': 'Activity Date & Time (for Upcoming Activities)',
            'event_location': 'Venue / Location (Optional)',
            'attachment': 'Supporting Document or Image (Optional)',
            'publish_at': 'Scheduled Publish Time (Optional)',
            'is_pinned': 'Pin to Top of Board',
            'is_published': 'Publish Immediately',
            'is_archived': 'Archive Notice',
        }
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. Monthly Estate Sanitation Exercise'}),
            'category': forms.Select(attrs={'class': 'form-select'}),
            'priority': forms.Select(attrs={'class': 'form-select'}),
            'body': forms.Textarea(attrs={'class': 'form-textarea', 'rows': 4}),
            'event_date': forms.DateTimeInput(attrs={'class': 'form-input', 'type': 'datetime-local'}),
            'event_location': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. Estate Main Gate Pavilion'}),
            'attachment': forms.ClearableFileInput(attrs={'class': 'form-input'}),
            'publish_at': forms.DateTimeInput(attrs={'class': 'form-input', 'type': 'datetime-local'}),
        }


class CommitteeMemberChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        return f'{obj.full_name} · {obj.residence_label} ({obj.role_summary})'


class CommitteeInfoForm(forms.ModelForm):
    members = CommitteeMemberChoiceField(
        queryset=User.objects.none(),
        required=False,
        label='Committee Members',
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'committee-member-check'}),
    )

    class Meta:
        model = Committee
        fields = ['name', 'head', 'members', 'mandate', 'meeting_schedule', 'contact_info', 'status_update']
        labels = {
            'name': 'Committee Name',
            'head': 'Committee Head',
            'members': 'Committee Members',
            'mandate': 'Committee Mandate & Responsibilities',
            'meeting_schedule': 'Meeting Schedule',
            'contact_info': 'Contact / Desk Information',
            'status_update': 'Current Committee Update',
        }
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. Water & Borehole Committee'}),
            'head': forms.Select(attrs={'class': 'form-select'}),
            'mandate': forms.Textarea(attrs={'class': 'form-textarea', 'rows': 3, 'placeholder': 'Describe what this committee oversees and manages.'}),
            'meeting_schedule': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. First Saturday monthly, 10:00 AM'}),
            'contact_info': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'Phone or secretariat desk info'}),
            'status_update': forms.Textarea(attrs={'class': 'form-textarea', 'rows': 3, 'placeholder': 'Share latest committee updates for residents.'}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        approved = User.objects.filter(approval_status=User.ApprovalStatus.APPROVED).order_by('full_name')
        self.fields['head'].queryset = approved
        self.fields['head'].required = False
        self.fields['members'].queryset = approved
        self.fields['members'].required = False
        if not (user and user.is_estate_admin):
            self.fields.pop('name', None)
            self.fields.pop('head', None)

    def clean_name(self):
        name = (self.cleaned_data.get('name') or '').strip()
        if not name:
            raise forms.ValidationError('Please enter a committee name.')
        slug_val = slugify(name)
        if not slug_val:
            raise forms.ValidationError('Committee name must include letters or numbers.')
        qs = Committee.objects.filter(Q(name__iexact=name) | Q(slug=slug_val))
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError('A committee with that name already exists.')
        return name


class EnquiryReportForm(forms.ModelForm):
    class Meta:
        model = EnquiryReport
        fields = ['enquiry_type', 'committee', 'subject', 'message', 'attachment']
        labels = {
            'enquiry_type': 'Submission Type',
            'committee': 'Direct To Committee (Optional)',
            'subject': 'Subject',
            'message': 'Description / Details',
            'attachment': 'Supporting Photo or Document (Optional)',
        }
        widgets = {
            'enquiry_type': forms.Select(attrs={'class': 'form-select'}),
            'committee': forms.Select(attrs={'class': 'form-select'}),
            'subject': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'Brief summary of your enquiry or issue'}),
            'message': forms.Textarea(attrs={'class': 'form-textarea', 'rows': 4, 'placeholder': 'Include street, house number, or details if reporting an estate issue.'}),
            'attachment': forms.ClearableFileInput(attrs={'class': 'form-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['committee'].empty_label = 'General Estate Management'
        self.fields['committee'].required = False


class EnquiryResponseForm(forms.ModelForm):
    class Meta:
        model = EnquiryReport
        fields = ['committee', 'status', 'response', 'internal_notes']
        labels = {
            'committee': 'Assigned Committee',
            'status': 'Report Status',
            'response': 'Member-Visible Response',
            'internal_notes': 'Internal Administrative Notes (Hidden from Member)',
        }
        widgets = {
            'committee': forms.Select(attrs={'class': 'form-select'}),
            'status': forms.Select(attrs={'class': 'form-select'}),
            'response': forms.Textarea(attrs={'class': 'form-textarea', 'rows': 3, 'placeholder': 'Official response visible to the resident...'}),
            'internal_notes': forms.Textarea(attrs={'class': 'form-textarea', 'rows': 2, 'placeholder': 'Internal notes for admins and committee heads only...'}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['committee'].empty_label = 'General Estate Management'
        self.fields['committee'].required = False
        if user and not user.is_estate_admin:
            self.fields.pop('committee', None)


class FundingRequestForm(forms.ModelForm):
    class Meta:
        model = FundingRequest
        fields = [
            'committee',
            'title',
            'priority',
            'amount_requested',
            'expected_date',
            'purpose',
            'detailed_justification',
            'breakdown',
            'supporting_document',
            'additional_comments',
        ]
        labels = {
            'committee': 'Requesting Committee',
            'title': 'Request Title',
            'priority': 'Priority Level',
            'amount_requested': 'Amount Requested (₦)',
            'expected_date': 'Expected Implementation Date (Optional)',
            'purpose': 'Purpose of Funding',
            'detailed_justification': 'Detailed Justification (Optional)',
            'breakdown': 'Budget / Itemized Cost Breakdown',
            'supporting_document': 'Supporting Quotation or Document (Optional)',
            'additional_comments': 'Additional Comments (Optional)',
        }
        widgets = {
            'committee': forms.Select(attrs={'class': 'form-select'}),
            'title': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. Repair of Gatehouse Solar Floodlights'}),
            'priority': forms.Select(attrs={'class': 'form-select'}),
            'amount_requested': forms.NumberInput(attrs={'class': 'form-input', 'step': '0.01', 'min': '100'}),
            'expected_date': forms.DateInput(attrs={'class': 'form-input', 'type': 'date'}),
            'purpose': forms.Textarea(attrs={'class': 'form-textarea', 'rows': 3, 'placeholder': 'Summarize what this funding is needed for.'}),
            'detailed_justification': forms.Textarea(attrs={'class': 'form-textarea', 'rows': 3, 'placeholder': 'Provide operational impact and resident benefit.'}),
            'breakdown': forms.Textarea(attrs={'class': 'form-textarea', 'rows': 4, 'placeholder': 'Item 1: ... - ₦...\nItem 2: ... - ₦...'}),
            'supporting_document': forms.ClearableFileInput(attrs={'class': 'form-input'}),
            'additional_comments': forms.Textarea(attrs={'class': 'form-textarea', 'rows': 2}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['priority'].required = False
        if user and not user.is_estate_admin:
            self.fields['committee'].queryset = Committee.objects.filter(head=user)
        else:
            self.fields['committee'].queryset = Committee.objects.all()

    def clean_priority(self):
        return self.cleaned_data.get('priority') or FundingRequest.Priority.NORMAL


class FundingSpendingUpdateForm(forms.ModelForm):
    class Meta:
        model = FundingSpendingUpdate
        fields = ['title', 'amount_spent', 'vendor_or_payee', 'receipt_reference', 'spent_date', 'supporting_document', 'notes']
        labels = {
            'title': 'Expenditure Item / Milestone',
            'amount_spent': 'Amount Spent (₦)',
            'vendor_or_payee': 'Vendor / Payee',
            'receipt_reference': 'Invoice / Receipt Reference',
            'spent_date': 'Date of Spend',
            'supporting_document': 'Upload Receipt / Supporting Document (Optional)',
            'notes': 'Spending Details',
        }
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. Purchase of 4 Solar Floodlight Units'}),
            'amount_spent': forms.NumberInput(attrs={'class': 'form-input', 'step': '0.01', 'min': '1'}),
            'vendor_or_payee': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'Supplier or contractor name'}),
            'receipt_reference': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. INV-2026-884'}),
            'spent_date': forms.DateInput(attrs={'class': 'form-input', 'type': 'date'}),
            'supporting_document': forms.ClearableFileInput(attrs={'class': 'form-input'}),
            'notes': forms.Textarea(attrs={'class': 'form-textarea', 'rows': 3}),
        }


def get_financial_officer_choices(exclude_user=None):
    qs = User.objects.filter(
        Q(is_financial_officer=True) | Q(role__in=[User.Role.SUPER_ADMIN, User.Role.ESTATE_CHAIRMAN]),
        approval_status=User.ApprovalStatus.APPROVED,
        is_active=True,
    ).order_by('role', 'full_name')
    if exclude_user:
        qs = qs.exclude(pk=exclude_user.pk)
    return qs


class ChatMessageForm(forms.ModelForm):
    class Meta:
        model = ChatMessage
        fields = ['topic', 'message']
        labels = {
            'topic': 'Notice / Message Tag',
            'message': 'Message or Member Notification',
        }
        widgets = {
            'topic': forms.Select(attrs={'class': 'form-select'}),
            'message': forms.Textarea(
                attrs={
                    'class': 'form-textarea',
                    'rows': 3,
                    'placeholder': 'Share a resident notice, light/water update, lost item, or message with neighbours...',
                }
            ),
        }


class PortalSettingsForm(forms.ModelForm):
    class Meta:
        model = PortalSettings
        fields = [
            'estate_name',
            'estate_location',
            'secretariat_phone',
            'chairman_phone',
            'security_desk_phone',
            'financial_approval_authority',
            'payment_fee_note',
        ]
        widgets = {
            'estate_name': forms.TextInput(attrs={'class': 'form-input'}),
            'estate_location': forms.TextInput(attrs={'class': 'form-input'}),
            'secretariat_phone': forms.TextInput(attrs={'class': 'form-input'}),
            'chairman_phone': forms.TextInput(attrs={'class': 'form-input'}),
            'security_desk_phone': forms.TextInput(attrs={'class': 'form-input'}),
            'financial_approval_authority': forms.TextInput(attrs={'class': 'form-input'}),
            'payment_fee_note': forms.TextInput(attrs={'class': 'form-input'}),
        }


class AdminEmailForm(forms.Form):
    dispatch_mode = forms.ChoiceField(
        label='Recipient Scope',
        choices=EstateEmailLog.DispatchMode.choices,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    recipient_member = forms.ModelChoiceField(
        label='Select Member (for Single Email)',
        queryset=User.objects.none(),
        required=False,
        empty_label='-- Select a member --',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    custom_email = forms.EmailField(
        label='Or Direct Email Address (Optional)',
        required=False,
        widget=forms.EmailInput(attrs={'class': 'form-input', 'placeholder': 'e.g. resident@example.com'}),
    )
    subject = forms.CharField(
        label='Email Subject',
        max_length=200,
        widget=forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. Monthly Security & Sanitation Notice'}),
    )
    message = forms.CharField(
        label='Message Body',
        widget=forms.Textarea(attrs={'class': 'form-textarea', 'rows': 6, 'placeholder': 'Write your official estate communication here...'}),
    )
    also_notify_in_app = forms.BooleanField(
        required=False,
        initial=True,
        label='Also post an in-app portal notification to targeted portal members',
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['recipient_member'].queryset = User.objects.filter(is_active=True).order_by('full_name')
        self.fields['recipient_member'].label_from_instance = (
            lambda u: f'{u.full_name} ({u.residence_label}) — {u.email or "No email"}'
        )

    def clean(self):
        cleaned = super().clean()
        mode = cleaned.get('dispatch_mode')
        member = cleaned.get('recipient_member')
        custom_email = (cleaned.get('custom_email') or '').strip()
        if mode == EstateEmailLog.DispatchMode.SINGLE:
            if not member and not custom_email:
                raise forms.ValidationError('Select a member or enter a direct email address for single email dispatch.')
            if member and not member.email and not custom_email:
                raise forms.ValidationError(
                    f'{member.full_name} does not have an email address recorded. Enter a direct email address below.'
                )
        return cleaned
