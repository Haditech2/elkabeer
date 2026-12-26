from datetime import timedelta
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from portal.models import AuditLog
from .models import GateAccessCode, GateShiftLog, SecurityIncident


class SecurityModuleTests(TestCase):
    def setUp(self):
        self.resident = User.objects.create_user(
            phone_number='08030000041',
            full_name='Standard Resident',
            street_name='Peace Avenue',
            house_number='10',
            password='Password@123',
            role=User.Role.MEMBER,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        self.guard = User.objects.create_user(
            phone_number='08030000042',
            full_name='Gatehouse Guard',
            street_name='Gatehouse Road',
            house_number='Post 1',
            password='Password@123',
            role=User.Role.MEMBER,
            approval_status=User.ApprovalStatus.APPROVED,
            is_security_officer=True,
            security_post='Main Gate Guard',
        )

    def test_security_console_incidents_and_shift_logs_access_control(self):
        # Regular resident cannot open Security Operations console or logbook
        self.client.force_login(self.resident)
        self.assertRedirects(self.client.get(reverse('security:dashboard')), reverse('portal:dashboard'))
        self.assertRedirects(self.client.get(reverse('security:incidents')), reverse('portal:dashboard'))

        # Designated security personnel can access Security Console, log incident, update it, and log shift
        self.client.force_login(self.guard)
        console = self.client.get(reverse('security:dashboard'))
        self.assertEqual(console.status_code, 200)
        self.assertContains(console, 'Security Operations')

        self.client.post(
            reverse('security:incident_create'),
            {
                'title': 'Perimeter gate lock inspection',
                'category': SecurityIncident.Category.PATROL_OBSERVATION,
                'severity': SecurityIncident.Severity.MEDIUM,
                'location': 'East Gate',
                'description': 'Padlock replaced during patrol.',
            },
        )
        incident = SecurityIncident.objects.get(title='Perimeter gate lock inspection')
        self.assertTrue(incident.incident_code.startswith('SEC-'))

        self.client.post(
            reverse('security:incident_update', args=[incident.pk]),
            {
                'status': SecurityIncident.Status.RESOLVED,
                'severity': SecurityIncident.Severity.LOW,
                'resolution_notes': 'Heavy-duty lock installed.',
            },
        )
        incident.refresh_from_db()
        self.assertEqual(incident.status, SecurityIncident.Status.RESOLVED)
        self.assertEqual(incident.resolved_by, self.guard)

        self.client.post(
            reverse('security:shift_log_create'),
            {
                'shift_type': GateShiftLog.ShiftType.NIGHT_GATE,
                'checkpoint_summary': 'All quiet at main Keffi gate.',
            },
        )
        self.assertTrue(GateShiftLog.objects.filter(officer=self.guard).exists())
        self.assertTrue(AuditLog.objects.filter(action='security_incident_logged', target_id=incident.incident_code).exists())

        # Resident gate lookup works cleanly without gate codes
        lookup_resp = self.client.get(reverse('security:resident_lookup') + '?q=Peace')
        self.assertEqual(lookup_resp.status_code, 200)
        self.assertContains(lookup_resp, 'Standard Resident')

    def test_gate_code_routes_redirect_when_disabled(self):
        self.client.force_login(self.guard)
        console = self.client.get(reverse('security:dashboard'))
        self.assertNotContains(console, 'Quick gate code lookup')
        self.assertRedirects(self.client.get(reverse('security:gate_code_verify')), reverse('security:dashboard'))
