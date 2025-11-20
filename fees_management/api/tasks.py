# api/tasks.py

from celery import shared_task
from django.core.mail import send_mail
from django.conf import settings
from django.utils import timezone
from datetime import timedelta
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from .models import *

# ======================================================
# 1️⃣  WebSocket Push Notifications
# ======================================================
@shared_task(bind=True, autoretry_for=(Exception,), retry_kwargs={"max_retries": 3, "countdown": 30})
def push_notification_ws(self, notification_id):
    """
    Send an existing Notification object to the user WebSocket group.
    """
    try:
        notif = Notification.objects.select_related("user").get(id=notification_id)
        channel_layer = get_channel_layer()
        group_name = f"user_{notif.user.id}"  # each student/parent has a group

        async_to_sync(channel_layer.group_send)(
            group_name,
            {
                "type": "send_notification",
                "notification": {
                    "id": str(notif.id),
                    "type": notif.type,
                    "message": notif.message,
                    "status": notif.status,
                    "created_at": notif.created_at.isoformat(),
                },
            },
        )
        return True
    except Notification.DoesNotExist:
        return False


# ======================================================
# 2️⃣  Payment Status Notification (Email + WebSocket)
# ======================================================
@shared_task(bind=True, autoretry_for=(Exception,), retry_kwargs={"max_retries": 3, "countdown": 30})
def send_payment_notification(self, payment_id=None):
    """
    Notify student/parent when a payment succeeds, fails, or changes status.
    """
    if not payment_id:
        return False

    try:
        payment = (
            Payment.objects
            .select_related("invoice", "invoice__assigned_fee",
                            "invoice__assigned_fee__student",
                            "invoice__assigned_fee__student__user")
            .get(id=payment_id)
        )
        invoice = payment.invoice
        user = invoice.assigned_fee.student.user

        # WebSocket notification
        channel_layer = get_channel_layer()
        async_to_sync(channel_layer.group_send)(
            f"user_{user.id}",
            {
                "type": "send_notification",
                "notification": {
                    "id": str(payment.id),
                    "type": "payment_status",
                    "status": payment.status,
                    "amount": str(payment.amount),
                    "invoice_no": invoice.invoice_no,
                },
            },
        )

        # Email notification
        send_mail(
            subject=f"Payment {payment.status.title()} for Invoice {invoice.invoice_no}",
            message=(
                f"Hello {user.username},\n\n"
                f"Your payment is '{payment.status}' for invoice {invoice.invoice_no} "
                f"of amount ₹{payment.amount}.\n\n"
                f"Thank you."
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=False,
        )
        return True

    except Payment.DoesNotExist:
        return False


# ======================================================
# 3️⃣  Automatic Unpaid Invoice Reminders
# ======================================================
def _ws(user_id, payload):
    layer = get_channel_layer()
    async_to_sync(layer.group_send)(f"user_{user_id}", {"type": "send_notification", "notification": payload})

@shared_task(bind=True, autoretry_for=(Exception,), retry_kwargs={"max_retries": 3, "countdown": 60})
def send_unpaid_invoice_reminders(self, *args, **kwargs):
    """
    Celery task to send reminders dynamically based on FeeStructure term type.
    - Monthly → remind every 30 days
    - Quarterly → every 90 days
    - Semesterly → every 180 days
    - Yearly → every 365 days
    """
    today = timezone.now().date()

    pending_invoices = (
        FeeInvoice.objects
        .select_related("assigned_fee__structure", "assigned_fee__student__user")
        .filter(status="pending")
    )

    for invoice in pending_invoices:
        structure = invoice.assigned_fee.structure
        user = invoice.assigned_fee.student.user
        period = structure.term_type.lower()

        # Determine next reminder interval
        interval_days = {
            "monthly": 30,
            "quarterly": 90,
            "semester": 180,
            "annual": 365
        }.get(period, 30)

        # Calculate next due date if not set
        if not invoice.due_date:
            invoice.due_date = invoice.assigned_fee.due_date or (today + timedelta(days=interval_days))
            invoice.save()

        # Send reminder only if within 5 days of due date
        if 0 <= (invoice.due_date - today).days <= 5:
            due_text = invoice.due_date.strftime("%d-%b-%Y")

            # WebSocket notification
            channel_layer = get_channel_layer()
            async_to_sync(channel_layer.group_send)(
                f"user_{user.id}",
                {
                    "type": "send_notification",
                    "notification": {
                        "type": "fee_due",
                        "message": f"Your {period} fee of ₹{invoice.total_amount} is due on {due_text}.",
                        "invoice_no": invoice.invoice_no,
                        "status": "pending"
                    }
                },
            )

            # Email reminder
            send_mail(
                subject=f"{structure.name} ({period.title()}) Fee Reminder",
                message=(
                    f"Dear {user.username},\n\n"
                    f"Your {period} fee of ₹{invoice.total_amount} is due on {due_text}.\n"
                    f"Please complete your payment at the earliest.\n\nThank you."
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[user.email],
                fail_silently=False,
            )

    return True

# ======================================================
# 4️⃣  Payment Link Email (Razorpay or fallback)
# ======================================================
@shared_task(bind=True, autoretry_for=(Exception,), retry_kwargs={"max_retries": 3, "countdown": 30})
def send_payment_link(self, payment_id, base_url=None):
    """
    Email the Razorpay or fallback payment link to the student.
    """
    payment = (
        Payment.objects
        .select_related("invoice", "invoice__assigned_fee", "invoice__assigned_fee__student", "invoice__assigned_fee__student__user")
        .get(id=payment_id)
    )
    invoice = payment.invoice
    student_user = invoice.assigned_fee.student.user

    # Prefer Razorpay link
    if getattr(payment, "razorpay_order_id", None):
        payment_url = f"https://checkout.razorpay.com/v1/checkout.js?order_id={payment.razorpay_order_id}"
    else:
        if base_url:
            payment_url = f"{base_url.rstrip('/')}/pay/{payment.id}"
        else:
            payment_url = f"{getattr(settings, 'FRONTEND_BASE_URL', 'http://127.0.0.1:8000').rstrip('/')}/pay/{payment.id}"

    subject = f"Payment link for Invoice {invoice.invoice_no}"
    message = (
        f"Hello {student_user.username},\n\n"
        f"You have a pending invoice ({invoice.invoice_no}) for ₹{payment.amount}.\n\n"
        f"Complete your payment using this link:\n{payment_url}\n\n"
        f"Payment ID: {payment.id}\n"
        f"Invoice Number: {invoice.invoice_no}\n"
        f"Amount: ₹{payment.amount}\n"
    )

    send_mail(subject, message, settings.DEFAULT_FROM_EMAIL, [student_user.email], fail_silently=False)
    return True

@shared_task
def send_bulk_payment_links(class_name, term_type=None):
    """
    Send payment links for all pending invoices in a class.
    Optionally filter by term_type: monthly | quarterly | semester | annual
    """
    students = Student.objects.filter(class_name__iexact=class_name)
    if not students.exists():
        return f"No students found in class {class_name}"

    count = 0
    for student in students:
        invoices = FeeInvoice.objects.filter(
            assigned_fee__student=student,
            status="pending",
        )
        if term_type:
            invoices = invoices.filter(
                assigned_fee__structure__term_type__iexact=term_type
            )

        # Local import to avoid top-level circular import if needed
        from .tasks import send_payment_link  # if send_payment_link is also in tasks.py it's fine
        for invoice in invoices:
            send_payment_link.delay(str(invoice.id))
            count += 1

    return f"Payment links sent for {count} invoices in class {class_name}" + (f" ({term_type})" if term_type else "")

@shared_task
def send_bulk_payment_links_for_all_classes(term_type=None):
    """
    Enqueue 'send_bulk_payment_links' per distinct class.
    """
    class_names = (
        Student.objects
        .exclude(class_name__isnull=True)
        .exclude(class_name__exact="")
        .values_list("class_name", flat=True)
        .distinct()
    )

    total_enqueued = 0
    for cn in class_names:
        # Call sibling task directly (same module)
        send_bulk_payment_links.delay(cn, term_type)
        total_enqueued += 1

    return f"Enqueued bulk payment links for {total_enqueued} class(es)" + (f" [{term_type}]" if term_type else "")
