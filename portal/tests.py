from decimal import Decimal
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import PropertyRoom, User
from payments.models import EstateCharge, MemberPayment
from payments.services import calculate_paystack_fee
from portal.models import (
    Announcement,
    AuditLog,
    Committee,
    EnquiryReport,
    FundingRequest,
    FundingWorkflowLog,
    PortalSettings,
)
from security.models import GateAccessCode


class EstatePortalTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            phone_number='08030000001',
            full_name='Super Admin',
            street_name='Command Close',
            house_number='1',
            password='Password@123',
        )
        self.chairman = User.objects.create_user(
            phone_number='08030000002',
            full_name='Estate Chairman',
            street_name='Command Close',
            house_number='2',
            password='Password@123',
            role=User.Role.ESTATE_CHAIRMAN,
            approval_status=User.ApprovalStatus.APPROVED,
            is_financial_officer=True,
        )
        self.fin_officer = User.objects.create_user(
            phone_number='08030000003',
            full_name='Estate Treasurer',
            street_name='Crescent A',
            house_number='5',
            password='Password@123',
            role=User.Role.MEMBER,
            approval_status=User.ApprovalStatus.APPROVED,
            is_financial_officer=True,
            financial_title='Estate Treasurer',
        )
        self.sec_head = User.objects.create_user(
            phone_number='08030000010',
            full_name='Security Head',
            street_name='Gate Road',
            house_number='3',
            password='Password@123',
            role=User.Role.COMMITTEE_HEAD,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        self.security_committee = Committee.objects.create(
            name='Security',
            head=self.sec_head,
            mandate='Estate gatehouse and patrol operations.',
        )

    def test_self_registration_landlord_room_selection_and_gating(self):
        # 1. Create a verified landlord with an available room and an unavailable room
        assigned_landlord = User.objects.create_user(
            phone_number='08031112222',
            full_name='Alh. Assigned Landlord',
            street_name='Peace Avenue',
            house_number='22',
            password='Password@123',
            property_relationship=User.PropertyRelationship.NON_RESIDENT_LANDLORD,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        self.client.force_login(assigned_landlord)
        self.client.post(
            reverse('accounts:room_create'),
            {'room_name': 'Room 22A', 'description': '2-bedroom flat', 'is_available': 'on'},
        )
        self.client.post(
            reverse('accounts:room_create'),
            {'room_name': 'Room 22B', 'description': 'Reserved unit'},
        )
        room_a = PropertyRoom.objects.get(landlord=assigned_landlord, room_name='Room 22A')
        room_b = PropertyRoom.objects.get(landlord=assigned_landlord, room_name='Room 22B')
        self.assertTrue(room_a.is_available)
        self.assertFalse(room_b.is_available)
        self.client.post(reverse('accounts:logout'))

        # Registration page no longer requires any token/code
        reg_page = self.client.get(reverse('accounts:register'))
        self.assertEqual(reg_page.status_code, 200)
        self.assertNotContains(reg_page, 'registration_token')
        self.assertContains(reg_page, 'Select Your Landlord')

        # Landlord rooms JSON API returns only available rooms for the selected landlord
        rooms_resp = self.client.get(reverse('accounts:landlord_rooms_api') + f'?landlord_id={assigned_landlord.pk}')
        self.assertEqual(rooms_resp.status_code, 200)
        room_names = [r['room_name'] for r in rooms_resp.json()['rooms']]
        self.assertEqual(room_names, ['Room 22A'])

        # 2. Tenant registration without landlord/room fails
        missing_room_resp = self.client.post(
            reverse('accounts:register'),
            {
                'property_relationship': User.PropertyRelationship.TENANT,
                'full_name': 'Incomplete Tenant',
                'phone_number': '08039998881',
                'password': 'StrongPassword@123',
                'confirm_password': 'StrongPassword@123',
            },
        )
        self.assertEqual(missing_room_resp.status_code, 200)
        self.assertFalse(User.objects.filter(phone_number='08039998881').exists())

        # 3. Tenant registers by selecting landlord and available room (no street/house typing needed)
        resp = self.client.post(
            reverse('accounts:register'),
            {
                'property_relationship': User.PropertyRelationship.TENANT,
                'landlord_user': assigned_landlord.pk,
                'assigned_room': room_a.pk,
                'full_name': 'New Tenant',
                'phone_number': '08039998888',
                'household_size': '5',
                'password': 'StrongPassword@123',
                'confirm_password': 'StrongPassword@123',
            },
        )
        self.assertRedirects(resp, reverse('accounts:pending_approval'))
        tenant = User.objects.get(phone_number='08039998888')
        self.assertEqual(tenant.street_name, 'Peace Avenue')
        self.assertEqual(tenant.house_number, '22')
        self.assertEqual(tenant.assigned_room, room_a)
        self.assertEqual(tenant.landlord_user, assigned_landlord)
        self.assertEqual(tenant.landlord_name, 'Alh. Assigned Landlord')
        self.assertEqual(tenant.landlord_phone, '08031112222')
        self.assertEqual(tenant.household_size, 5)
        self.assertEqual(tenant.approval_status, User.ApprovalStatus.PENDING)
        room_a.refresh_from_db()
        self.assertFalse(room_a.is_available)

        # Second tenant trying to pick already-occupied room must fail
        self.client.post(reverse('accounts:logout'))
        reuse_resp = self.client.post(
            reverse('accounts:register'),
            {
                'property_relationship': User.PropertyRelationship.TENANT,
                'landlord_user': assigned_landlord.pk,
                'assigned_room': room_a.pk,
                'full_name': 'Second Applicant',
                'phone_number': '08039998899',
                'password': 'StrongPassword@123',
                'confirm_password': 'StrongPassword@123',
            },
        )
        self.assertEqual(reuse_resp.status_code, 200)
        self.assertFalse(User.objects.filter(phone_number='08039998899').exists())

        # Resident house owner can also self-register directly without any token
        owner_resp = self.client.post(
            reverse('accounts:register'),
            {
                'property_relationship': User.PropertyRelationship.RESIDENT_OWNER,
                'street_name': 'Harmony Street',
                'house_number': '44',
                'full_name': 'Self Registered Owner',
                'phone_number': '08039998877',
                'password': 'StrongPassword@123',
                'confirm_password': 'StrongPassword@123',
            },
        )
        self.assertRedirects(owner_resp, reverse('accounts:pending_approval'))
        self.assertTrue(User.objects.filter(phone_number='08039998877', street_name='Harmony Street', house_number='44').exists())

        # Pending member cannot access dashboard or payments
        self.client.force_login(tenant)
        dash_resp = self.client.get(reverse('portal:dashboard'))
        self.assertRedirects(dash_resp, reverse('accounts:pending_approval'))
        pay_resp = self.client.get(reverse('payments:payment_center'))
        self.assertRedirects(pay_resp, reverse('accounts:pending_approval'))

        # Chairman approves pending member -> dashboard unlocks
        self.client.force_login(self.chairman)
        approve_resp = self.client.post(reverse('accounts:approve_member', args=[tenant.pk]))
        self.assertRedirects(approve_resp, reverse('accounts:member_directory'))
        tenant.refresh_from_db()
        self.assertEqual(tenant.approval_status, User.ApprovalStatus.APPROVED)

        self.client.force_login(tenant)
        unlocked = self.client.get(reverse('portal:dashboard'))
        self.assertEqual(unlocked.status_code, 200)

        # Rejecting another pending tenant releases their room back to available
        self.client.force_login(self.admin)
        room_c = PropertyRoom.objects.create(landlord=assigned_landlord, room_name='Room 22C', is_available=True)
        self.client.post(reverse('accounts:logout'))
        self.client.post(
            reverse('accounts:register'),
            {
                'property_relationship': User.PropertyRelationship.TENANT,
                'landlord_user': assigned_landlord.pk,
                'assigned_room': room_c.pk,
                'full_name': 'Rejected Tenant',
                'phone_number': '08039998866',
                'password': 'StrongPassword@123',
                'confirm_password': 'StrongPassword@123',
            },
        )
        rej_user = User.objects.get(phone_number='08039998866')
        room_c.refresh_from_db()
        self.assertFalse(room_c.is_available)
        self.client.force_login(self.admin)
        self.client.post(reverse('accounts:reject_member', args=[rej_user.pk]), {'reason': 'Invalid info'})
        room_c.refresh_from_db()
        self.assertTrue(room_c.is_available)

    def test_paystack_fee_and_payment_receipt_and_reconciliation(self):
        # Fee verification: < 2500 waives NGN 100 flat fee
        self.assertEqual(calculate_paystack_fee(Decimal('2000.00')), Decimal('30.00'))
        # >= 2500 adds 1.5% + NGN 100
        self.assertEqual(calculate_paystack_fee(Decimal('5000.00')), Decimal('175.00'))
        # Cap at NGN 2000
        self.assertEqual(calculate_paystack_fee(Decimal('500000.00')), Decimal('2000.00'))

        # Ensure MemberPayment model has no raw card fields
        field_names = {f.name for f in MemberPayment._meta.get_fields()}
        self.assertFalse({'card_number', 'cvv', 'expiry', 'pin'} & field_names)

        charge = EstateCharge.objects.create(
            title='Monthly Security Levy',
            category=EstateCharge.Category.SECURITY_DUE,
            description='Gate security dues',
            amount=Decimal('5000.00'),
            created_by=self.admin,
        )
        self.client.force_login(self.sec_head)
        init_resp = self.client.post(reverse('payments:initiate_payment', args=[charge.pk]))
        payment = MemberPayment.objects.get(member=self.sec_head, charge=charge)
        self.assertRedirects(init_resp, reverse('payments:sandbox_checkout', args=[payment.reference]))

        pay_resp = self.client.post(
            reverse('payments:sandbox_checkout', args=[payment.reference]),
            {'channel': 'bank_transfer', 'outcome': 'success'},
        )
        self.assertRedirects(pay_resp, reverse('payments:receipt', args=[payment.reference]))
        payment.refresh_from_db()
        self.assertEqual(payment.status, MemberPayment.Status.SUCCESS)
        self.assertIsNotNone(payment.receipt_number)

        # Financial officer reconciles
        self.client.force_login(self.fin_officer)
        rec_resp = self.client.post(
            reverse('payments:reconcile_payment', args=[payment.reference]),
            {'note': 'Matched with bank statement'},
        )
        self.assertRedirects(rec_resp, reverse('payments:reconcile_list'))
        payment.refresh_from_db()
        self.assertTrue(payment.is_reconciled)

    def test_committee_funding_forward_return_resubmit_approve_and_spending(self):
        # Committee head submits funding request
        self.client.force_login(self.sec_head)
        self.client.post(
            reverse('portal:funding_create'),
            {
                'committee': self.security_committee.pk,
                'title': 'Gatehouse Intercom Upgrade',
                'amount_requested': '80000.00',
                'purpose': 'Install intercom linking gatehouse to patrol post.',
                'breakdown': 'Intercom units + cable: 80,000',
            },
        )
        fr = FundingRequest.objects.get(title='Gatehouse Intercom Upgrade')
        self.assertEqual(fr.status, FundingRequest.Status.SUBMITTED)

        # Admin forwards to financial officer for comment
        self.client.force_login(self.admin)
        self.client.post(
            reverse('portal:funding_action', args=[fr.pk]),
            {'decision': 'forward', 'forward_to': self.fin_officer.pk, 'comment': 'Please review budget.'},
        )
        fr.refresh_from_db()
        self.assertEqual(fr.status, FundingRequest.Status.FORWARDED)
        self.assertEqual(fr.assigned_officer, self.fin_officer)

        # Financial officer adds comment and returns for correction
        self.client.force_login(self.fin_officer)
        self.client.post(
            reverse('portal:funding_action', args=[fr.pk]),
            {'decision': 'return', 'comment': 'Split cabling and hardware lines.'},
        )
        fr.refresh_from_db()
        self.assertEqual(fr.status, FundingRequest.Status.RETURNED)

        # Committee head edits and resubmits
        self.client.force_login(self.sec_head)
        self.client.post(
            reverse('portal:funding_edit', args=[fr.pk]),
            {
                'committee': self.security_committee.pk,
                'title': 'Gatehouse Intercom Upgrade',
                'amount_requested': '75000.00',
                'purpose': 'Install intercom linking gatehouse to patrol post.',
                'breakdown': 'Hardware: 60,000\nCabling: 15,000',
                'resubmit_note': 'Split breakdown and reduced cost.',
            },
        )
        fr.refresh_from_db()
        self.assertEqual(fr.status, FundingRequest.Status.SUBMITTED)
        self.assertEqual(fr.amount_requested, Decimal('75000.00'))

        # Chairman approves
        self.client.force_login(self.chairman)
        self.client.post(
            reverse('portal:funding_action', args=[fr.pk]),
            {'decision': 'approve', 'amount_approved': '75000.00', 'comment': 'Approved by Chairman.'},
        )
        fr.refresh_from_db()
        self.assertEqual(fr.status, FundingRequest.Status.APPROVED)

        # Committee head posts spending update
        self.client.force_login(self.sec_head)
        self.client.post(
            reverse('portal:spending_add', args=[fr.pk]),
            {
                'title': 'Intercom Hardware Purchase',
                'amount_spent': '60000.00',
                'vendor_or_payee': 'Keffi Telecoms',
                'receipt_reference': 'KT-101',
                'spent_date': '2026-12-08',
                'notes': 'Delivered to gatehouse.',
            },
        )
        self.assertEqual(fr.total_spent, Decimal('60000.00'))
        self.assertEqual(fr.remaining_balance, Decimal('15000.00'))

        # Audit trail captured workflow actions
        self.assertTrue(AuditLog.objects.filter(action='funding_approved', target_id=fr.request_code).exists())
        self.assertTrue(AuditLog.objects.filter(action='spending_updated', target_id=fr.request_code).exists())

    def test_gate_access_codes_temporarily_disabled(self):
        resident = User.objects.create_user(
            phone_number='08030000050',
            full_name='Resident Member',
            street_name='Peace Avenue',
            house_number='16',
            password='Password@123',
            role=User.Role.MEMBER,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        # Gate access code routes redirect safely and do not create passes while disabled
        self.client.force_login(resident)
        create_resp = self.client.post(
            reverse('security:gate_codes'),
            {
                'pass_type': GateAccessCode.PassType.VISITOR,
                'visitor_name': 'Engr. Kabir',
                'duration_hours': '12',
                'is_single_use': 'on',
            },
        )
        self.assertRedirects(create_resp, reverse('portal:dashboard'))
        self.assertFalse(GateAccessCode.objects.filter(member=resident).exists())

        dash_resp = self.client.get(reverse('portal:dashboard'))
        self.assertNotContains(dash_resp, 'Get Gate Access Code')

        # Security officer routes for gate code verification also redirect cleanly to security dashboard
        self.client.force_login(self.sec_head)
        verify_resp = self.client.get(reverse('security:gate_code_verify'))
        self.assertRedirects(verify_resp, reverse('security:dashboard'))

    def test_executive_admin_dashboard_vs_member_dashboard(self):
        # Super Admin sees the Estate Administration dashboard
        self.client.force_login(self.admin)
        admin_resp = self.client.get(reverse('portal:dashboard'))
        self.assertEqual(admin_resp.status_code, 200)
        self.assertContains(admin_resp, '<h1>Estate Administration</h1>')
        self.assertContains(admin_resp, 'Verified residence mix')

        # Estate Chairman (Second Super Admin) also sees the Admin Dashboard
        self.client.force_login(self.chairman)
        chair_resp = self.client.get(reverse('portal:dashboard'))
        self.assertEqual(chair_resp.status_code, 200)
        self.assertContains(chair_resp, '<h1>Estate Administration</h1>')

        # Admin can preview Member View via ?view=member
        preview_resp = self.client.get(reverse('portal:dashboard') + '?view=member')
        self.assertEqual(preview_resp.status_code, 200)
        self.assertContains(preview_resp, 'Admin Overview')

        # Financial Officer (non-admin member) sees standard member dashboard
        self.client.force_login(self.fin_officer)
        member_resp = self.client.get(reverse('portal:dashboard'))
        self.assertEqual(member_resp.status_code, 200)
        self.assertNotContains(member_resp, '<h1>Estate Administration</h1>')
        self.assertContains(member_resp, 'Pay Estate Dues')

    def test_admin_dashboard_charts_and_excel_pdf_exports(self):
        from io import BytesIO
        from openpyxl import load_workbook

        # Create a sample charge, payment, and funding request so charts & exports have data
        charge = EstateCharge.objects.create(
            title='Monthly Security Due',
            category=EstateCharge.Category.SECURITY_DUE,
            description='Gate security',
            amount=Decimal('5000.00'),
            created_by=self.admin,
        )
        MemberPayment.objects.create(
            member=self.sec_head,
            charge=charge,
            reference='ELK-PAY-TEST-001',
            receipt_number='ELK-RCPT-2026-00999',
            base_amount=Decimal('5000.00'),
            gateway_fee=Decimal('175.00'),
            total_amount=Decimal('5175.00'),
            status=MemberPayment.Status.SUCCESS,
        )
        FundingRequest.objects.create(
            committee=self.security_committee,
            requested_by=self.sec_head,
            title='Gatehouse Torchlights',
            purpose='Night patrol lighting',
            amount_requested=Decimal('25000.00'),
            amount_approved=Decimal('25000.00'),
            status=FundingRequest.Status.APPROVED,
        )

        # Admin sees chart canvas elements and export links
        self.client.force_login(self.admin)
        dash = self.client.get(reverse('portal:dashboard'))
        self.assertEqual(dash.status_code, 200)
        self.assertContains(dash, 'revenueByChargeChart')
        self.assertContains(dash, 'committeeFundingChart')
        self.assertContains(dash, 'residenceMixChart')
        self.assertContains(dash, reverse('portal:export_admin_excel'))
        self.assertContains(dash, reverse('portal:export_admin_pdf'))

        # Excel export returns valid multi-sheet workbook
        xlsx_resp = self.client.get(reverse('portal:export_admin_excel'))
        self.assertEqual(xlsx_resp.status_code, 200)
        self.assertEqual(
            xlsx_resp['Content-Type'],
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        wb = load_workbook(BytesIO(xlsx_resp.content))
        self.assertIn('Summary', wb.sheetnames)
        self.assertIn('Payments Ledger', wb.sheetnames)
        self.assertIn('Committee Funding', wb.sheetnames)

        # PDF export returns valid PDF binary
        pdf_resp = self.client.get(reverse('portal:export_admin_pdf'))
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertEqual(pdf_resp['Content-Type'], 'application/pdf')
        self.assertTrue(pdf_resp.content.startswith(b'%PDF-'))

        # Non-admin member cannot download admin exports
        self.client.force_login(self.sec_head)
        denied_xlsx = self.client.get(reverse('portal:export_admin_excel'))
        denied_pdf = self.client.get(reverse('portal:export_admin_pdf'))
        self.assertRedirects(denied_xlsx, reverse('portal:dashboard'))
        self.assertRedirects(denied_pdf, reverse('portal:dashboard'))

    def test_completed_accounts_payments_and_portal_workflows(self):
        from portal.models import Announcement

        # 1. Admin creates a member directly & edits a charge
        self.client.force_login(self.admin)
        self.client.post(
            reverse('accounts:create_member'),
            {
                'full_name': 'Direct Onboarded Resident',
                'phone_number': '08035550001',
                'street_name': 'Harmony Street',
                'house_number': '14',
                'property_relationship': User.PropertyRelationship.RESIDENT_OWNER,
                'role': User.Role.MEMBER,
                'approval_status': User.ApprovalStatus.APPROVED,
                'password': 'StrongPassword@123',
            },
        )
        new_member = User.objects.get(phone_number='08035550001')
        self.assertEqual(new_member.approval_status, User.ApprovalStatus.APPROVED)

        # 2. Admin publishes and deletes an announcement, exports audit CSV
        self.client.post(
            reverse('portal:announcement_create'),
            {
                'title': 'Temporary Notice',
                'category': Announcement.Category.NOTICE,
                'priority': Announcement.Priority.NORMAL,
                'body': 'Water maintenance tomorrow.',
                'is_published': 'on',
            },
        )
        ann = Announcement.objects.get(title='Temporary Notice')
        self.client.post(reverse('portal:announcement_delete', args=[ann.pk]))
        self.assertFalse(Announcement.objects.filter(pk=ann.pk).exists())

        audit_csv = self.client.get(reverse('portal:export_audit_csv'))
        self.assertEqual(audit_csv.status_code, 200)
        self.assertEqual(audit_csv['Content-Type'], 'text/csv')

        # 3. Admin creates & edits an EstateCharge, and Financial Officer exports ledger CSV
        charge = EstateCharge.objects.create(
            title='Drainage Levy',
            category=EstateCharge.Category.SANITATION,
            description='Initial description',
            amount=Decimal('3000.00'),
            created_by=self.admin,
        )
        self.client.post(
            reverse('payments:edit_charge', args=[charge.pk]),
            {
                'title': 'Drainage Clearing Levy',
                'category': EstateCharge.Category.SANITATION,
                'description': 'Updated scope',
                'amount': '3500.00',
                'target_relationship': EstateCharge.TargetRelationship.ALL,
                'is_mandatory': 'on',
                'is_active': 'on',
            },
        )
        charge.refresh_from_db()
        self.assertEqual(charge.amount, Decimal('3500.00'))

        self.client.force_login(self.fin_officer)
        ledger_csv = self.client.get(reverse('payments:export_ledger_csv'))
        self.assertEqual(ledger_csv.status_code, 200)
        self.assertEqual(ledger_csv['Content-Type'], 'text/csv')

        # 4. Member changes password cleanly
        self.client.force_login(new_member)
        pwd_resp = self.client.post(
            reverse('accounts:change_password'),
            {
                'old_password': 'StrongPassword@123',
                'new_password1': 'NewStrongPassword@456',
                'new_password2': 'NewStrongPassword@456',
            },
        )
        self.assertRedirects(pwd_resp, reverse('accounts:profile'))
        new_member.refresh_from_db()
        self.assertTrue(new_member.check_password('NewStrongPassword@456'))

    def test_notifications_property_registry_receipt_verify_and_pending_cancel(self):
        from portal.models import PortalNotification

        # 1. Admin views Property & Street Registry
        self.client.force_login(self.admin)
        prop_resp = self.client.get(reverse('accounts:property_registry') + '?street=Command+Close')
        self.assertEqual(prop_resp.status_code, 200)
        self.assertContains(prop_resp, 'House 1')

        # 2. Funding approval sends notification to Committee Head & can be marked read
        fr = FundingRequest.objects.create(
            committee=self.security_committee,
            requested_by=self.sec_head,
            title='Gatehouse Radio Battery',
            purpose='Replace walkie-talkie batteries',
            amount_requested=Decimal('15000.00'),
        )
        self.client.post(
            reverse('portal:funding_action', args=[fr.pk]),
            {'decision': 'approve', 'amount_approved': '15000.00', 'comment': 'Approved'},
        )
        self.assertTrue(PortalNotification.objects.filter(recipient=self.sec_head, is_read=False).exists())

        self.client.force_login(self.sec_head)
        notif_page = self.client.get(reverse('portal:notifications'))
        self.assertEqual(notif_page.status_code, 200)
        self.assertContains(notif_page, fr.request_code)
        self.client.post(reverse('portal:notifications_mark_read'))
        self.assertFalse(PortalNotification.objects.filter(recipient=self.sec_head, is_read=False).exists())

        # 3. Receipt verification & pending payment cancellation
        charge = EstateCharge.objects.create(
            title='Test Levy',
            category=EstateCharge.Category.OTHER,
            description='Test',
            amount=Decimal('2000.00'),
            created_by=self.admin,
        )
        self.client.post(reverse('payments:initiate_payment', args=[charge.pk]))
        pending_tx = MemberPayment.objects.get(member=self.sec_head, charge=charge)
        self.client.post(reverse('payments:cancel_pending_payment', args=[pending_tx.reference]))
        pending_tx.refresh_from_db()
        self.assertEqual(pending_tx.status, MemberPayment.Status.FAILED)

        # Successful payment can be verified via verify_receipt
        self.client.post(reverse('payments:initiate_payment', args=[charge.pk]))
        paid_tx = MemberPayment.objects.filter(member=self.sec_head, charge=charge, status=MemberPayment.Status.PENDING).first()
        self.client.post(
            reverse('payments:sandbox_checkout', args=[paid_tx.reference]),
            {'channel': 'card', 'outcome': 'success'},
        )
        paid_tx.refresh_from_db()
        verify_resp = self.client.get(reverse('payments:verify_receipt') + f'?code={paid_tx.receipt_number}')
        self.assertEqual(verify_resp.status_code, 200)
        self.assertContains(verify_resp, 'Authentic confirmed payment')

    def test_all_role_and_tenant_logins_and_workflows(self):
        # Set emails on admin & create landlord, tenant, security officer, pending, and deactivated users
        self.admin.email = 'admin@elkabirestate.ng'
        self.admin.save(update_fields=['email'])

        landlord = User.objects.create_user(
            phone_number='08030000061',
            email='landlord@example.com',
            full_name='Alh. Property Landlord',
            street_name='Unity Crescent',
            house_number='19',
            password='Password@123',
            property_relationship=User.PropertyRelationship.NON_RESIDENT_LANDLORD,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        tenant = User.objects.create_user(
            phone_number='08030000062',
            email='tenant@example.com',
            full_name='Sgt. Estate Tenant',
            street_name='Unity Crescent',
            house_number='19',
            landlord_name='Alh. Property Landlord',
            landlord_phone='08030000061',
            household_size=4,
            password='Password@123',
            property_relationship=User.PropertyRelationship.TENANT,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        sec_guard = User.objects.create_user(
            phone_number='08030000063',
            full_name='Gate Guard',
            street_name='Gatehouse Road',
            house_number='Post 1',
            password='Password@123',
            is_security_officer=True,
            security_post='Main Gate Guard',
            approval_status=User.ApprovalStatus.APPROVED,
        )
        deactivated = User.objects.create_user(
            phone_number='08030000064',
            full_name='Inactive Member',
            street_name='Peace Avenue',
            house_number='99',
            password='Password@123',
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=False,
        )

        # 1. Super Admin login via +234 format and email
        resp = self.client.post(reverse('accounts:login'), {'identifier': '+2348030000001', 'password': 'Password@123'})
        self.assertRedirects(resp, reverse('portal:dashboard'))
        self.client.post(reverse('accounts:logout'))

        resp_email = self.client.post(reverse('accounts:login'), {'identifier': 'ADMIN@elkabirestate.ng', 'password': 'Password@123'})
        self.assertRedirects(resp_email, reverse('portal:dashboard'))
        csv_members = self.client.get(reverse('accounts:export_members_csv'))
        self.assertEqual(csv_members.status_code, 200)
        self.assertEqual(csv_members['Content-Type'], 'text/csv')
        self.client.post(reverse('accounts:logout'))

        # 2. Tenant login via email -> sees Tenancy & Landlord Record + Estate Guidelines
        tenant_login = self.client.post(reverse('accounts:login'), {'identifier': 'tenant@example.com', 'password': 'Password@123'})
        self.assertRedirects(tenant_login, reverse('portal:dashboard'))
        tenant_dash = self.client.get(reverse('portal:dashboard'))
        self.assertContains(tenant_dash, 'My Tenancy &amp; Landlord Record')
        self.assertContains(tenant_dash, 'Alh. Property Landlord')
        self.assertContains(tenant_dash, 'People in Household:</strong> 4')
        guidelines = self.client.get(reverse('portal:guidelines'))
        self.assertEqual(guidelines.status_code, 200)
        self.client.post(reverse('accounts:logout'))

        # 3. Non-Resident Landlord login via spaced phone -> sees linked tenant
        ll_login = self.client.post(reverse('accounts:login'), {'identifier': '0803 000 0061', 'password': 'Password@123'})
        self.assertRedirects(ll_login, reverse('portal:dashboard'))
        ll_dash = self.client.get(reverse('portal:dashboard'))
        self.assertContains(ll_dash, 'Tenants Registered on My Property')
        self.assertContains(ll_dash, 'Sgt. Estate Tenant')
        self.client.post(reverse('accounts:logout'))

        # 4. Security Officer login -> routes directly to Security Operations Console
        sec_login = self.client.post(reverse('accounts:login'), {'identifier': '08030000063', 'password': 'Password@123'})
        self.assertRedirects(sec_login, reverse('security:dashboard'))
        self.client.post(reverse('accounts:logout'))

        # 5. Deactivated user gets clear deactivation error on login
        deact_login = self.client.post(reverse('accounts:login'), {'identifier': '08030000064', 'password': 'Password@123'})
        self.assertEqual(deact_login.status_code, 200)
        self.assertContains(deact_login, 'deactivated')

    def test_members_and_tenants_have_zero_admin_privileges(self):
        from datetime import date
        from portal.models import EnquiryReport, FundingSpendingUpdate

        owner = User.objects.create_user(
            phone_number='08030000071',
            full_name='Normal Resident Owner',
            street_name='Peace Avenue',
            house_number='30',
            password='Password@123',
            role=User.Role.MEMBER,
            property_relationship=User.PropertyRelationship.RESIDENT_OWNER,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        tenant = User.objects.create_user(
            phone_number='08030000072',
            full_name='Normal Estate Tenant',
            street_name='Peace Avenue',
            house_number='31',
            landlord_name='Owner 31',
            household_size=3,
            password='Password@123',
            role=User.Role.MEMBER,
            property_relationship=User.PropertyRelationship.TENANT,
            approval_status=User.ApprovalStatus.APPROVED,
        )

        # Create private data belonging to owner & pending funding request
        private_enquiry = EnquiryReport.objects.create(
            member=owner,
            committee=self.security_committee,
            enquiry_type=EnquiryReport.EnquiryType.ISSUE_REPORT,
            subject='Private Owner Gate Concern',
            message='Confidential issue',
        )
        pending_fr = FundingRequest.objects.create(
            committee=self.security_committee,
            requested_by=self.sec_head,
            title='Confidential Pending Proposal',
            purpose='Internal review only',
            amount_requested=Decimal('40000.00'),
            status=FundingRequest.Status.SUBMITTED,
        )
        approved_fr = FundingRequest.objects.create(
            committee=self.security_committee,
            requested_by=self.sec_head,
            title='Main Gate Solar Floodlights',
            purpose='Illuminate estate main gatehouse.',
            amount_requested=Decimal('150000.00'),
            amount_approved=Decimal('150000.00'),
            status=FundingRequest.Status.SPENDING_IN_PROGRESS,
        )
        FundingSpendingUpdate.objects.create(
            funding_request=approved_fr,
            posted_by=self.sec_head,
            title='Purchase of 2 Solar Floodlights',
            amount_spent=Decimal('90000.00'),
            vendor_or_payee='Keffi Solar Ltd',
            receipt_reference='INV-SOLAR-1',
            notes='Installed at main gate barrier.',
            spent_date=date(2026, 12, 10),
        )
        Announcement.objects.create(
            title='Monthly Estate Sanitation',
            category=Announcement.Category.ACTIVITY,
            body='Saturday morning drainage cleanup.',
            is_published=True,
            created_by=self.admin,
        )
        charge = EstateCharge.objects.create(
            title='Security Levy',
            category=EstateCharge.Category.SECURITY_DUE,
            description='Monthly due',
            amount=Decimal('5000.00'),
            created_by=self.admin,
        )
        owner_payment = MemberPayment.objects.create(
            member=owner,
            charge=charge,
            reference='ELK-PAY-PRIV-001',
            receipt_number='ELK-RCPT-2026-00777',
            base_amount=Decimal('5000.00'),
            gateway_fee=Decimal('175.00'),
            total_amount=Decimal('5175.00'),
            status=MemberPayment.Status.SUCCESS,
        )

        for actor in (owner, tenant):
            self.client.force_login(actor)
            self.assertFalse(actor.is_estate_admin)
            self.assertFalse(actor.can_review_finances)
            self.assertFalse(actor.can_access_security)

            # Dashboard shows member capabilities, committees, activities, and spending transparency without admin items
            dash = self.client.get(reverse('portal:dashboard'))
            self.assertEqual(dash.status_code, 200)
            self.assertContains(dash, 'What you can do on this portal')
            self.assertContains(dash, 'Community Chatroom')
            self.assertContains(dash, 'Estate Committees')
            self.assertContains(dash, 'Budgets &amp; Spending')
            self.assertContains(dash, 'Monthly Estate Sanitation')
            self.assertContains(dash, 'Purchase of 2 Solar Floodlights')
            self.assertNotContains(dash, 'Members &amp; Approvals')
            self.assertNotContains(dash, 'Audit Trail')
            self.assertNotContains(dash, 'Payment Reconciliation')
            self.assertNotContains(dash, 'Security Console')

            # Admin, financial, committee-head, and security-officer routes must block access
            blocked_gets = [
                reverse('accounts:member_directory'),
                reverse('accounts:create_member'),
                reverse('accounts:manage_member', args=[owner.pk]),
                reverse('accounts:property_registry'),
                reverse('accounts:export_members_csv'),
                reverse('payments:reconcile_list'),
                reverse('payments:export_ledger_csv'),
                reverse('portal:announcement_create'),
                reverse('portal:audit_trail'),
                reverse('portal:export_audit_csv'),
                reverse('portal:export_admin_excel'),
                reverse('portal:export_admin_pdf'),
                reverse('portal:funding_create'),
                reverse('portal:funding_detail', args=[pending_fr.pk]),
                reverse('security:dashboard'),
                reverse('security:gate_code_verify'),
                reverse('security:resident_lookup'),
                reverse('security:incidents'),
            ]
            for url in blocked_gets:
                resp = self.client.get(url)
                self.assertEqual(resp.status_code, 302, f'{actor.full_name} unexpectedly accessed {url}')

            blocked_posts = [
                (reverse('accounts:approve_member', args=[tenant.pk]), {}),
                (reverse('accounts:reject_member', args=[tenant.pk]), {'reason': 'x'}),
                (reverse('payments:reconcile_payment', args=[owner_payment.reference]), {}),
                (reverse('portal:funding_action', args=[pending_fr.pk]), {'decision': 'approve'}),
            ]
            for url, data in blocked_posts:
                resp = self.client.post(url, data)
                self.assertEqual(resp.status_code, 302, f'{actor.full_name} unexpectedly posted to {url}')

            # Funding list hides pending proposals/stats but shows approved spending & itemized expenditures
            flist = self.client.get(reverse('portal:funding_list'))
            self.assertEqual(flist.status_code, 200)
            self.assertNotContains(flist, 'Confidential Pending Proposal')
            self.assertNotContains(flist, 'Submitted / Pending')
            self.assertContains(flist, 'Main Gate Solar Floodlights')
            self.assertContains(flist, 'Purchase of 2 Solar Floodlights')

            # Committees directory & detail show committees and what money was spent on
            clist = self.client.get(reverse('portal:committees'))
            self.assertEqual(clist.status_code, 200)
            self.assertContains(clist, self.security_committee.name)

            cdetail = self.client.get(reverse('portal:committee_detail', args=[self.security_committee.slug]))
            self.assertEqual(cdetail.status_code, 200)
            self.assertContains(cdetail, 'Main Gate Solar Floodlights')
            self.assertContains(cdetail, 'Purchase of 2 Solar Floodlights')
            self.assertNotContains(cdetail, 'Confidential Pending Proposal')

        # Tenant cannot see owner's private enquiry on committee_detail or verify owner's receipt
        self.client.force_login(tenant)
        cdetail = self.client.get(reverse('portal:committee_detail', args=[self.security_committee.slug]))
        self.assertEqual(cdetail.status_code, 200)
        self.assertNotContains(cdetail, private_enquiry.subject)

        # Tenants CAN see other approved tenants (co-tenants and estate tenants) on dashboard, profile, and tenant directory
        co_tenant = User.objects.create_user(
            phone_number='08030000073',
            full_name='Co-Tenant Neighbour',
            street_name='Peace Avenue',
            house_number='31',
            landlord_name='Owner 31',
            household_size=2,
            password='Password@123',
            role=User.Role.MEMBER,
            property_relationship=User.PropertyRelationship.TENANT,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        other_tenant = User.objects.create_user(
            phone_number='08030000074',
            full_name='Unity Street Tenant',
            street_name='Unity Crescent',
            house_number='9',
            landlord_name='Another Landlord',
            password='Password@123',
            role=User.Role.MEMBER,
            property_relationship=User.PropertyRelationship.TENANT,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        pending_tenant = User.objects.create_user(
            phone_number='08030000075',
            full_name='Unverified Pending Tenant',
            street_name='Peace Avenue',
            house_number='31',
            password='Password@123',
            role=User.Role.MEMBER,
            property_relationship=User.PropertyRelationship.TENANT,
            approval_status=User.ApprovalStatus.PENDING,
        )
        tdash = self.client.get(reverse('portal:dashboard'))
        self.assertContains(tdash, co_tenant.full_name)
        self.assertNotContains(tdash, pending_tenant.full_name)

        tprof = self.client.get(reverse('accounts:profile'))
        self.assertContains(tprof, co_tenant.full_name)

        tdir = self.client.get(reverse('accounts:tenant_directory'))
        self.assertEqual(tdir.status_code, 200)
        self.assertContains(tdir, co_tenant.full_name)
        self.assertContains(tdir, other_tenant.full_name)
        self.assertNotContains(tdir, pending_tenant.full_name)

        tdir_mine = self.client.get(reverse('accounts:tenant_directory') + '?scope=mine')
        self.assertEqual(tdir_mine.status_code, 200)
        self.assertContains(tdir_mine, co_tenant.full_name)
        self.assertNotContains(tdir_mine, other_tenant.full_name)

        vreceipt = self.client.get(reverse('payments:verify_receipt') + f'?code={owner_payment.receipt_number}')
        self.assertEqual(vreceipt.status_code, 200)
        self.assertNotContains(vreceipt, 'Authentic confirmed payment')

    def test_community_chatroom_notifications_and_moderation(self):
        from portal.models import ChatMessage

        tenant = User.objects.create_user(
            phone_number='08030000081',
            full_name='Chatroom Tenant',
            street_name='Harmony Street',
            house_number='15',
            password='Password@123',
            property_relationship=User.PropertyRelationship.TENANT,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        other_member = User.objects.create_user(
            phone_number='08030000082',
            full_name='Other Neighbour',
            street_name='Peace Avenue',
            house_number='18',
            password='Password@123',
            property_relationship=User.PropertyRelationship.RESIDENT_OWNER,
            approval_status=User.ApprovalStatus.APPROVED,
        )

        # Tenant drops a notification in the Community Chatroom
        self.client.force_login(tenant)
        post_resp = self.client.post(
            reverse('portal:chatroom'),
            {'topic': ChatMessage.Topic.UTILITY, 'message': 'Transformer power restored on Harmony Street.'},
        )
        self.assertRedirects(post_resp, reverse('portal:chatroom'))
        msg = ChatMessage.objects.get(author=tenant)

        # JSON sync endpoint works for live updates
        json_resp = self.client.get(reverse('portal:chatroom') + '?format=json')
        self.assertEqual(json_resp.status_code, 200)
        self.assertIn('Transformer power restored', json_resp.content.decode())

        # Another member cannot delete or pin tenant's message
        self.client.force_login(other_member)
        self.client.post(reverse('portal:chat_delete', args=[msg.pk]))
        self.assertTrue(ChatMessage.objects.filter(pk=msg.pk).exists())
        self.client.post(reverse('portal:chat_pin', args=[msg.pk]))
        msg.refresh_from_db()
        self.assertFalse(msg.is_pinned)

        # Estate Admin can pin the message; tenant can delete their own message
        self.client.force_login(self.admin)
        self.client.post(reverse('portal:chat_pin', args=[msg.pk]))
        msg.refresh_from_db()
        self.assertTrue(msg.is_pinned)

        self.client.force_login(tenant)
        self.client.post(reverse('portal:chat_delete', args=[msg.pk]))
        self.assertFalse(ChatMessage.objects.filter(pk=msg.pk).exists())

    def test_registration_return_for_correction(self):
        pending = User.objects.create_user(
            phone_number='08039991111',
            full_name='Correction Applicant',
            street_name='Unity Crescent',
            house_number='14',
            password='Password@123',
            approval_status=User.ApprovalStatus.PENDING,
        )
        self.client.force_login(self.chairman)
        resp = self.client.post(
            reverse('accounts:return_member', args=[pending.pk]),
            {'reason': 'Verify exact house number block'},
        )
        self.assertRedirects(resp, reverse('accounts:member_directory'))
        pending.refresh_from_db()
        self.assertEqual(pending.approval_status, User.ApprovalStatus.NEEDS_CORRECTION)
        self.assertEqual(pending.rejection_reason, 'Verify exact house number block')

        # Returned applicant stays gated from member-only dashboard
        self.client.force_login(pending)
        dash_resp = self.client.get(reverse('portal:dashboard'))
        self.assertRedirects(dash_resp, reverse('accounts:pending_approval'))

    def test_funding_draft_recommend_complete_and_close_lifecycle(self):
        member = User.objects.create_user(
            phone_number='08039992222',
            full_name='Committee Member One',
            street_name='Peace Avenue',
            house_number='8',
            password='Password@123',
            approval_status=User.ApprovalStatus.APPROVED,
        )
        self.security_committee.members.add(member)

        # Committee head saves request as Draft first with attachment
        self.client.force_login(self.sec_head)
        quote = SimpleUploadedFile('quote.txt', b'Solar floodlight quote', content_type='text/plain')
        self.client.post(
            reverse('portal:funding_create'),
            {
                'committee': self.security_committee.pk,
                'title': 'Gatehouse Floodlight Replacement',
                'priority': FundingRequest.Priority.HIGH,
                'amount_requested': '120000.00',
                'purpose': 'Replace faulty main gate floodlights.',
                'detailed_justification': 'Improves nighttime gate verification safety.',
                'breakdown': 'Lights & cabling: 120,000',
                'supporting_document': quote,
                'save_mode': 'draft',
            },
        )
        fr = FundingRequest.objects.get(title='Gatehouse Floodlight Replacement')
        self.assertEqual(fr.status, FundingRequest.Status.DRAFT)

        # Submit from edit screen
        self.client.post(
            reverse('portal:funding_edit', args=[fr.pk]),
            {
                'committee': self.security_committee.pk,
                'title': 'Gatehouse Floodlight Replacement',
                'priority': FundingRequest.Priority.HIGH,
                'amount_requested': '120000.00',
                'purpose': 'Replace faulty main gate floodlights.',
                'breakdown': 'Lights & cabling: 120,000',
                'save_mode': 'submit',
            },
        )
        fr.refresh_from_db()
        self.assertEqual(fr.status, FundingRequest.Status.SUBMITTED)

        # Forward to financial officer -> Financial officer recommends -> Final approval -> Spending -> Complete -> Close
        self.client.force_login(self.admin)
        self.client.post(
            reverse('portal:funding_action', args=[fr.pk]),
            {'decision': 'forward', 'forward_to': self.fin_officer.pk, 'comment': 'Financial check'},
        )
        self.client.force_login(self.fin_officer)
        self.client.post(
            reverse('portal:funding_action', args=[fr.pk]),
            {'decision': 'recommend', 'comment': 'Budget verified and recommended'},
        )
        fr.refresh_from_db()
        self.assertEqual(fr.status, FundingRequest.Status.AWAITING_FINAL)

        self.client.force_login(self.chairman)
        self.client.post(
            reverse('portal:funding_action', args=[fr.pk]),
            {'decision': 'approve', 'amount_approved': '120000.00', 'comment': 'Final approval granted'},
        )
        self.client.force_login(self.sec_head)
        self.client.post(
            reverse('portal:spending_add', args=[fr.pk]),
            {
                'title': 'Installed Solar Floodlights',
                'amount_spent': '118000.00',
                'vendor_or_payee': 'Keffi Solar Ltd',
                'receipt_reference': 'INV-991',
                'spent_date': timezone.localdate().isoformat(),
                'notes': 'All fixtures installed and tested.',
            },
        )
        fr.refresh_from_db()
        self.assertEqual(fr.status, FundingRequest.Status.SPENDING_IN_PROGRESS)

        self.client.force_login(self.admin)
        self.client.post(reverse('portal:funding_action', args=[fr.pk]), {'decision': 'complete', 'comment': 'Work verified'})
        fr.refresh_from_db()
        self.assertEqual(fr.status, FundingRequest.Status.COMPLETED)

        self.client.post(reverse('portal:funding_action', args=[fr.pk]), {'decision': 'close', 'comment': 'Closed'})
        fr.refresh_from_db()
        self.assertEqual(fr.status, FundingRequest.Status.CLOSED)
        self.assertTrue(FundingWorkflowLog.objects.filter(funding_request=fr, new_status=FundingRequest.Status.AWAITING_FINAL).exists())

        # Committee detail renders committee members list
        cdet = self.client.get(reverse('portal:committee_detail', args=[self.security_committee.slug]))
        self.assertContains(cdet, member.full_name)

    def test_announcement_archive_and_enquiry_internal_notes_separation(self):
        resident = User.objects.create_user(
            phone_number='08039993333',
            full_name='Enquiry Resident',
            street_name='Command Close',
            house_number='9',
            password='Password@123',
            approval_status=User.ApprovalStatus.APPROVED,
        )
        notice = Announcement.objects.create(
            title='Old Gate Pass Memo',
            category=Announcement.Category.NOTICE,
            body='Archived gate pass update.',
            created_by=self.admin,
            is_published=True,
        )
        self.client.force_login(self.admin)
        self.client.post(reverse('portal:announcement_archive', args=[notice.pk]))
        notice.refresh_from_db()
        self.assertTrue(notice.is_archived)

        self.client.force_login(resident)
        list_resp = self.client.get(reverse('portal:announcements'))
        self.assertNotIn(notice, list_resp.context['items'])
        self.assertContains(list_resp, 'No announcements or activities found')

        eq = EnquiryReport.objects.create(
            member=resident,
            committee=self.security_committee,
            enquiry_type=EnquiryReport.EnquiryType.ISSUE_REPORT,
            subject='Gate sensor intermittent',
            message='Please inspect gate barrier sensor.',
        )
        self.client.force_login(self.admin)
        self.client.post(
            reverse('portal:enquiry_respond', args=[eq.pk]),
            {
                'committee': self.security_committee.pk,
                'status': EnquiryReport.Status.IN_PROGRESS,
                'response': 'Technician scheduled for tomorrow morning.',
                'internal_notes': 'SECRET_ADMIN_INTERNAL_MEMO_XYZ',
            },
        )
        # Member must NOT see internal_notes, but DOES see official response
        self.client.force_login(resident)
        member_eq_resp = self.client.get(reverse('portal:enquiries'))
        self.assertContains(member_eq_resp, 'Technician scheduled for tomorrow morning.')
        self.assertNotContains(member_eq_resp, 'SECRET_ADMIN_INTERNAL_MEMO_XYZ')

        # Admin DOES see internal_notes
        self.client.force_login(self.admin)
        admin_eq_resp = self.client.get(reverse('portal:enquiries'))
        self.assertContains(admin_eq_resp, 'SECRET_ADMIN_INTERNAL_MEMO_XYZ')

    def test_payment_date_filter_and_portal_settings_access(self):
        charge = EstateCharge.objects.create(
            title='Annual Sanitation Levy',
            category=EstateCharge.Category.SANITATION,
            description='Annual estate sanitation',
            amount=Decimal('3000.00'),
            created_by=self.admin,
        )
        MemberPayment.objects.create(
            member=self.sec_head,
            charge=charge,
            reference='EKP-TEST-DATE1',
            base_amount=Decimal('3000.00'),
            gateway_fee=Decimal('145.00'),
            total_amount=Decimal('3145.00'),
            status=MemberPayment.Status.SUCCESS,
            paid_at=timezone.now(),
        )
        self.client.force_login(self.admin)
        today_str = timezone.localdate().isoformat()
        rec_resp = self.client.get(reverse('payments:reconcile_list') + f'?date_from={today_str}&date_to={today_str}')
        self.assertEqual(rec_resp.status_code, 200)
        self.assertContains(rec_resp, 'Annual Sanitation Levy')

        # Portal settings editable by Super Admin, blocked POST for non-super admin
        self.client.post(
            reverse('portal:portal_settings'),
            {
                'estate_name': 'El-Kabir Police Housing Estate',
                'estate_location': 'Keffi, Nasarawa State',
                'secretariat_phone': '08030000001',
                'chairman_phone': '08030000002',
                'security_desk_phone': '08030000030',
                'financial_approval_authority': 'Estate Chairman final sign-off',
                'payment_fee_note': 'Paystack 1.5% + NGN 100',
            },
        )
        ps = PortalSettings.get_solo()
        self.assertEqual(ps.financial_approval_authority, 'Estate Chairman final sign-off')

        self.client.force_login(self.sec_head)
        blocked_resp = self.client.get(reverse('portal:portal_settings'))
        self.assertRedirects(blocked_resp, reverse('portal:dashboard'))

    def test_admin_general_and_single_email_dispatch(self):
        from django.core import mail
        from portal.models import EstateEmailLog, PortalNotification

        resident_a = User.objects.create_user(
            phone_number='08039994441',
            full_name='Resident Alpha',
            email='alpha@example.com',
            street_name='Command Close',
            house_number='10',
            password='Password@123',
            property_relationship=User.PropertyRelationship.RESIDENT_OWNER,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        resident_b = User.objects.create_user(
            phone_number='08039994442',
            full_name='Resident Beta',
            email='beta@example.com',
            street_name='Unity Crescent',
            house_number='12',
            password='Password@123',
            property_relationship=User.PropertyRelationship.TENANT,
            approval_status=User.ApprovalStatus.APPROVED,
        )

        # Ordinary member cannot access Email Dispatch
        self.client.force_login(resident_a)
        self.assertRedirects(self.client.get(reverse('portal:email_center')), reverse('portal:dashboard'))

        # Admin sends a general broadcast email to all verified members
        self.client.force_login(self.admin)
        mail.outbox.clear()
        broadcast_resp = self.client.post(
            reverse('portal:email_center'),
            {
                'dispatch_mode': EstateEmailLog.DispatchMode.ALL_APPROVED,
                'subject': 'Estate General Assembly Reminder',
                'message': 'All verified residents are invited to Saturday estate assembly at 10 AM.',
                'also_notify_in_app': 'on',
            },
        )
        self.assertRedirects(broadcast_resp, reverse('portal:email_center'))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('alpha@example.com', mail.outbox[0].bcc)
        self.assertIn('beta@example.com', mail.outbox[0].bcc)
        self.assertTrue(PortalNotification.objects.filter(recipient=resident_a, title='Estate General Assembly Reminder').exists())

        # Admin sends a single-member email via preselected member
        mail.outbox.clear()
        get_prefill = self.client.get(reverse('portal:email_center') + f'?member={resident_b.pk}')
        self.assertEqual(get_prefill.status_code, 200)

        single_resp = self.client.post(
            reverse('portal:email_center'),
            {
                'dispatch_mode': EstateEmailLog.DispatchMode.SINGLE,
                'recipient_member': resident_b.pk,
                'subject': 'Tenancy Verification Notice',
                'message': 'Please confirm your updated household record with the secretariat.',
                'also_notify_in_app': 'on',
            },
        )
        self.assertRedirects(single_resp, reverse('portal:email_center'))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['beta@example.com'])
        self.assertTrue(EstateEmailLog.objects.filter(dispatch_mode=EstateEmailLog.DispatchMode.SINGLE, recipient_user=resident_b).exists())
        self.assertTrue(AuditLog.objects.filter(action='admin_email_sent').count() >= 2)

    def test_member_profile_photo_upload_display_and_size_limit(self):
        import io
        import tempfile
        from PIL import Image

        photo_user = User.objects.create_user(
            phone_number='08037775551',
            full_name='Inspector Garba',
            email='garba@example.com',
            street_name='Unity Crescent',
            house_number='18',
            password='Password@123',
            property_relationship=User.PropertyRelationship.RESIDENT_OWNER,
            approval_status=User.ApprovalStatus.APPROVED,
        )

        img_buf = io.BytesIO()
        Image.new('RGB', (24, 24), color=(20, 77, 50)).save(img_buf, format='PNG')
        img_buf.seek(0)
        avatar_file = SimpleUploadedFile('garba.png', img_buf.read(), content_type='image/png')

        with tempfile.TemporaryDirectory() as tmp_media:
            with self.settings(MEDIA_ROOT=tmp_media):
                self.client.force_login(photo_user)
                resp = self.client.post(
                    reverse('accounts:profile'),
                    {
                        'full_name': photo_user.full_name,
                        'phone_number': photo_user.phone_number,
                        'email': photo_user.email,
                        'street_name': photo_user.street_name,
                        'house_number': photo_user.house_number,
                        'property_relationship': photo_user.property_relationship,
                        'profile_photo': avatar_file,
                    },
                )
                self.assertRedirects(resp, reverse('accounts:profile'))
                photo_user.refresh_from_db()
                self.assertTrue(bool(photo_user.profile_photo))
                self.assertIn('profiles/', photo_user.profile_photo.name)

                dash_resp = self.client.get(reverse('portal:dashboard'))
                self.assertContains(dash_resp, photo_user.profile_photo.url)

                self.client.force_login(self.admin)
                dir_resp = self.client.get(reverse('accounts:member_directory'))
                self.assertContains(dir_resp, photo_user.profile_photo.url)

                # Exceeding 5 MB must fail form validation
                self.client.force_login(photo_user)
                oversized_buf = io.BytesIO()
                Image.new('RGB', (16, 16), color=(20, 77, 50)).save(oversized_buf, format='PNG')
                oversized_bytes = oversized_buf.getvalue() + (b'\x00' * (5 * 1024 * 1024 + 1024))
                big_file = SimpleUploadedFile('too_big.png', oversized_bytes, content_type='image/png')
                bad_resp = self.client.post(
                    reverse('accounts:profile'),
                    {
                        'full_name': photo_user.full_name,
                        'phone_number': photo_user.phone_number,
                        'email': photo_user.email,
                        'street_name': photo_user.street_name,
                        'house_number': photo_user.house_number,
                        'property_relationship': photo_user.property_relationship,
                        'profile_photo': big_file,
                    },
                )
                self.assertEqual(bad_resp.status_code, 200)
                self.assertContains(bad_resp, 'Profile picture must be 5 MB or smaller.')

    def test_pwa_manifest_service_worker_and_mobile_app_shell(self):
        import json

        manifest_resp = self.client.get(reverse('portal:pwa_manifest'))
        self.assertEqual(manifest_resp.status_code, 200)
        self.assertIn('manifest+json', manifest_resp['Content-Type'])
        manifest_data = json.loads(manifest_resp.content.decode('utf-8'))
        self.assertEqual(manifest_data['start_url'], '/app/')
        self.assertEqual(manifest_data['display'], 'standalone')
        self.assertTrue(len(manifest_data['icons']) >= 2)

        sw_resp = self.client.get(reverse('portal:pwa_sw'))
        self.assertEqual(sw_resp.status_code, 200)
        self.assertIn('javascript', sw_resp['Content-Type'])
        self.assertEqual(sw_resp['Service-Worker-Allowed'], '/')

        app_resp = self.client.get(reverse('portal:mobile_app'))
        self.assertEqual(app_resp.status_code, 200)
        self.assertContains(app_resp, 'apple-mobile-web-app-capable')
        self.assertContains(app_resp, 'icon-180.png')
        self.assertContains(app_resp, 'mobileAppRoot')
        self.assertContains(app_resp, 'm-hero-card is-skeleton')
        self.assertContains(app_resp, 'm-skeleton-header-sub')
        self.assertNotContains(app_resp, 'Loading El-Kabir Estate App...')
        self.assertNotContains(app_resp, 'data-tab="gates"')
        self.assertNotContains(app_resp, 'Gate Pass')

        login_resp = self.client.get(reverse('accounts:login'))
        self.assertEqual(login_resp.status_code, 200)
        self.assertNotContains(login_resp, 'auth-feature-list')
        self.assertNotContains(login_resp, 'auth-demo-drawer')

        reg_resp = self.client.get(reverse('accounts:register'))
        self.assertEqual(reg_resp.status_code, 200)
        self.assertContains(reg_resp, 'roomPickerSkeleton')
        self.assertNotContains(reg_resp, 'auth-feature-list')

        self.client.force_login(self.admin)
        dash_resp = self.client.get(reverse('portal:dashboard'))
        self.assertEqual(dash_resp.status_code, 200)
        self.assertContains(dash_resp, 'portalNavSkeleton')
        guide_resp = self.client.get(reverse('portal:guidelines'))
        self.assertEqual(guide_resp.status_code, 200)
        self.assertNotContains(guide_resp, 'gate passes')
        self.client.logout()

    def test_mobile_api_auth_dashboard_gate_codes_notices_and_profile(self):
        import io
        import json
        import tempfile
        from PIL import Image

        # 1. Unauthenticated checks
        sess_unauth = self.client.get(reverse('portal:api_mobile_session'))
        self.assertEqual(sess_unauth.status_code, 200)
        self.assertFalse(sess_unauth.json()['authenticated'])

        dash_unauth = self.client.get(reverse('portal:api_mobile_dashboard'))
        self.assertEqual(dash_unauth.status_code, 401)

        # 2. Pending user is blocked from approved-member endpoints
        pending_user = User.objects.create_user(
            phone_number='08035559001',
            full_name='Pending Mobile User',
            street_name='Harmony Street',
            house_number='9',
            password='Password@123',
            property_relationship=User.PropertyRelationship.TENANT,
            approval_status=User.ApprovalStatus.PENDING,
        )
        login_pending = self.client.post(
            reverse('portal:api_mobile_login'),
            data=json.dumps({'identifier': '08035559001', 'password': 'Password@123'}),
            content_type='application/json',
        )
        self.assertEqual(login_pending.status_code, 200)
        dash_pending = self.client.get(reverse('portal:api_mobile_dashboard'))
        self.assertEqual(dash_pending.status_code, 403)
        self.assertEqual(dash_pending.json()['code'], 'pending_approval')

        # Logout
        logout_resp = self.client.post(reverse('portal:api_mobile_logout'))
        self.assertEqual(logout_resp.status_code, 200)

        # 3. Approved user login + dashboard + notices + gate codes + profile photo upload
        approved_user = User.objects.create_user(
            phone_number='08035559002',
            full_name='Approved Mobile User',
            email='mobile@example.com',
            street_name='Unity Crescent',
            house_number='21',
            password='Password@123',
            property_relationship=User.PropertyRelationship.RESIDENT_OWNER,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        Announcement.objects.create(
            title='Mobile Estate Notice',
            category=Announcement.Category.NOTICE,
            body='Sanitation exercise holds Saturday 7 AM.',
            is_published=True,
            is_archived=False,
            created_by=self.admin,
        )
        Announcement.objects.create(
            title='Hidden Draft Notice',
            category=Announcement.Category.NOTICE,
            body='Should not appear in mobile API.',
            is_published=False,
            created_by=self.admin,
        )

        # Verify remember_me=False uses browser-close cookie while remember_me=True saves 90-day session
        no_save_resp = self.client.post(
            reverse('portal:api_mobile_login'),
            data=json.dumps({'identifier': '08035559002', 'password': 'Password@123', 'remember_me': False}),
            content_type='application/json',
        )
        self.assertEqual(no_save_resp.status_code, 200)
        self.assertEqual(no_save_resp.cookies['sessionid']['max-age'], '')
        self.client.post(reverse('portal:api_mobile_logout'))

        web_login_page = self.client.get(reverse('accounts:login'))
        self.assertContains(web_login_page, 'Save my login (keep me signed in)')
        web_save_resp = self.client.post(
            reverse('accounts:login'),
            {'identifier': '08035559002', 'password': 'Password@123', 'remember_me': 'on'},
        )
        self.assertEqual(web_save_resp.status_code, 302)
        self.assertEqual(int(web_save_resp.cookies['sessionid']['max-age']), 60 * 60 * 24 * 90)
        self.client.post(reverse('accounts:logout'))

        login_ok = self.client.post(
            reverse('portal:api_mobile_login'),
            data=json.dumps({'identifier': '08035559002', 'password': 'Password@123', 'remember_me': True}),
            content_type='application/json',
        )
        self.assertEqual(login_ok.status_code, 200)
        self.assertTrue(login_ok.json()['ok'])
        self.assertEqual(int(login_ok.cookies['sessionid']['max-age']), 60 * 60 * 24 * 90)

        dash_ok = self.client.get(reverse('portal:api_mobile_dashboard'))
        self.assertEqual(dash_ok.status_code, 200)
        self.assertEqual(dash_ok.json()['user']['full_name'], 'Approved Mobile User')

        notices_ok = self.client.get(reverse('portal:api_mobile_notices'))
        self.assertEqual(notices_ok.status_code, 200)
        titles = [item['title'] for item in notices_ok.json()['items']]
        self.assertIn('Mobile Estate Notice', titles)
        self.assertNotIn('Hidden Draft Notice', titles)

        # Mobile gate code endpoints are disabled
        create_gate = self.client.post(
            reverse('portal:api_mobile_gate_codes'),
            data=json.dumps({'visitor_name': 'Sgt Musa Bello'}),
            content_type='application/json',
        )
        self.assertEqual(create_gate.status_code, 404)

        # Profile update + photo upload via mobile API
        img_buf = io.BytesIO()
        Image.new('RGB', (20, 20), color=(20, 77, 50)).save(img_buf, format='PNG')
        img_buf.seek(0)
        avatar = SimpleUploadedFile('mobile_avatar.png', img_buf.read(), content_type='image/png')

        with tempfile.TemporaryDirectory() as tmp_media:
            with self.settings(MEDIA_ROOT=tmp_media):
                prof_resp = self.client.post(
                    reverse('portal:api_mobile_profile'),
                    {
                        'full_name': 'Approved Mobile Updated',
                        'phone_number': approved_user.phone_number,
                        'email': approved_user.email,
                        'street_name': approved_user.street_name,
                        'house_number': approved_user.house_number,
                        'property_relationship': approved_user.property_relationship,
                        'profile_photo': avatar,
                    },
                )
                self.assertEqual(prof_resp.status_code, 200)
                self.assertEqual(prof_resp.json()['user']['full_name'], 'Approved Mobile Updated')
                self.assertTrue(bool(prof_resp.json()['user']['profile_photo_url']))

    def test_bundled_android_apk_download_requires_login_and_serves_valid_package(self):
        import io
        import zipfile

        download_url = reverse('portal:download_android_apk')

        # 1. Anonymous visitor opening root URL sees the Android APK / iPhone / Web chooser and can download APK directly
        root_resp = self.client.get(reverse('portal:dashboard'))
        self.assertEqual(root_resp.status_code, 200)
        self.assertContains(root_resp, 'Download Android App (APK)')
        self.assertContains(root_resp, 'Download for iPhone / iPad')
        self.assertContains(root_resp, 'Continue on Web')
        self.assertContains(root_resp, download_url)
        self.assertContains(root_resp, reverse('portal:download_ios_profile'))
        self.assertContains(root_resp, reverse('accounts:login'))

        anon_apk_resp = self.client.get(download_url)
        self.assertEqual(anon_apk_resp.status_code, 200)
        self.assertEqual(anon_apk_resp['Content-Type'], 'application/vnd.android.package-archive')
        b''.join(anon_apk_resp.streaming_content)

        sess_unauth = self.client.get(reverse('portal:api_mobile_session'))
        self.assertNotIn('apk_download', sess_unauth.json())

        # 2. Logged-in approved resident sees the optional APK link and can download a valid signed APK zip
        resident = User.objects.create_user(
            phone_number='08035559010',
            full_name='APK Download Resident',
            street_name='Command Close',
            house_number='18',
            password='Password@123',
            property_relationship=User.PropertyRelationship.RESIDENT_OWNER,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        self.client.force_login(resident)
        sess_auth = self.client.get(reverse('portal:api_mobile_session')).json()
        self.assertTrue(sess_auth['authenticated'])
        self.assertTrue(sess_auth['apk_download']['available'])
        self.assertEqual(sess_auth['apk_download']['package_id'], 'com.elkabirestate.portal')
        self.assertEqual(sess_auth['apk_download']['download_url'], download_url)

        dash_resp = self.client.get(reverse('portal:dashboard'))
        self.assertContains(dash_resp, download_url)

        apk_resp = self.client.get(download_url)
        self.assertEqual(apk_resp.status_code, 200)
        self.assertEqual(apk_resp['Content-Type'], 'application/vnd.android.package-archive')
        self.assertIn('.apk', apk_resp['Content-Disposition'])

        apk_bytes = b''.join(apk_resp.streaming_content)
        self.assertGreater(len(apk_bytes), 10000)
        with zipfile.ZipFile(io.BytesIO(apk_bytes)) as zf:
            names = set(zf.namelist())
            self.assertIn('AndroidManifest.xml', names)
            self.assertIn('classes.dex', names)
            self.assertIn('assets/connect.html', names)

        self.assertTrue(
            AuditLog.objects.filter(
                actor=resident,
                action='android_apk_downloaded',
            ).exists()
        )

    def test_ios_mobileconfig_profile_requires_login_and_serves_valid_webclip(self):
        import plistlib

        ios_url = reverse('portal:download_ios_profile')

        # 1. Anonymous visitor can download iOS profile directly from the chooser; mobile session JSON stays gated
        anon_ios_resp = self.client.get(ios_url)
        self.assertEqual(anon_ios_resp.status_code, 200)
        self.assertEqual(anon_ios_resp['Content-Type'], 'application/x-apple-aspen-config')

        sess_unauth = self.client.get(reverse('portal:api_mobile_session'))
        self.assertNotIn('ios_profile', sess_unauth.json())

        # 2. Logged-in user sees ios_profile metadata and receives valid Apple Web Clip plist
        resident = User.objects.create_user(
            phone_number='08035559020',
            full_name='iPhone Resident',
            street_name='Peace Avenue',
            house_number='12',
            password='Password@123',
            property_relationship=User.PropertyRelationship.RESIDENT_OWNER,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        self.client.force_login(resident)

        sess_auth = self.client.get(reverse('portal:api_mobile_session')).json()
        self.assertTrue(sess_auth['ios_profile']['available'])
        self.assertEqual(sess_auth['ios_profile']['download_url'], ios_url)

        profile_resp = self.client.get(ios_url)
        self.assertEqual(profile_resp.status_code, 200)
        self.assertEqual(profile_resp['Content-Type'], 'application/x-apple-aspen-config')
        self.assertIn('.mobileconfig', profile_resp['Content-Disposition'])

        parsed = plistlib.loads(profile_resp.content)
        self.assertEqual(parsed['PayloadType'], 'Configuration')
        clip = parsed['PayloadContent'][0]
        self.assertEqual(clip['PayloadType'], 'com.apple.webClip.managed')
        self.assertTrue(clip['FullScreen'])
        self.assertTrue(clip['Precomposed'])
        self.assertTrue(clip['URL'].endswith('/app/'))
        self.assertTrue(len(clip.get('Icon', b'')) > 100)

        self.assertTrue(
            AuditLog.objects.filter(
                actor=resident,
                action='ios_profile_downloaded',
            ).exists()
        )

    def test_alerts_for_signup_and_all_portal_events(self):
        from portal.models import ChatMessage, PortalNotification

        landlord = User.objects.create_user(
            phone_number='08038881111',
            full_name='Alert Landlord',
            street_name='Command Close',
            house_number='12',
            password='Password@123',
            property_relationship=User.PropertyRelationship.NON_RESIDENT_LANDLORD,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        room = PropertyRoom.objects.create(landlord=landlord, room_name='Flat 12A', is_available=True)

        # 1. Tenant signup sends alerts to admins, landlord, and the new user
        signup_resp = self.client.post(
            reverse('accounts:register'),
            {
                'property_relationship': User.PropertyRelationship.TENANT,
                'landlord_user': landlord.pk,
                'assigned_room': room.pk,
                'full_name': 'Alert Tenant',
                'phone_number': '08038882222',
                'password': 'StrongPassword@123',
                'confirm_password': 'StrongPassword@123',
            },
        )
        self.assertRedirects(signup_resp, reverse('accounts:pending_approval'))
        tenant = User.objects.get(phone_number='08038882222')

        self.assertTrue(PortalNotification.objects.filter(recipient=self.admin, title__icontains='New signup awaiting approval').exists())
        self.assertTrue(PortalNotification.objects.filter(recipient=self.chairman, title__icontains='New signup awaiting approval').exists())
        self.assertTrue(PortalNotification.objects.filter(recipient=landlord, title__icontains='New tenant registered').exists())
        self.assertTrue(PortalNotification.objects.filter(recipient=tenant, title__icontains='Signup received').exists())

        # Admin dashboard displays pending signup alert banner & unread alert strip
        self.client.force_login(self.admin)
        admin_dash = self.client.get(reverse('portal:dashboard'))
        self.assertContains(admin_dash, 'Review Signups')
        self.assertContains(admin_dash, 'New signup awaiting approval')

        # Approve tenant -> notifies tenant and landlord
        self.client.post(reverse('accounts:approve_member', args=[tenant.pk]))
        self.assertTrue(PortalNotification.objects.filter(recipient=tenant, title='Membership approved').exists())
        self.assertTrue(PortalNotification.objects.filter(recipient=landlord, title='Tenant approved on your property').exists())

        # 2. Announcement / activity alerts approved members
        self.client.post(
            reverse('portal:announcement_create'),
            {
                'title': 'Estate Security Meeting',
                'category': Announcement.Category.ACTIVITY,
                'priority': Announcement.Priority.IMPORTANT,
                'body': 'Meeting at the main gate pavilion.',
                'is_published': 'on',
            },
        )
        self.assertTrue(PortalNotification.objects.filter(recipient=tenant, title__icontains='Estate Security Meeting').exists())

        # 3. Enquiry alerts committee head & admins
        self.client.force_login(tenant)
        self.client.post(
            reverse('portal:enquiry_create'),
            {
                'enquiry_type': EnquiryReport.EnquiryType.ISSUE_REPORT,
                'committee': self.security_committee.pk,
                'subject': 'Gatehouse light out',
                'message': 'Needs urgent bulb replacement.',
            },
        )
        self.assertTrue(PortalNotification.objects.filter(recipient=self.sec_head, title__icontains='Security').exists())
        self.assertTrue(PortalNotification.objects.filter(recipient=self.admin, title__icontains='Gatehouse light out').exists())

        # 4. Funding submission -> financial officers; approval + spending -> approved members
        self.client.force_login(self.sec_head)
        self.client.post(
            reverse('portal:funding_create'),
            {
                'committee': self.security_committee.pk,
                'title': 'Security Torch Purchase',
                'amount_requested': '30000.00',
                'purpose': 'Night patrol torches',
            },
        )
        fr = FundingRequest.objects.get(title='Security Torch Purchase')
        self.assertTrue(PortalNotification.objects.filter(recipient=self.fin_officer, title__icontains=fr.request_code).exists())

        self.client.force_login(self.chairman)
        self.client.post(
            reverse('portal:funding_action', args=[fr.pk]),
            {'decision': 'approve', 'amount_approved': '30000.00', 'comment': 'Approved'},
        )
        self.assertTrue(PortalNotification.objects.filter(recipient=tenant, title__icontains='Committee budget approved').exists())

        self.client.force_login(self.sec_head)
        self.client.post(
            reverse('portal:spending_add', args=[fr.pk]),
            {
                'title': 'Bought 6 Patrol Torches',
                'amount_spent': '28000.00',
                'spent_date': timezone.localdate().isoformat(),
                'notes': 'Issued to night patrol.',
            },
        )
        self.assertTrue(PortalNotification.objects.filter(recipient=tenant, title__icontains='Committee spending update').exists())

        # 5. New charge alerts tenant; payment + reconciliation alert tenant & financial officers
        self.client.force_login(self.admin)
        self.client.post(
            reverse('payments:create_charge'),
            {
                'title': 'December Water Levy',
                'category': EstateCharge.Category.OTHER,
                'description': 'Water supply maintenance',
                'amount': '1500.00',
                'target_relationship': EstateCharge.TargetRelationship.ALL,
                'is_mandatory': 'on',
                'is_active': 'on',
            },
        )
        charge = EstateCharge.objects.get(title='December Water Levy')
        self.assertTrue(PortalNotification.objects.filter(recipient=tenant, title__icontains='December Water Levy').exists())

        self.client.force_login(tenant)
        self.client.post(reverse('payments:initiate_payment', args=[charge.pk]))
        tx = MemberPayment.objects.get(member=tenant, charge=charge)
        self.client.post(reverse('payments:sandbox_checkout', args=[tx.reference]), {'channel': 'card', 'outcome': 'success'})
        self.assertTrue(PortalNotification.objects.filter(recipient=tenant, title__icontains='Payment confirmed').exists())
        self.assertTrue(PortalNotification.objects.filter(recipient=self.fin_officer, title__icontains='Payment received').exists())

        self.client.force_login(self.fin_officer)
        self.client.post(reverse('payments:reconcile_payment', args=[tx.reference]), {'note': 'Verified'})
        self.assertTrue(PortalNotification.objects.filter(recipient=tenant, title__icontains='Payment reconciled').exists())

        # 6. Chatroom Member Alert alerts residents
        self.client.force_login(self.sec_head)
        self.client.post(
            reverse('portal:chatroom'),
            {'topic': ChatMessage.Topic.ALERT, 'message': 'Water maintenance starts at 2 PM.'},
        )
        self.assertTrue(PortalNotification.objects.filter(recipient=tenant, title__icontains='Member alert').exists())

        # 7. Opening a notification marks it read and redirects
        self.client.force_login(tenant)
        unread = PortalNotification.objects.filter(recipient=tenant, is_read=False).first()
        open_resp = self.client.get(reverse('portal:notification_open', args=[unread.pk]))
        self.assertEqual(open_resp.status_code, 302)
        unread.refresh_from_db()
        self.assertTrue(unread.is_read)

    def test_admin_full_committee_setup_crud_and_dashboard_links(self):
        from portal.models import PortalNotification

        member_a = User.objects.create_user(
            phone_number='08037770001',
            full_name='Com Member Alpha',
            street_name='Peace Avenue',
            house_number='14',
            password='Password@123',
            property_relationship=User.PropertyRelationship.RESIDENT_OWNER,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        member_b = User.objects.create_user(
            phone_number='08037770002',
            full_name='Com Member Beta',
            street_name='Unity Crescent',
            house_number='8',
            password='Password@123',
            property_relationship=User.PropertyRelationship.TENANT,
            approval_status=User.ApprovalStatus.APPROVED,
        )

        # Non-admin member cannot create or delete committees
        self.client.force_login(member_a)
        self.assertRedirects(self.client.get(reverse('portal:committee_create')), reverse('portal:dashboard'))
        self.assertRedirects(
            self.client.post(reverse('portal:committee_delete', args=[self.security_committee.slug])),
            reverse('portal:dashboard'),
        )

        # Admin sees setup shortcuts on dashboard and committees page
        self.client.force_login(self.admin)
        dash = self.client.get(reverse('portal:dashboard'))
        self.assertContains(dash, reverse('portal:committee_create'))
        self.assertContains(dash, reverse('accounts:create_member'))
        self.assertContains(dash, reverse('payments:reconcile_list') + '#createChargeCard')
        self.assertContains(dash, 'Committees &amp; Heads')
        self.assertContains(dash, 'Properties &amp; Rooms')

        com_list = self.client.get(reverse('portal:committees'))
        self.assertContains(com_list, '+ New Committee')

        # Admin creates a new committee and assigns head + members
        create_resp = self.client.post(
            reverse('portal:committee_create'),
            {
                'name': 'Water & Borehole',
                'head': member_a.pk,
                'members': [member_a.pk, member_b.pk],
                'mandate': 'Manages estate boreholes and water pumping schedule.',
                'meeting_schedule': 'Every second Saturday, 9:00 AM',
                'contact_info': '08037770001',
                'status_update': 'Pump servicing scheduled.',
            },
        )
        created = Committee.objects.get(name='Water & Borehole')
        self.assertRedirects(create_resp, reverse('portal:committee_detail', args=[created.slug]))
        member_a.refresh_from_db()
        self.assertEqual(member_a.role, User.Role.COMMITTEE_HEAD)
        self.assertEqual(created.members.count(), 2)
        self.assertTrue(
            PortalNotification.objects.filter(
                recipient=member_a,
                title__icontains='Appointed Head of Water & Borehole',
            ).exists()
        )

        # Admin renames committee and changes head; old head reverts cleanly to Member
        edit_resp = self.client.post(
            reverse('portal:committee_edit', args=[created.slug]),
            {
                'name': 'Water & Solar Utilities',
                'head': member_b.pk,
                'members': [member_b.pk],
                'mandate': 'Manages estate water and solar installations.',
                'meeting_schedule': 'Every first Saturday, 10:00 AM',
                'contact_info': '08037770002',
                'status_update': 'Updated utility desk.',
            },
        )
        created.refresh_from_db()
        self.assertEqual(created.name, 'Water & Solar Utilities')
        self.assertRedirects(edit_resp, reverse('portal:committee_detail', args=[created.slug]))
        member_a.refresh_from_db()
        member_b.refresh_from_db()
        self.assertEqual(member_a.role, User.Role.MEMBER)
        self.assertEqual(member_b.role, User.Role.COMMITTEE_HEAD)

        # Committee head can update operational details but cannot rename committee
        self.client.force_login(member_b)
        self.client.post(
            reverse('portal:committee_edit', args=[created.slug]),
            {
                'name': 'Should Not Rename',
                'head': self.admin.pk,
                'members': [member_b.pk],
                'mandate': 'Updated by head.',
                'meeting_schedule': 'Monthly',
                'contact_info': '08037770002',
                'status_update': 'Head status update.',
            },
        )
        created.refresh_from_db()
        self.assertEqual(created.name, 'Water & Solar Utilities')
        self.assertEqual(created.head, member_b)

        # Admin deletes committee cleanly when it has no linked funding/enquiries
        self.client.force_login(self.admin)
        del_resp = self.client.post(reverse('portal:committee_delete', args=[created.slug]))
        self.assertRedirects(del_resp, reverse('portal:committees'))
        self.assertFalse(Committee.objects.filter(pk=created.pk).exists())
        member_b.refresh_from_db()
        self.assertEqual(member_b.role, User.Role.MEMBER)
