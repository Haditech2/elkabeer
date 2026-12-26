from django import forms
from .models import GateAccessCode, GateShiftLog, SecurityIncident


class GateAccessCodeForm(forms.ModelForm):
    DURATION_CHOICES = [
        ('6', '6 Hours (Quick Visit / Delivery)'),
        ('12', '12 Hours (Day Pass)'),
        ('24', '24 Hours (1 Day)'),
        ('72', '3 Days (72 Hours)'),
        ('168', '7 Days (Household / Extended)'),
    ]
    duration_hours = forms.ChoiceField(
        choices=DURATION_CHOICES,
        initial='12',
        label='Validity Window',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    class Meta:
        model = GateAccessCode
        fields = ['pass_type', 'visitor_name', 'visitor_phone', 'vehicle_plate', 'purpose', 'is_single_use']
        labels = {
            'pass_type': 'Access Pass Type',
            'visitor_name': 'Full Name of Visitor / Recipient',
            'visitor_phone': 'Visitor Phone Number (Optional)',
            'vehicle_plate': 'Vehicle Plate Number (Optional)',
            'purpose': 'Purpose of Visit / Note for Gate Security',
            'is_single_use': 'Single-use code (expires immediately after gate check-in)',
        }
        widgets = {
            'pass_type': forms.Select(attrs={'class': 'form-select'}),
            'visitor_name': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. Malam Yusuf Abdullahi'}),
            'visitor_phone': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. 0803 111 2233'}),
            'vehicle_plate': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. KFF-412-AB'}),
            'purpose': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. Family visit / Plumbing repair'}),
        }


class SecurityIncidentForm(forms.ModelForm):
    class Meta:
        model = SecurityIncident
        fields = ['title', 'category', 'severity', 'location', 'description']
        labels = {
            'title': 'Incident Title',
            'category': 'Category',
            'severity': 'Severity Level',
            'location': 'Location / Street / Post',
            'description': 'Incident Details',
        }
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. Unverified vehicle at East Gate'}),
            'category': forms.Select(attrs={'class': 'form-select'}),
            'severity': forms.Select(attrs={'class': 'form-select'}),
            'location': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. Main Gatehouse / Peace Avenue'}),
            'description': forms.Textarea(attrs={'class': 'form-textarea', 'rows': 3}),
        }


class SecurityIncidentUpdateForm(forms.ModelForm):
    class Meta:
        model = SecurityIncident
        fields = ['status', 'severity', 'resolution_notes']
        widgets = {
            'status': forms.Select(attrs={'class': 'form-select'}),
            'severity': forms.Select(attrs={'class': 'form-select'}),
            'resolution_notes': forms.Textarea(attrs={'class': 'form-textarea', 'rows': 3, 'placeholder': 'Enter investigation or resolution details...'}),
        }


class GateShiftLogForm(forms.ModelForm):
    class Meta:
        model = GateShiftLog
        fields = ['shift_type', 'checkpoint_summary']
        labels = {
            'shift_type': 'Duty / Patrol Shift',
            'checkpoint_summary': 'Shift / Patrol Summary',
        }
        widgets = {
            'shift_type': forms.Select(attrs={'class': 'form-select'}),
            'checkpoint_summary': forms.Textarea(attrs={'class': 'form-textarea', 'rows': 2, 'placeholder': 'Log gate barrier status, patrol observations, or handover notes...'}),
        }
