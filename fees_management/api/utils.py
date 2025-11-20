from datetime import date
from calendar import monthrange
import calendar

def _add_months(source_date, months):
    """
    Safely add months to a date, handling year rollover and end-of-month cases.
    Example: _add_months(date(2025, 1, 31), 1) → 2025-02-28
    """
    if not source_date:
        return None

    month = source_date.month - 1 + months
    year = source_date.year + month // 12
    month = month % 12 + 1
    day = min(source_date.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)

def update_assigned_fees_for_invoices(invoices):
    
    """
    Given a queryset/list of FeeInvoice, update their assigned fee amounts.
    """
    updated_students = []
    for inv in invoices:
        if inv.assigned_fee:
            inv.assigned_fee.update_final_amount()
            updated_students.append({
                "student_id": inv.assigned_fee.student.id,
                "final_amount": inv.assigned_fee.final_amount
            })
    return updated_students

