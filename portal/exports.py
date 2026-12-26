from decimal import Decimal
from io import BytesIO


def build_admin_excel_workbook(*, metrics, members, payments, funding_requests, enquiries, gate_codes) -> BytesIO:
    """Build a styled multi-sheet Excel (.xlsx) workbook for estate administration."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    header_fill = PatternFill(start_color='14422E', end_color='14422E', fill_type='solid')
    header_font = Font(bold=True, color='FFFFFF', size=11)
    title_font = Font(bold=True, color='14422E', size=14)
    bold_font = Font(bold=True)
    currency_fmt = '₦#,##0.00'

    def style_sheet_table(ws, headers, rows, currency_cols=()):
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=ws.max_row, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal='left', vertical='center')
        ws.freeze_panes = f'A{ws.max_row + 1}'

        for row in rows:
            ws.append(list(row))
            for col_idx in currency_cols:
                c = ws.cell(row=ws.max_row, column=col_idx)
                c.number_format = currency_fmt

        for col_idx in range(1, len(headers) + 1):
            max_len = max(
                len(str(ws.cell(row=r, column=col_idx).value or ''))
                for r in range(1, ws.max_row + 1)
            )
            ws.column_dimensions[get_column_letter(col_idx)].width = min(max(max_len + 4, 14), 42)

    # Sheet 1: Executive Summary
    ws_summary = wb.active
    ws_summary.title = 'Summary'
    ws_summary['A1'] = 'El-Kabir Police Housing Estate, Keffi — Administration Report'
    ws_summary['A1'].font = title_font
    ws_summary.append([])
    summary_rows = [
        ('Verified Members', metrics['approved_members']),
        ('Pending Membership Approvals', metrics['pending_members']),
        ('Resident House Owners', metrics['owners_count']),
        ('Non-Resident Landlords', metrics['landlords_count']),
        ('Registered Tenants', metrics['tenants_count']),
        ('Total Estate Dues Collected (NGN)', float(metrics['total_collected'])),
        ('Reconciled Payments', metrics['reconciled_payments']),
        ('Unreconciled Payments', metrics['unreconciled_payments']),
        ('Approved Committee Funding (NGN)', float(metrics['approved_funding_total'])),
        ('Pending Funding Requests', metrics['pending_funding']),
        ('Open Enquiries & Issues', metrics['open_enquiries']),
        ('Active Gate Access Passes', metrics['active_gate_codes']),
    ]
    style_sheet_table(ws_summary, ['Metric', 'Value'], summary_rows)
    for row_idx in (9, 12):
        ws_summary.cell(row=row_idx, column=2).number_format = currency_fmt
    for r in range(4, ws_summary.max_row + 1):
        ws_summary.cell(row=r, column=1).font = bold_font

    # Sheet 2: Members & Residence
    ws_members = wb.create_sheet('Members & Residence')
    member_rows = [
        (
            m.full_name,
            m.phone_number,
            m.email or '',
            m.street_name,
            m.house_number,
            m.get_property_relationship_display(),
            m.landlord_name or '',
            m.landlord_phone or '',
            m.household_size if m.household_size is not None else '',
            m.role_summary,
            m.get_approval_status_display(),
            m.date_joined.strftime('%Y-%m-%d %H:%M'),
        )
        for m in members
    ]
    style_sheet_table(
        ws_members,
        [
            'Full Name', 'Phone Number', 'Email', 'Street Name', 'House Number',
            'Property Relationship', 'Landlord Name', 'Landlord Phone', 'Household Size', 'Role',
            'Approval Status', 'Date Joined',
        ],
        member_rows,
    )

    # Sheet 3: Payments Ledger
    ws_payments = wb.create_sheet('Payments Ledger')
    payment_rows = [
        (
            p.reference,
            p.receipt_number or '',
            p.member.full_name,
            p.member.residence_label,
            p.charge.title,
            float(p.base_amount),
            float(p.gateway_fee),
            float(p.total_amount),
            p.channel or '',
            p.get_status_display(),
            'Yes' if p.is_reconciled else 'No',
            (p.paid_at or p.created_at).strftime('%Y-%m-%d %H:%M'),
        )
        for p in payments
    ]
    style_sheet_table(
        ws_payments,
        [
            'Reference', 'Receipt Number', 'Member', 'Residence', 'Charge Purpose',
            'Base Amount', 'Gateway Fee', 'Total Paid', 'Channel', 'Status',
            'Reconciled', 'Date',
        ],
        payment_rows,
        currency_cols=(6, 7, 8),
    )

    # Sheet 4: Committee Funding
    ws_funding = wb.create_sheet('Committee Funding')
    funding_rows = [
        (
            fr.request_code,
            fr.committee.name,
            fr.title,
            fr.requested_by.full_name,
            float(fr.amount_requested),
            float(fr.amount_approved) if fr.amount_approved is not None else 0.0,
            float(fr.total_spent),
            float(fr.remaining_balance) if fr.status == 'approved' else 0.0,
            fr.get_status_display(),
            fr.created_at.strftime('%Y-%m-%d %H:%M'),
        )
        for fr in funding_requests
    ]
    style_sheet_table(
        ws_funding,
        [
            'Request Code', 'Committee', 'Title', 'Requested By',
            'Amount Requested', 'Amount Approved', 'Total Spent', 'Remaining Balance',
            'Status', 'Submitted Date',
        ],
        funding_rows,
        currency_cols=(5, 6, 7, 8),
    )

    # Sheet 5: Gate Passes & Enquiries
    ws_ops = wb.create_sheet('Gate Passes & Enquiries')
    ops_rows = [
        (
            'Gate Pass',
            gc.code,
            gc.visitor_name,
            gc.member.residence_label,
            gc.get_pass_type_display(),
            gc.effective_status.title(),
            gc.valid_until.strftime('%Y-%m-%d %H:%M'),
        )
        for gc in gate_codes
    ] + [
        (
            eq.get_enquiry_type_display(),
            f'ENQ-{eq.pk}',
            eq.subject,
            eq.member.residence_label,
            eq.committee.name if eq.committee else 'General Management',
            eq.get_status_display(),
            eq.created_at.strftime('%Y-%m-%d %H:%M'),
        )
        for eq in enquiries
    ]
    style_sheet_table(
        ws_ops,
        ['Record Type', 'Code / ID', 'Subject / Visitor', 'Residence', 'Category / Committee', 'Status', 'Date'],
        ops_rows,
    )

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output


def build_admin_pdf_report(*, metrics, revenue_by_charge, committee_funding_summary, recent_payments, funding_queue, generated_by) -> BytesIO:
    """Build a crisp A4 multi-page PDF executive report with charts and tables."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    buffer = BytesIO()
    plt.rcParams['font.sans-serif'] = ['DejaVu Sans']
    plt.rcParams['axes.edgecolor'] = '#CBD5E1'
    plt.rcParams['axes.linewidth'] = 0.8

    with PdfPages(buffer) as pdf:
        # -------- Page 1: Executive Summary & Charts --------
        fig = plt.figure(figsize=(8.27, 11.69), dpi=150)  # A4 Portrait
        fig.patch.set_facecolor('#FFFFFF')

        # Masthead
        fig.text(0.06, 0.955, 'EL-KABIR POLICE HOUSING ESTATE, KEFFI', fontsize=10, fontweight='bold', color='#14422E')
        fig.text(0.06, 0.930, 'Estate Administration Executive Report', fontsize=18, fontweight='bold', color='#141815')
        fig.text(0.06, 0.910, f'Prepared by: {generated_by}', fontsize=9.5, color='#5C655E')

        # KPI Strip box
        kpi_ax = fig.add_axes([0.06, 0.80, 0.88, 0.09])
        kpi_ax.axis('off')
        kpis = [
            ('Verified Members', f"{metrics['approved_members']} ({metrics['pending_members']} pending)"),
            ('Dues Collected', f"NGN {metrics['total_collected']:,.2f}"),
            ('Funding Approved', f"NGN {metrics['approved_funding_total']:,.2f}"),
            ('Active Gate Passes', f"{metrics['active_gate_codes']} active"),
        ]
        for idx, (lbl, val) in enumerate(kpis):
            x0 = idx * 0.255
            rect = matplotlib.patches.FancyBboxPatch(
                (x0, 0.05), 0.235, 0.88,
                boxstyle='round,pad=0.02,rounding_size=0.04',
                facecolor='#F7F6F2', edgecolor='#D5D9D6', linewidth=0.9,
            )
            kpi_ax.add_patch(rect)
            kpi_ax.text(x0 + 0.015, 0.68, lbl, fontsize=8.5, color='#5C655E', fontweight='bold')
            kpi_ax.text(x0 + 0.015, 0.25, val, fontsize=10, color='#141815', fontweight='bold')

        # Chart 1: Revenue by Charge
        ax1 = fig.add_axes([0.09, 0.50, 0.52, 0.24])
        if revenue_by_charge['labels']:
            labels = [lbl[:24] + ('...' if len(lbl) > 24 else '') for lbl in revenue_by_charge['labels']]
            values = revenue_by_charge['values']
            y_pos = range(len(labels))
            ax1.barh(list(y_pos), values, color='#14422E', height=0.55)
            ax1.set_yticks(list(y_pos))
            ax1.set_yticklabels(labels, fontsize=8.5, color='#141815')
            ax1.invert_yaxis()
            ax1.set_xlabel('Collected (NGN)', fontsize=8.5, color='#5C655E')
            ax1.set_title('Dues Collected by Charge', fontsize=11, fontweight='bold', loc='left', color='#141815', pad=8)
            ax1.spines['top'].set_visible(False)
            ax1.spines['right'].set_visible(False)
            ax1.tick_params(axis='x', labelsize=8)
        else:
            ax1.text(0.5, 0.5, 'No payment collections yet', ha='center', va='center', color='#5C655E')
            ax1.set_title('Dues Collected by Charge', fontsize=11, fontweight='bold', loc='left', color='#141815')
            ax1.axis('off')

        # Chart 2: Residence Mix Pie/Donut
        ax2 = fig.add_axes([0.66, 0.49, 0.28, 0.25])
        mix_vals = [metrics['owners_count'], metrics['landlords_count'], metrics['tenants_count']]
        mix_labels = ['Owners', 'Landlords', 'Tenants']
        if sum(mix_vals) > 0:
            ax2.pie(
                mix_vals,
                labels=mix_labels,
                autopct='%1.0f%%',
                colors=['#14422E', '#5B7366', '#9CA8A1'],
                wedgeprops={'width': 0.45, 'edgecolor': '#FFFFFF', 'linewidth': 1.5},
                textprops={'fontsize': 8, 'color': '#141815'},
            )
        else:
            ax2.text(0.5, 0.5, 'No verified\nmembers', ha='center', va='center', color='#5C655E')
            ax2.axis('off')
        ax2.set_title('Residence Mix', fontsize=11, fontweight='bold', color='#141815', pad=8)

        # Chart 3: Committee Funding Comparison
        ax3 = fig.add_axes([0.09, 0.14, 0.85, 0.26])
        if committee_funding_summary['labels']:
            c_labels = [c[:16] for c in committee_funding_summary['labels']]
            x = list(range(len(c_labels)))
            w = 0.26
            ax3.bar([i - w for i in x], committee_funding_summary['requested'], width=w, label='Requested', color='#9CA8A1')
            ax3.bar(x, committee_funding_summary['approved'], width=w, label='Approved', color='#14422E')
            ax3.bar([i + w for i in x], committee_funding_summary['spent'], width=w, label='Spent', color='#B86B2B')
            ax3.set_xticks(x)
            ax3.set_xticklabels(c_labels, fontsize=8, rotation=15, ha='right', color='#141815')
            ax3.set_ylabel('Amount (NGN)', fontsize=8.5, color='#5C655E')
            ax3.set_title('Committee Funding: Requested vs Approved vs Spent', fontsize=11, fontweight='bold', loc='left', color='#141815', pad=8)
            ax3.spines['top'].set_visible(False)
            ax3.spines['right'].set_visible(False)
            ax3.legend(frameon=False, fontsize=8.5, loc='upper right')
            ax3.tick_params(axis='y', labelsize=8)
        else:
            ax3.text(0.5, 0.5, 'No committee funding requests yet', ha='center', va='center', color='#5C655E')
            ax3.set_title('Committee Funding Overview', fontsize=11, fontweight='bold', loc='left', color='#141815')
            ax3.axis('off')

        fig.text(0.06, 0.04, 'El-Kabir Police Housing Estate Portal — Official Administration Summary (Page 1)', fontsize=8, color='#5C655E')
        pdf.savefig(fig)
        plt.close(fig)

        # -------- Page 2: Recent Payments & Funding Queue Tables --------
        fig2 = plt.figure(figsize=(8.27, 11.69), dpi=150)
        fig2.patch.set_facecolor('#FFFFFF')
        fig2.text(0.06, 0.95, 'Payments Ledger & Committee Funding Queue', fontsize=15, fontweight='bold', color='#141815')

        # Table 1: Recent Payments
        ax_t1 = fig2.add_axes([0.06, 0.54, 0.88, 0.36])
        ax_t1.axis('off')
        ax_t1.set_title('Recent Estate Payments', fontsize=11, fontweight='bold', loc='left', color='#14422E', pad=8)
        pay_rows = [
            [
                p.member.full_name[:22],
                p.member.residence_label[:20],
                p.charge.title[:26],
                f'NGN {p.base_amount:,.2f}',
                'Reconciled' if p.is_reconciled else p.get_status_display(),
            ]
            for p in recent_payments[:10]
        ] or [['No payments recorded', '-', '-', '-', '-']]
        tbl1 = ax_t1.table(
            cellText=pay_rows,
            colLabels=['Member', 'Residence', 'Charge', 'Amount', 'Status'],
            loc='upper left',
            cellLoc='left',
            colWidths=[0.22, 0.20, 0.28, 0.15, 0.15],
        )
        tbl1.auto_set_font_size(False)
        tbl1.set_fontsize(8)
        tbl1.scale(1, 1.45)
        for (r, c), cell in tbl1.get_celld().items():
            cell.set_edgecolor('#E2E0D8')
            if r == 0:
                cell.set_facecolor('#14422E')
                cell.set_text_props(color='#FFFFFF', weight='bold')
            else:
                cell.set_facecolor('#FFFFFF' if r % 2 else '#F7F6F2')

        # Table 2: Funding Requests
        ax_t2 = fig2.add_axes([0.06, 0.10, 0.88, 0.36])
        ax_t2.axis('off')
        ax_t2.set_title('Committee Funding Requests Queue', fontsize=11, fontweight='bold', loc='left', color='#14422E', pad=8)
        fr_rows = [
            [
                fr.request_code,
                fr.committee.name[:18],
                fr.title[:28],
                f'NGN {fr.amount_requested:,.2f}',
                fr.get_status_display()[:20],
            ]
            for fr in funding_queue[:10]
        ] or [['No active requests in queue', '-', '-', '-', '-']]
        tbl2 = ax_t2.table(
            cellText=fr_rows,
            colLabels=['Code', 'Committee', 'Title', 'Requested', 'Status'],
            loc='upper left',
            cellLoc='left',
            colWidths=[0.14, 0.18, 0.32, 0.16, 0.20],
        )
        tbl2.auto_set_font_size(False)
        tbl2.set_fontsize(8)
        tbl2.scale(1, 1.45)
        for (r, c), cell in tbl2.get_celld().items():
            cell.set_edgecolor('#E2E0D8')
            if r == 0:
                cell.set_facecolor('#14422E')
                cell.set_text_props(color='#FFFFFF', weight='bold')
            else:
                cell.set_facecolor('#FFFFFF' if r % 2 else '#F7F6F2')

        fig2.text(0.06, 0.04, 'El-Kabir Police Housing Estate Portal — Official Administration Summary (Page 2)', fontsize=8, color='#5C655E')
        pdf.savefig(fig2)
        plt.close(fig2)

    buffer.seek(0)
    return buffer
