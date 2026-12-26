from datetime import date, timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import PropertyRoom, User
from payments.models import EstateCharge, MemberPayment
from payments.services import calculate_paystack_fee, generate_payment_reference, generate_receipt_number
from portal.models import (
    Announcement,
    AuditLog,
    ChatMessage,
    Committee,
    EnquiryReport,
    FundingRequest,
    FundingSpendingUpdate,
    FundingWorkflowLog,
    PortalSettings,
)
from security.models import GateAccessCode, GateShiftLog, SecurityIncident


COMMITTEES_DATA = [
    ('Mediation', 'Resolves neighbour disputes, tenancy misunderstandings, and community harmony matters peacefully.'),
    ('Light', 'Oversees estate street lighting, solar installations, transformer liaison, and electrical maintenance.'),
    ('Works and Procurement', 'Manages civil repairs, road grading, drainage works, gatehouse upkeep, and vendor procurement.'),
    ('Medical/Health', 'Coordinates estate health outreach, emergency first-aid readiness, and clinic referrals.'),
    ('Environmental', 'Supervises sanitation exercises, refuse evacuation, greening, and drainage clearance.'),
    ('Reinforcement', 'Supports special estate infrastructure reinforcement, perimeter fencing, and emergency response.'),
    ('Women Affairs', 'Champions women and family welfare initiatives, empowerment programs, and community events.'),
    ('Welfare and Sports', 'Organizes resident welfare support, condolences/celebrations, and estate sporting activities.'),
    ('Security', 'Manages main gate access control, guard patrols, visitor verification, and police liaison.'),
    ('Legal', 'Advises estate leadership on tenancy rules, constitution compliance, and regulatory matters.'),
]


class Command(BaseCommand):
    help = 'Seed El-Kabir Police Housing Estate portal with committees, roles, charges, notices, and demo records.'

    def handle(self, *args, **options):
        super_admin, _ = User.objects.get_or_create(
            phone_number='08030000001',
            defaults={
                'full_name': 'ASP Abubakar Sadiq',
                'email': 'admin@elkabirestate.ng',
                'street_name': 'Command Close',
                'house_number': '1',
                'property_relationship': User.PropertyRelationship.RESIDENT_OWNER,
                'role': User.Role.SUPER_ADMIN,
                'is_financial_officer': True,
                'financial_title': 'Portal Super Admin',
                'approval_status': User.ApprovalStatus.APPROVED,
                'is_staff': True,
                'is_superuser': True,
                'approved_at': timezone.now(),
            },
        )
        if not super_admin.has_usable_password():
            super_admin.set_password('Admin@1234')
            super_admin.save()

        chairman, _ = User.objects.get_or_create(
            phone_number='08030000002',
            defaults={
                'full_name': 'CP Danladi Musa (Rtd.)',
                'email': 'chairman@elkabirestate.ng',
                'street_name': 'Command Close',
                'house_number': '2',
                'property_relationship': User.PropertyRelationship.RESIDENT_OWNER,
                'role': User.Role.ESTATE_CHAIRMAN,
                'is_financial_officer': True,
                'financial_title': 'Estate Chairman',
                'approval_status': User.ApprovalStatus.APPROVED,
                'approved_by': super_admin,
                'approved_at': timezone.now(),
            },
        )
        if not chairman.has_usable_password():
            chairman.set_password('Chair@1234')
            chairman.save()

        fin_officer, _ = User.objects.get_or_create(
            phone_number='08030000003',
            defaults={
                'full_name': 'DSP Grace Okonkwo',
                'email': 'finance@elkabirestate.ng',
                'street_name': 'Crescent A',
                'house_number': '5',
                'property_relationship': User.PropertyRelationship.RESIDENT_OWNER,
                'role': User.Role.MEMBER,
                'is_financial_officer': True,
                'financial_title': 'Estate Financial Secretary',
                'approval_status': User.ApprovalStatus.APPROVED,
                'approved_by': super_admin,
                'approved_at': timezone.now(),
            },
        )
        if not fin_officer.has_usable_password():
            fin_officer.set_password('Finance@1234')
            fin_officer.save()

        gate_officer, _ = User.objects.get_or_create(
            phone_number='08030000030',
            defaults={
                'full_name': 'Sgt. Idris Bello',
                'email': 'gatehouse@elkabirestate.ng',
                'street_name': 'Gatehouse Road',
                'house_number': 'Post 1',
                'property_relationship': User.PropertyRelationship.RESIDENT_OWNER,
                'role': User.Role.MEMBER,
                'is_security_officer': True,
                'security_post': 'Main Gatehouse Supervisor',
                'approval_status': User.ApprovalStatus.APPROVED,
                'approved_by': super_admin,
                'approved_at': timezone.now(),
            },
        )
        if not gate_officer.has_usable_password():
            gate_officer.set_password('Security@1234')
            gate_officer.save()

        # Create heads for all 10 committees
        head_specs = [
            ('08030000010', 'Insp. Haruna Garba', 'Peace Avenue', '4'),
            ('08030000011', 'Engr. Suleiman Bala', 'Unity Crescent', '9'),
            ('08030000012', 'SP Samuel Ojo', 'Harmony Street', '11'),
            ('08030000013', 'Dr. Amina Bello', 'Crescent A', '14'),
            ('08030000014', 'Sgt. Ibrahim Tanko', 'Peace Avenue', '18'),
            ('08030000015', 'DSP Peter Nwachukwu', 'Command Close', '8'),
            ('08030000016', 'Mrs. Hadiza Abdullahi', 'Harmony Street', '3'),
            ('08030000017', 'Insp. Joseph Yakubu', 'Unity Crescent', '15'),
            ('08030000018', 'CSP Lawal Mohammed', 'Gatehouse Road', '2'),
            ('08030000019', 'Barr. Fatima Aliyu', 'Crescent A', '10'),
        ]

        created_committees = {}
        for idx, ((name, mandate), (phone, full_name, street, house)) in enumerate(zip(COMMITTEES_DATA, head_specs)):
            head_user, _ = User.objects.get_or_create(
                phone_number=phone,
                defaults={
                    'full_name': full_name,
                    'street_name': street,
                    'house_number': house,
                    'property_relationship': User.PropertyRelationship.RESIDENT_OWNER,
                    'role': User.Role.COMMITTEE_HEAD,
                    'approval_status': User.ApprovalStatus.APPROVED,
                    'approved_by': super_admin,
                    'approved_at': timezone.now(),
                },
            )
            if not head_user.has_usable_password():
                head_user.set_password('Head@1234')
                head_user.save()

            committee, _ = Committee.objects.get_or_create(
                name=name,
                defaults={
                    'head': head_user,
                    'mandate': mandate,
                    'meeting_schedule': f'Every {("1st", "2nd", "3rd", "4th")[idx % 4]} Saturday, 10:00 AM',
                    'contact_info': f'{head_user.phone_number} · Estate Secretariat',
                    'status_update': f'{name} Committee desk is active and reviewing resident submissions.',
                },
            )
            created_committees[name] = committee

        resident_owner, _ = User.objects.get_or_create(
            phone_number='08030000020',
            defaults={
                'full_name': 'Insp. Tunde Adebayo',
                'email': 'tunde.adebayo@example.com',
                'street_name': 'Peace Avenue',
                'house_number': '12',
                'property_relationship': User.PropertyRelationship.RESIDENT_OWNER,
                'role': User.Role.MEMBER,
                'approval_status': User.ApprovalStatus.APPROVED,
                'approved_by': chairman,
                'approved_at': timezone.now(),
            },
        )
        if not resident_owner.has_usable_password():
            resident_owner.set_password('Member@1234')
            resident_owner.save()

        landlord, _ = User.objects.get_or_create(
            phone_number='08030000021',
            defaults={
                'full_name': 'Alh. Bello Usman',
                'street_name': 'Unity Crescent',
                'house_number': '19',
                'property_relationship': User.PropertyRelationship.NON_RESIDENT_LANDLORD,
                'role': User.Role.MEMBER,
                'approval_status': User.ApprovalStatus.APPROVED,
                'approved_by': chairman,
                'approved_at': timezone.now(),
            },
        )
        if not landlord.has_usable_password():
            landlord.set_password('Member@1234')
            landlord.save()

        room_19a, _ = PropertyRoom.objects.get_or_create(
            landlord=landlord,
            room_name='Room 19A',
            defaults={
                'street_name': 'Unity Crescent',
                'house_number': '19',
                'description': '2-Bedroom Front Flat',
                'is_available': True,
            },
        )
        room_19b, _ = PropertyRoom.objects.get_or_create(
            landlord=landlord,
            room_name='Room 19B',
            defaults={
                'street_name': 'Unity Crescent',
                'house_number': '19',
                'description': '2-Bedroom Rear Flat',
                'is_available': False,
            },
        )
        PropertyRoom.objects.get_or_create(
            landlord=landlord,
            room_name='Boys Quarters',
            defaults={
                'street_name': 'Unity Crescent',
                'house_number': '19',
                'description': 'Self-contained BQ room',
                'is_available': True,
            },
        )
        PropertyRoom.objects.get_or_create(
            landlord=resident_owner,
            room_name='Boys Quarters 1',
            defaults={
                'street_name': resident_owner.street_name,
                'house_number': resident_owner.house_number,
                'description': 'Detached guest room',
                'is_available': True,
            },
        )

        tenant, _ = User.objects.get_or_create(
            phone_number='08030000022',
            defaults={
                'full_name': 'Sgt. Chinedu Eze',
                'street_name': 'Unity Crescent',
                'house_number': '19',
                'property_relationship': User.PropertyRelationship.TENANT,
                'landlord_user': landlord,
                'assigned_room': room_19b,
                'landlord_name': 'Alh. Bello Usman',
                'landlord_phone': '08030000021',
                'household_size': 4,
                'role': User.Role.MEMBER,
                'approval_status': User.ApprovalStatus.APPROVED,
                'approved_by': super_admin,
                'approved_at': timezone.now(),
            },
        )
        if tenant.household_size is None:
            tenant.household_size = 4
            tenant.save(update_fields=['household_size'])
        if not tenant.has_usable_password():
            tenant.set_password('Member@1234')
            tenant.save()

        pending_member, _ = User.objects.get_or_create(
            phone_number='08030000099',
            defaults={
                'full_name': 'Mrs. Zainab Yahaya',
                'street_name': 'Harmony Street',
                'house_number': '7',
                'property_relationship': User.PropertyRelationship.TENANT,
                'landlord_name': 'CSP Ibrahim Yahaya',
                'landlord_phone': '08035554444',
                'household_size': 3,
                'role': User.Role.MEMBER,
                'approval_status': User.ApprovalStatus.PENDING,
            },
        )
        if pending_member.household_size is None:
            pending_member.household_size = 3
            pending_member.save(update_fields=['household_size'])
        if not pending_member.has_usable_password():
            pending_member.set_password('Pending@1234')
            pending_member.save()

        # Charges
        sec_charge, _ = EstateCharge.objects.get_or_create(
            title='Monthly Security & Gatehouse Due — Dec 2026',
            defaults={
                'category': EstateCharge.Category.SECURITY_DUE,
                'description': 'Monthly contribution for 24/7 main gate security personnel, barrier maintenance, and night patrol support.',
                'amount': Decimal('5000.00'),
                'due_date': date.today() + timedelta(days=20),
                'target_relationship': EstateCharge.TargetRelationship.ALL,
                'is_mandatory': True,
                'is_active': True,
                'created_by': super_admin,
            },
        )
        light_charge, _ = EstateCharge.objects.get_or_create(
            title='Solar Streetlight Maintenance Levy',
            defaults={
                'category': EstateCharge.Category.INFRASTRUCTURE,
                'description': 'Estate-wide battery and solar panel replacement levy managed by the Light Committee.',
                'amount': Decimal('10000.00'),
                'due_date': date.today() + timedelta(days=35),
                'target_relationship': EstateCharge.TargetRelationship.ALL,
                'is_mandatory': True,
                'is_active': True,
                'created_by': chairman,
            },
        )
        sanitation_charge, _ = EstateCharge.objects.get_or_create(
            title='Environmental & Waste Evacuation Due',
            defaults={
                'category': EstateCharge.Category.SANITATION,
                'description': 'Monthly refuse collection and estate drainage clearing contribution.',
                'amount': Decimal('2000.00'),
                'due_date': date.today() + timedelta(days=15),
                'target_relationship': EstateCharge.TargetRelationship.ALL,
                'is_mandatory': True,
                'is_active': True,
                'created_by': super_admin,
            },
        )

        # Sample payment
        if not MemberPayment.objects.exists():
            fee1 = calculate_paystack_fee(sec_charge.amount)
            p1 = MemberPayment.objects.create(
                member=resident_owner,
                charge=sec_charge,
                reference=generate_payment_reference(),
                base_amount=sec_charge.amount,
                gateway_fee=fee1,
                total_amount=sec_charge.amount + fee1,
                channel='Bank Transfer',
                masked_instrument='Paystack Virtual Account',
                status=MemberPayment.Status.SUCCESS,
                gateway_response='Approved',
                paid_at=timezone.now() - timedelta(days=2),
                is_reconciled=True,
                reconciled_by=fin_officer,
                reconciled_at=timezone.now() - timedelta(days=1),
                reconciliation_note='Confirmed in estate Zenith Bank settlement.',
            )
            p1.receipt_number = generate_receipt_number(p1.pk)
            p1.save(update_fields=['receipt_number'])

            fee2 = calculate_paystack_fee(sanitation_charge.amount)
            p2 = MemberPayment.objects.create(
                member=tenant,
                charge=sanitation_charge,
                reference=generate_payment_reference(),
                base_amount=sanitation_charge.amount,
                gateway_fee=fee2,
                total_amount=sanitation_charge.amount + fee2,
                channel='Card (Tokenized Checkout)',
                masked_instrument='Verve •••• 9912',
                status=MemberPayment.Status.SUCCESS,
                gateway_response='Approved',
                paid_at=timezone.now() - timedelta(hours=5),
                is_reconciled=False,
            )
            p2.receipt_number = generate_receipt_number(p2.pk)
            p2.save(update_fields=['receipt_number'])

        # Announcements & Activities
        if not Announcement.objects.exists():
            Announcement.objects.create(
                title='Strict Gate Barrier Access Verification for Visitors',
                category=Announcement.Category.NOTICE,
                priority=Announcement.Priority.URGENT,
                body=(
                    'All residents and tenants are reminded that visitors entering through the main Keffi gatehouse '
                    'must provide the host resident name and house number for gate log verification.'
                ),
                is_pinned=True,
                created_by=chairman,
            )
            Announcement.objects.create(
                title='General Estate Monthly Sanitation & Environmental Inspection',
                category=Announcement.Category.ACTIVITY,
                priority=Announcement.Priority.IMPORTANT,
                body='Residents are kindly requested to clear front drainages before 9:30 AM. Refuse trucks will pass through all streets.',
                event_date=timezone.now() + timedelta(days=6),
                event_location='All Estate Streets (Assembly at Main Gate Pavilion)',
                created_by=super_admin,
            )
            Announcement.objects.create(
                title='Online Dues Portal Launch for El-Kabir Residents & Landlords',
                category=Announcement.Category.ANNOUNCEMENT,
                priority=Announcement.Priority.NORMAL,
                body='Members can now verify their residence profiles, settle estate levies online via Paystack, and download official QR receipts.',
                created_by=super_admin,
            )

        # Funding Requests
        if not FundingRequest.objects.exists():
            sec_comm = created_committees['Security']
            light_comm = created_committees['Light']
            works_comm = created_committees['Works and Procurement']

            fr1 = FundingRequest.objects.create(
                committee=sec_comm,
                requested_by=sec_comm.head,
                title='Main Gatehouse Floodlight & Boom Barrier Maintenance',
                purpose='Repair the gatehouse security boom counterweight and install two high-lumen LED floodlights at the entry arch.',
                breakdown='2x Heavy-Duty LED Floodlights: ₦95,000\nBoom Arm Refurbishment & Paint: ₦55,000\nInstallation Labour: ₦25,000',
                amount_requested=Decimal('175000.00'),
                amount_approved=Decimal('175000.00'),
                status=FundingRequest.Status.APPROVED,
                reviewed_by=chairman,
                reviewed_at=timezone.now() - timedelta(days=3),
                current_comment='Approved in full for immediate main gate safety.',
            )
            FundingWorkflowLog.objects.create(
                funding_request=fr1,
                actor=sec_comm.head,
                action=FundingWorkflowLog.Action.SUBMITTED,
                comment='Submitted gatehouse maintenance request.',
            )
            FundingWorkflowLog.objects.create(
                funding_request=fr1,
                actor=chairman,
                action=FundingWorkflowLog.Action.APPROVED,
                comment='Approved in full for immediate main gate safety.',
            )
            FundingSpendingUpdate.objects.create(
                funding_request=fr1,
                posted_by=sec_comm.head,
                title='Purchase of 2 LED Floodlights and Gatehouse Bulbs',
                amount_spent=Decimal('95000.00'),
                vendor_or_payee='Keffi Solar & Electrical Ventures',
                receipt_reference='INV-KSE-204',
                notes='Lights delivered and mounted on the twin-arch gatehouse.',
                spent_date=date.today() - timedelta(days=1),
            )

            fr2 = FundingRequest.objects.create(
                committee=light_comm,
                requested_by=light_comm.head,
                title='Replacement of 4 Solar Batteries on Peace Avenue',
                purpose='Restore nighttime illumination along Peace Avenue poles 3 through 7.',
                breakdown='4x 200Ah Deep Cycle Batteries: ₦480,000\nCabling & Terminal Clamps: ₦35,000',
                amount_requested=Decimal('515000.00'),
                status=FundingRequest.Status.FORWARDED,
                assigned_officer=fin_officer,
                current_comment='Forwarded to Financial Secretary to confirm available infrastructure reserve.',
            )
            FundingWorkflowLog.objects.create(
                funding_request=fr2,
                actor=light_comm.head,
                action=FundingWorkflowLog.Action.SUBMITTED,
                comment='Submitted solar battery replacement quote.',
            )
            FundingWorkflowLog.objects.create(
                funding_request=fr2,
                actor=super_admin,
                action=FundingWorkflowLog.Action.FORWARDED,
                forwarded_to=fin_officer,
                comment='Please verify infrastructure reserve balance and add comment.',
            )

            fr3 = FundingRequest.objects.create(
                committee=works_comm,
                requested_by=works_comm.head,
                title='Laterite Grading of Unity Crescent Junction',
                purpose='Fill stormwater ruts near House 19–25 on Unity Crescent.',
                breakdown='Laterite Tippers & Compactor Hire: ₦220,000',
                amount_requested=Decimal('220000.00'),
                status=FundingRequest.Status.RETURNED,
                reviewed_by=chairman,
                reviewed_at=timezone.now() - timedelta(days=1),
                current_comment='Please attach two comparative contractor quotes and split labour vs material costs.',
            )
            FundingWorkflowLog.objects.create(
                funding_request=fr3,
                actor=works_comm.head,
                action=FundingWorkflowLog.Action.SUBMITTED,
                comment='Initial grading estimate submitted.',
            )
            FundingWorkflowLog.objects.create(
                funding_request=fr3,
                actor=chairman,
                action=FundingWorkflowLog.Action.RETURNED,
                comment='Please attach two comparative contractor quotes and split labour vs material costs.',
            )

        if not EnquiryReport.objects.exists():
            EnquiryReport.objects.create(
                member=resident_owner,
                committee=created_committees['Light'],
                enquiry_type=EnquiryReport.EnquiryType.ISSUE_REPORT,
                subject='Flickering streetlight pole near House 12, Peace Avenue',
                message='The solar streetlight opposite House 12 goes off around midnight. Kindly inspect the battery.',
                status=EnquiryReport.Status.IN_REVIEW,
                response='Logged for inspection during this weekend Light Committee maintenance round.',
                responded_by=created_committees['Light'].head,
                responded_at=timezone.now() - timedelta(hours=12),
            )

        if not GateAccessCode.objects.exists():
            now = timezone.now()
            GateAccessCode.objects.create(
                code='EK-482917',
                member=resident_owner,
                pass_type=GateAccessCode.PassType.VISITOR,
                visitor_name='Malam Musa Yakubu',
                visitor_phone='08037778899',
                vehicle_plate='KFF-214-AP',
                purpose='Family dinner visit',
                valid_from=now - timedelta(hours=1),
                valid_until=now + timedelta(hours=11),
                is_single_use=True,
                status=GateAccessCode.Status.ACTIVE,
            )
            GateAccessCode.objects.create(
                code='EK-731504',
                member=tenant,
                pass_type=GateAccessCode.PassType.DELIVERY,
                visitor_name='Dispatch Rider (GIG Logistics)',
                purpose='Parcel drop-off at House 19B',
                valid_from=now - timedelta(hours=4),
                valid_until=now + timedelta(hours=2),
                is_single_use=True,
                status=GateAccessCode.Status.USED,
                verified_by=gate_officer,
                verified_at=now - timedelta(hours=2),
                gate_notes='Cleared at main Keffi gate barrier.',
            )

        if not SecurityIncident.objects.exists():
            SecurityIncident.objects.create(
                title='Unscheduled delivery truck turned back pending host confirmation',
                category=SecurityIncident.Category.VISITOR_DISPUTE,
                severity=SecurityIncident.Severity.LOW,
                location='Main Gatehouse Barrier',
                description='Driver arrived without an EK access code. Host was contacted and issued code EK-731504.',
                status=SecurityIncident.Status.RESOLVED,
                reported_by=gate_officer,
                resolved_by=gate_officer,
                resolved_at=timezone.now() - timedelta(hours=2),
                resolution_notes='Host verified delivery and issued temporary pass.',
            )
            SecurityIncident.objects.create(
                title='Solar security floodlight flicker along East Perimeter',
                category=SecurityIncident.Category.PATROL_OBSERVATION,
                severity=SecurityIncident.Severity.MEDIUM,
                location='East Perimeter Fence, Unity Crescent',
                description='Night patrol noted reduced illumination near Pole 9.',
                status=SecurityIncident.Status.INVESTIGATING,
                reported_by=created_committees['Security'].head,
            )

        if not GateShiftLog.objects.exists():
            GateShiftLog.objects.create(
                officer=gate_officer,
                shift_type=GateShiftLog.ShiftType.DAY_GATE,
                checkpoint_summary='Main gate barrier operational, visitor log active, 12 residents checked in smoothly.',
            )

        if not ChatMessage.objects.exists():
            ChatMessage.objects.create(
                author=resident_owner,
                topic=ChatMessage.Topic.UTILITY,
                message='Solar streetlamp opposite House 12 Peace Avenue is back on after Light Committee check.',
            )
            ChatMessage.objects.create(
                author=tenant,
                topic=ChatMessage.Topic.GENERAL,
                message='Good afternoon neighbours, kindly note water tanker delivery is arriving at Unity Crescent around 4 PM.',
            )
            ChatMessage.objects.create(
                author=chairman,
                topic=ChatMessage.Topic.ALERT,
                message='Welcome to the El-Kabir Community Chatroom. Keep notices respectful and verified.',
                is_pinned=True,
            )

        PortalSettings.get_solo()

        if created_committees.get('Security') and not created_committees['Security'].members.exists():
            created_committees['Security'].members.add(gate_officer, resident_owner)
        if created_committees.get('Works and Procurement') and not created_committees['Works and Procurement'].members.exists():
            created_committees['Works and Procurement'].members.add(resident_owner, fin_officer)
        if created_committees.get('Light') and not created_committees['Light'].members.exists():
            created_committees['Light'].members.add(resident_owner, tenant)

        if not AuditLog.objects.exists():
            AuditLog.objects.create(
                actor=super_admin,
                actor_name=super_admin.full_name,
                actor_role=super_admin.role_summary,
                action='portal_seeded',
                category=AuditLog.Category.COMMITTEE,
                target_type='System',
                target_id='INIT',
                summary='Initialized El-Kabir Police Housing Estate portal with 10 committees and initial records.',
            )

        self.stdout.write(self.style.SUCCESS('El-Kabir Estate portal seeded successfully.'))
