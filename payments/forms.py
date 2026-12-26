from django import forms
from .models import EstateCharge


class EstateChargeForm(forms.ModelForm):
    class Meta:
        model = EstateCharge
        fields = [
            'title',
            'category',
            'description',
            'amount',
            'due_date',
            'target_relationship',
            'is_mandatory',
            'is_active',
        ]
        labels = {
            'title': 'Charge / Levy Title',
            'category': 'Category',
            'description': 'Payment Purpose & Details',
            'amount': 'Amount Due (₦)',
            'due_date': 'Due Date (Optional)',
            'target_relationship': 'Applies To',
            'is_mandatory': 'Mandatory Estate Due',
            'is_active': 'Active for Payment',
        }
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. Monthly Security Levy — January 2027'}),
            'category': forms.Select(attrs={'class': 'form-select'}),
            'description': forms.Textarea(attrs={'class': 'form-textarea', 'rows': 3, 'placeholder': 'Explain what this estate charge covers.'}),
            'amount': forms.NumberInput(attrs={'class': 'form-input', 'step': '0.01', 'min': '100'}),
            'due_date': forms.DateInput(attrs={'class': 'form-input', 'type': 'date'}),
            'target_relationship': forms.Select(attrs={'class': 'form-select'}),
        }
