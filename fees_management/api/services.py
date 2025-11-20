from calendar import monthrange
from datetime import date
from decimal import Decimal
from django.db import transaction
from django.utils import timezone

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

from .models import FeeInvoice, Student

def _add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    y = d.year + m // 12
    m = m % 12 + 1
    day = min(d.day, monthrange(y, m)[1])
    return date(y, m, day)

def notify_ws(user_id: str, payload: dict):
    layer = get_channel_layer()
    async_to_sync(layer.group_send)(f"user_{user_id}", {"type": "send_notification", "notification": payload})

def generate_term_invoices(assigned_fee, start_date: date | None = None) -> list[FeeInvoice]:
    """Create invoices for an AssignedFee based on its structure.term_type."""
    start = start_date or timezone.now().date()
    term = (assigned_fee.structure.term_type or "").lower()
    splits = {"monthly": 12, "quarterly": 4, "semester": 2, "annual": 1}.get(term)
    if not splits:
        raise ValueError("Unsupported term_type")

    per = (assigned_fee.base_amount or 0) / splits
    created = []

    with transaction.atomic():
        for idx in range(splits):
            if term == "monthly":
                due = _add_months(start, idx)
            elif term == "quarterly":
                due = _add_months(start, 3 * idx)
            elif term == "semester":
                due = _add_months(start, 6 * idx)
            else:
                due = start

            # idempotent on (AssignedFee, due_date)
            if FeeInvoice.objects.filter(assigned_fee=assigned_fee, due_date=due).exists():
                continue

            inv = FeeInvoice.objects.create(
                assigned_fee=assigned_fee,
                invoice_no=f"INV-{assigned_fee.id.hex[:6]}-{FeeInvoice.objects.filter(assigned_fee=assigned_fee).count()+1}",
                total_amount=per,
                status="pending",
                due_date=due,
                approved=True,            # flip to False if you want admin approval first
                created_by=None           # set from view user if you like
            )
            inv.calculate_total()
            created.append(inv)

    return created

def apply_advance_balance(student: Student) -> Decimal:
    """Use student's advance to auto-pay upcoming approved pending invoices in order (no partials)."""
    bal = Decimal(student.advance_balance or 0)
    if bal <= 0:
        return bal

    invoices = (
        FeeInvoice.objects
        .filter(assigned_fee__student=student, status="pending", approved=True)
        .order_by("due_date", "created_at")
    )

    used = Decimal("0.00")
    with transaction.atomic():
        for inv in invoices:
            due_amount = Decimal(inv.calculate_total())
            if due_amount <= 0:
                continue
            if bal >= due_amount:
                inv.status = "paid"
                inv.paid_at = timezone.now()
                inv.save(update_fields=["status", "paid_at"])
                bal -= due_amount
                used += due_amount
            else:
                break

        student.advance_balance = bal
        student.save(update_fields=["advance_balance"])

    notify_ws(student.user.id, {
        "type": "summary_update",
        "message": f"Advance applied. Remaining ₹{bal}.",
        "status": "updated",
        "data": {"advance_balance": float(bal), "used_amount": float(used)}
    })
    return bal
