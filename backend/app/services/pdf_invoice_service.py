"""Dependency-free standards-compliant PDF 1.4 invoice renderer for USEReady SaaS Billing."""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class PdfInvoiceData:
    """Immutable snapshot passed to PDF renderer."""

    invoice_number: str
    status: str
    is_sandbox: bool
    organization_name: str
    organization_id: str
    billing_period_key: str
    period_start_iso: str
    period_end_iso: str
    currency: str
    plan_slug: str
    pricing_available: bool
    total_requests: int
    reported_input_tokens: int
    reported_output_tokens: int
    total_reported_tokens: int
    unavailable_token_requests: int
    billable_requests: int
    billable_tokens: int
    subscription_amount: str
    usage_amount: str
    adjustments_amount: str
    tax_rate_pct: str
    tax_amount: str
    total_amount: str
    due_date_iso: str
    issued_at_iso: str
    paid_at_iso: str | None
    line_items: list[dict[str, object]]
    payment_references: list[str]


def _escape_pdf_text(text: str) -> str:
    ascii_safe = text.encode("latin-1", errors="replace").decode("latin-1")
    return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


class InvoicePdfRenderer:
    """Renders valid single-page PDF 1.4 documents with exact xref byte table."""

    @staticmethod
    def render(data: PdfInvoiceData) -> bytes:
        commands: list[str] = []

        def draw_text(x: int, y: int, text: str, *, font: str = "F1", size: int = 10) -> None:
            commands.append(
                f"BT /{font} {size} Tf 1 0 0 1 {x} {y} Tm ({_escape_pdf_text(text)}) Tj ET"
            )

        def draw_rule(y: int) -> None:
            commands.append(f"0.8 w 48 {y} m 564 {y} l S")

        # Header
        draw_text(48, 756, "USEReady AI Gateway — SaaS Billing Invoice", font="F2", size=15)
        mode_banner = (
            "SANDBOX MODE ONLY — ZERO REAL FINANCIAL SETTLEMENT"
            if data.is_sandbox
            else "COMMERCIAL BILLING INVOICE"
        )
        draw_text(48, 738, mode_banner, font="F2", size=9)
        draw_rule(730)

        # Summary Block
        draw_text(48, 712, f"Invoice Number: {data.invoice_number}", font="F2", size=10)
        draw_text(340, 712, f"Status: {data.status}", font="F2", size=10)
        draw_text(48, 696, f"Organization: {data.organization_name[:42]}", size=10)
        draw_text(340, 696, f"Org ID: {data.organization_id[:24]}", size=9)
        draw_text(48, 680, f"Billing Period: {data.billing_period_key} ({data.period_start_iso[:10]} to {data.period_end_iso[:10]})", size=9)
        draw_text(340, 680, f"Plan Tier: {data.plan_slug}", size=9)
        draw_text(48, 664, f"Issued: {data.issued_at_iso[:19]} UTC", size=9)
        draw_text(340, 664, f"Due Date: {data.due_date_iso[:19]} UTC", size=9)
        if data.paid_at_iso:
            draw_text(48, 648, f"Paid Timestamp: {data.paid_at_iso[:19]} UTC", font="F2", size=9)

        draw_rule(636)

        # Usage Summary
        draw_text(48, 620, "Authoritative Usage Summary (Phase 14 Ledger)", font="F2", size=11)
        draw_text(
            48,
            604,
            f"Logical Requests: {data.total_requests}   |   Billable Overage Requests: {data.billable_requests}",
            size=9,
        )
        draw_text(
            48,
            589,
            f"Reported Tokens (In/Out/Total): {data.reported_input_tokens} / {data.reported_output_tokens} / {data.total_reported_tokens}   |   Billable Tokens: {data.billable_tokens}",
            size=9,
        )
        if data.unavailable_token_requests > 0:
            draw_text(
                48,
                574,
                f"Note: {data.unavailable_token_requests} request(s) had unreported upstream tokens and were NOT billed for tokens.",
                size=8,
            )

        draw_rule(560)

        # Line Items Table
        y = 542
        draw_text(48, y, "Description", font="F2", size=9)
        draw_text(350, y, "Quantity", font="F2", size=9)
        draw_text(435, y, "Unit Rate", font="F2", size=9)
        draw_text(508, y, "Amount", font="F2", size=9)
        y -= 14

        for item in data.line_items[:14]:
            desc = str(item.get("description") or item.get("label") or "Charge")[:52]
            qty = str(item.get("quantity") or "-")[:14]
            rate = str(item.get("unit_rate") or "-")[:14]
            amt = f"{data.currency} {item.get('amount', '0.00')}"
            draw_text(48, y, desc, size=8)
            draw_text(350, y, qty, size=8)
            draw_text(435, y, rate, size=8)
            draw_text(508, y, amt, size=8)
            y -= 15
            if y < 220:
                break

        draw_rule(max(195, y - 4))
        ty = max(175, y - 22)

        if not data.pricing_available:
            draw_text(
                48,
                ty,
                "Pricing Status: Charge calculation unavailable (no active pricing version configured).",
                font="F2",
                size=9,
            )
            ty -= 18

        draw_text(340, ty, f"Subscription Charge:   {data.currency} {data.subscription_amount}", size=9)
        ty -= 14
        draw_text(340, ty, f"Usage Overage Charge:  {data.currency} {data.usage_amount}", size=9)
        ty -= 14
        draw_text(340, ty, f"Adjustments (Credits): {data.currency} {data.adjustments_amount}", size=9)
        ty -= 14
        draw_text(340, ty, f"Tax ({data.tax_rate_pct}%):          {data.currency} {data.tax_amount}", size=9)
        ty -= 16
        draw_text(
            340,
            ty,
            f"TOTAL DUE ({data.currency}):      {data.total_amount}",
            font="F2",
            size=11,
        )

        if data.payment_references:
            draw_text(
                48,
                84,
                f"Sandbox Payment Ref(s): {', '.join(data.payment_references[:3])[:78]}",
                size=8,
            )

        draw_text(
            48,
            56,
            "Generated by USEReady SaaS Billing Automation Engine. Decimal exact accounting.",
            size=8,
        )

        stream_bytes = "\n".join(commands).encode("latin-1", errors="replace")

        objects: list[bytes] = [
            b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
            b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
            (
                b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                b"/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>\nendobj\n"
            ),
            b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
            b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n",
            (
                f"6 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
                + stream_bytes
                + b"\nendstream\nendobj\n"
            ),
        ]

        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets: list[int] = [0]
        for obj in objects:
            offsets.append(len(out))
            out.extend(obj)

        xref_offset = len(out)
        out.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
        out.extend(b"0000000000 65535 f \n")
        for off in offsets[1:]:
            out.extend(f"{off:010d} 00000 n \n".encode("ascii"))

        out.extend(
            (
                f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
                f"startxref\n{xref_offset}\n%%EOF\n"
            ).encode("ascii")
        )
        return bytes(out)


def fmt_money(value: Decimal) -> str:
    return f"{value.quantize(Decimal('0.01')):.2f}"
