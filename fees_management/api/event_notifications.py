# api/views.py
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from datetime import date
from .utils import _add_months

from django.shortcuts import get_object_or_404
from .models import *
from .serializers import *
from .response import custom_response
from .permissions import *
from .tasks import *
from rest_framework import status
from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync
from datetime import timedelta,datetime
from django.db.models import Sum
import json,razorpay
from drf_yasg import openapi
from django.db import transaction
from django.utils import timezone


# or any custom permission

class EventAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminOrAccountant]

    # ---------------- GET ----------------
    @swagger_auto_schema(responses={200: EventSerializer(many=True)})
    def get(self, request):
        events = Event.objects.all()
        serializer = EventSerializer(events, many=True)
        return custom_response("Events retrieved", serializer.data, request=request)

    # ---------------- POST ----------------
    @swagger_auto_schema(request_body=EventSerializer, responses={201: EventSerializer})
    def post(self, request):
        serializer = EventSerializer(data=request.data)
        if serializer.is_valid():
            event = serializer.save()
            return custom_response("Event created", EventSerializer(event).data, status_code=201, request=request)
        return custom_response("Validation error", serializer.errors, status_code=400, request=request)

    # ---------------- PATCH ----------------
    @swagger_auto_schema(
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                "name": openapi.Schema(type=openapi.TYPE_STRING),
                "description": openapi.Schema(type=openapi.TYPE_STRING),
                "fee_amount": openapi.Schema(type=openapi.TYPE_NUMBER),
                "due_date": openapi.Schema(type=openapi.TYPE_STRING, format=openapi.FORMAT_DATE)
            }
        ),
        responses={200: EventSerializer}
    )
    def patch(self, request, pk):
        event = get_object_or_404(Event, pk=pk)
        serializer = EventSerializer(event, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return custom_response("Event updated", serializer.data, request=request)
        return custom_response("Validation error", serializer.errors, status_code=400, request=request)

    # ---------------- DELETE ----------------
    @swagger_auto_schema(responses={200: "Deleted successfully"})
    def delete(self, request, pk):
        event = get_object_or_404(Event, pk=pk)
        event.delete()
        return custom_response("Event deleted", request=request)
    
ALLOWED_NOTIFICATION_TYPES = ["fee_due", "event_fee", "reminder", "payment_success"]

class NotificationAPIView(APIView):
    permission_classes = [IsAuthenticatedCustom,IsAdminOrAccountantorTeacher]

    # ---------------- GET ----------------
    @swagger_auto_schema(
        operation_summary="Get notifications",
        operation_description="Fetch all notifications for the logged-in user.",
        responses={200: NotificationSerializer(many=True)}
    )
    def get(self, request):
        notifications = Notification.objects.filter(user=request.user).order_by("-created_at")
        serializer = NotificationSerializer(notifications, many=True)
        return custom_response("Notifications fetched", serializer.data, request=request)

    # ---------------- POST ----------------
    @swagger_auto_schema(
        operation_summary="Create notification(s)",
        operation_description=(
            "Create notifications for a user, an institution, or a class.\n\n"
            "Allowed notification types: `{}`".format(ALLOWED_NOTIFICATION_TYPES)
        ),
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["type", "message"],
            properties={
                "type": openapi.Schema(type=openapi.TYPE_STRING, description="Notification type"),
                "message": openapi.Schema(type=openapi.TYPE_STRING, description="Message text"),
                "scope": openapi.Schema(type=openapi.TYPE_STRING, enum=["user", "institution", "class"], description="Target scope"),
                "class_name": openapi.Schema(type=openapi.TYPE_STRING, description="Required if scope=class"),
            },
        ),
        responses={201: NotificationSerializer(many=True)}
    )
    def post(self, request):
        notif_type = request.data.get("type")
        message = request.data.get("message")
        scope = request.data.get("scope", "user")
        class_name = request.data.get("class_name")

        if notif_type not in ALLOWED_NOTIFICATION_TYPES:
            return custom_response(
                "Invalid notification type",
                error={"type": f"Allowed types: {ALLOWED_NOTIFICATION_TYPES}"},
                status_code=400,
                request=request
            )

        users = []
        if scope == "institution":
            users = [s.user for s in Student.objects.filter(institution=request.user.institution)]
        elif scope == "class":
            if not class_name:
                return custom_response(
                    "class_name required for scope=class",
                    error={"class_name": "missing"},
                    status_code=400,
                    request=request
                )
            users = [s.user for s in Student.objects.filter(institution=request.user.institution, class_name=class_name)]
        else:
            users = [request.user]

        created_notifications = []
        channel_layer = get_channel_layer()
        for user in users:
            n = Notification.objects.create(user=user, type=notif_type, message=message)
            created_notifications.append(n)
            async_to_sync(channel_layer.group_send)(
                f"user_{user.id}",
                {"type": "send_notification", "message": NotificationSerializer(n).data}
            )

        return custom_response(
            "Notifications created",
            data=NotificationSerializer(created_notifications, many=True).data,
            status_code=201,
            request=request
        )

    # ---------------- PATCH ----------------
    @swagger_auto_schema(
        operation_summary="Update a notification",
        operation_description="Update a specific notification (partial update).",
        request_body=NotificationSerializer,
        manual_parameters=[
            openapi.Parameter("pk", openapi.IN_PATH, description="Notification ID", type=openapi.TYPE_INTEGER),
        ],
        responses={200: NotificationSerializer()}
    )
    def patch(self, request, pk=None):
        notif = get_object_or_404(Notification, pk=pk, user=request.user)
        serializer = NotificationSerializer(notif, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            async_to_sync(get_channel_layer().group_send)(
                f"user_{request.user.id}",
                {"type": "send_notification", "message": serializer.data}
            )
            return custom_response("Notification updated", data=serializer.data, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    # ---------------- DELETE ----------------
    @swagger_auto_schema(
        operation_summary="Delete a notification",
        operation_description="Delete a specific notification.",
        manual_parameters=[
            openapi.Parameter("pk", openapi.IN_PATH, description="Notification ID", type=openapi.TYPE_INTEGER),
        ],
        responses={200: "Notification deleted"}
    )
    def delete(self, request, pk=None):
        notif = get_object_or_404(Notification, pk=pk, user=request.user)
        notif_id = notif.id
        notif.delete()
        async_to_sync(get_channel_layer().group_send)(
            f"user_{request.user.id}",
            {"type": "send_notification", "message": {"deleted_id": str(notif_id)}}
        )
        return custom_response("Notification deleted", request=request)
    
class PaymentAPIView(APIView):
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        operation_summary="Create payment link for single/multiple invoices or custom payment",
        operation_description=(
            "Generates a Razorpay order for:\n"
            "- One invoice (old flow)\n"
            "- Multiple invoices (multi-month/quarter/year)\n"
            "- Custom payment (advance)\n\n"
            "Use `invoice_ids` (list) for multiple invoices, or `custom_amount` for custom payments."
        ),
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                "student_id": openapi.Schema(type=openapi.TYPE_STRING),
                "invoice_ids": openapi.Schema(type=openapi.TYPE_ARRAY, items=openapi.Items(type=openapi.TYPE_STRING)),
                "custom_amount": openapi.Schema(type=openapi.TYPE_NUMBER),
            },
        ),
    )
    def post(self, request):
        try:
            student_id = request.data.get("student_id")
            invoice_ids = request.data.get("invoice_ids", [])
            custom_amount = request.data.get("custom_amount")

            if not student_id:
                return custom_response("student_id is required", status_code=400, success=False)

            student = get_object_or_404(Student, id=student_id)

            # Determine payment type
            if custom_amount:
                total_amount = float(custom_amount)
                description = "Custom/Advance Payment"
                invoices = []
            else:
                invoices = FeeInvoice.objects.filter(id__in=invoice_ids, assigned_fee__student=student)
                if not invoices.exists():
                    return custom_response("No valid invoices found", status_code=404, success=False)
                total_amount = sum(inv.calculate_total() for inv in invoices)
                description = f"Payment for {len(invoices)} invoice(s)"

            amount_paise = int(total_amount * 100)

            client = razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))
            order = client.order.create({"amount": amount_paise, "currency": "INR", "payment_capture": 1})

            payment = Payment.objects.create(
                student=student,
                invoice=invoices.first() if invoices else None,
                amount=total_amount,
                razorpay_order_id=order["id"],
                status="pending",
                gateway="razorpay"
            )

            if len(invoices) > 1:
                payment.raw_response["linked_invoices"] = [str(inv.id) for inv in invoices]
                payment.save()

            payment_link = f"https://checkout.razorpay.com/v1/checkout.js?order_id={order['id']}"

            # Email notification
            try:
                subject = "Fee Payment Link"
                message = (
                    f"Dear {student.user.username},\n\n"
                    f"{description}\n"
                    f"Total Amount: ₹{total_amount}\n\n"
                    f"Pay here: {payment_link}\n\n"
                    f"Thank you."
                )
                send_mail(subject, message, settings.DEFAULT_FROM_EMAIL, [student.user.email], fail_silently=False)
            except Exception as e:
                print("Email sending failed:", e)

            return custom_response(
                message="Payment link created successfully",
                data={
                    "order_id": order["id"],
                    "amount": total_amount,
                    "currency": "INR",
                    "payment_link": payment_link,
                    "payment_type": "custom" if custom_amount else "invoice_based",
                },
                status_code=status.HTTP_201_CREATED,
            )

        except Exception as e:
            return custom_response(str(e), status_code=500, success=False)

    def get(self, request):
        try:
            student_id = request.query_params.get("student_id")
            if student_id:
                payments = Payment.objects.filter(student_id=student_id)
            else:
                payments = Payment.objects.all()

            data = [
                {
                    "id": p.id,
                    "student_id": p.student_id,
                    "invoice_id": str(p.invoice.id) if p.invoice else None,
                    "invoice_no": p.invoice.invoice_no if p.invoice else None,
                    "amount": p.amount,
                    "status": p.status,
                    "razorpay_order_id": p.razorpay_order_id,
                    "created_at": p.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                }
                for p in payments
            ]
            return custom_response("Payments retrieved successfully", data, status_code=200)
        except Exception as e:
            return custom_response(message=f"Error: {str(e)}", status_code=500)

    # =========================================================
    # ✅ Update payment status manually (admin use)
    # =========================================================
    @swagger_auto_schema(
        operation_summary="Update payment status",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["id", "status"],
            properties={
                "id": openapi.Schema(type=openapi.TYPE_STRING, description="Payment UUID"),
                "status": openapi.Schema(type=openapi.TYPE_STRING, description="New status (e.g., 'paid', 'pending')"),
            },
        ),
        responses={
            200: openapi.Response(description="Payment status updated"),
            400: "Missing ID",
            500: "Internal server error",
        }
    )
    def patch(self, request):
        try:
            payment_id = request.data.get("id")
            if not payment_id:
                return custom_response(message="Payment ID is required", status_code=400)

            payment = get_object_or_404(Payment, id=payment_id)
            status_value = request.data.get("status")

            if status_value:
                payment.status = status_value
                payment.save()

            return custom_response("Payment updated successfully", {
                "id": payment.id,
                "status": payment.status,
                "amount": payment.amount
            }, status_code=200)

        except Exception as e:
            return custom_response(message=f"Error: {str(e)}", status_code=500)

    # =========================================================
    # ✅ Delete payment record (admin/system cleanup)
    # =========================================================
    @swagger_auto_schema(
        operation_summary="Delete a payment record",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["id"],
            properties={
                "id": openapi.Schema(type=openapi.TYPE_STRING, description="Payment UUID to delete"),
            },
        ),
        responses={
            200: openapi.Response(description="Payment deleted successfully"),
            400: "Missing ID",
            403: "Cannot delete paid payment",
            500: "Internal server error",
        }
    )
    def delete(self, request):
        try:
            payment_id = request.data.get("id")
            if not payment_id:
                return custom_response(message="Payment ID is required", status_code=400)

            payment = get_object_or_404(Payment, id=payment_id)
            if payment.status == "paid":
                return custom_response("Paid payments cannot be deleted.", status_code=403)

            payment.delete()
            return custom_response("Payment deleted successfully.", status_code=200)
        except Exception as e:
            return custom_response(message=f"Error: {str(e)}", status_code=500)

class ProfitLossAPIView(APIView):
    permission_classes = [IsAuthenticated]

    # ---------------- GET ----------------
    @swagger_auto_schema(
        manual_parameters=[
            openapi.Parameter(
                "institution_id", openapi.IN_QUERY, type=openapi.TYPE_STRING,
                description="Filter by Institution UUID"
            ),
            openapi.Parameter(
                "start_date", openapi.IN_QUERY, type=openapi.TYPE_STRING,
                description="Start date in YYYY-MM-DD format"
            ),
            openapi.Parameter(
                "end_date", openapi.IN_QUERY, type=openapi.TYPE_STRING,
                description="End date in YYYY-MM-DD format"
            ),
        ],
        responses={200: ProfitLossSerializer(many=True)}
    )
    def get(self, request):
        institution_id = request.query_params.get("institution_id")
        start_date = request.query_params.get("start_date")
        end_date = request.query_params.get("end_date")

        pl_records = ProfitLoss.objects.all().order_by("-created_at")

        if institution_id:
            pl_records = pl_records.filter(institution__id=institution_id)
        if start_date:
            pl_records = pl_records.filter(start_date__gte=start_date)
        if end_date:
            pl_records = pl_records.filter(end_date__lte=end_date)

        serializer = ProfitLossSerializer(pl_records, many=True)
        return custom_response("Profit & Loss records retrieved", data=serializer.data, request=request)

    # ---------------- POST ----------------
    @swagger_auto_schema(
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=[],
            properties={
                "institution_id": openapi.Schema(type=openapi.TYPE_STRING),
                "start_date": openapi.Schema(type=openapi.TYPE_STRING),
                "end_date": openapi.Schema(type=openapi.TYPE_STRING),
            }
        ),
        responses={201: ProfitLossSerializer}
    )
    def post(self, request):
        institution_id = request.data.get("institution_id")
        start_date = request.data.get("start_date")
        end_date = request.data.get("end_date")

        # Defaults to today if dates not provided
        start_date_obj = datetime.strptime(start_date, "%Y-%m-%d").date() if start_date else timezone.now().date()
        end_date_obj = datetime.strptime(end_date, "%Y-%m-%d").date() if end_date else timezone.now().date()

        # Filter payments and expenses
        payments = Payment.objects.filter(status="success", created_at__date__gte=start_date_obj, created_at__date__lte=end_date_obj)
        expenses = Expense.objects.filter(date__gte=start_date_obj, date__lte=end_date_obj)

        if institution_id:
            payments = payments.filter(invoice__assigned_fee__student__institution__id=institution_id)
            expenses = expenses.filter(institution__id=institution_id)
            institution = Institution.objects.get(id=institution_id)
        else:
            institution = None

        total_income = payments.aggregate(total=Sum("amount"))["total"] or 0
        total_expenses = expenses.aggregate(total=Sum("amount"))["total"] or 0
        net_profit = total_income - total_expenses

        pl_record = ProfitLoss.objects.create(
            institution=institution,
            start_date=start_date_obj,
            end_date=end_date_obj,
            total_income=total_income,
            total_expenses=total_expenses,
            net_profit=net_profit
        )

        serializer = ProfitLossSerializer(pl_record)
        return custom_response("Profit & Loss calculated and stored", data=serializer.data, status_code=201, request=request)

    # ---------------- PATCH ----------------
    @swagger_auto_schema(request_body=ProfitLossSerializer, responses={200: ProfitLossSerializer})
    def patch(self, request, pk=None):
        pl_record = ProfitLoss.objects.filter(id=pk).first()
        if not pl_record:
            return custom_response("Profit & Loss record not found", status_code=404, request=request)

        serializer = ProfitLossSerializer(pl_record, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return custom_response("Profit & Loss record updated", data=serializer.data, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    # ---------------- DELETE ----------------
    @swagger_auto_schema(responses={200: "Profit & Loss record deleted"})
    def delete(self, request, pk=None):
        pl_record = ProfitLoss.objects.filter(id=pk).first()
        if not pl_record:
            return custom_response("Profit & Loss record not found", status_code=404, request=request)
        pl_record.delete()
        return custom_response("Profit & Loss record deleted", request=request)
    
class RazorpayWebhookView(APIView):
    """
    Handles Razorpay payment success/failure webhooks.
    Auto-updates payment, invoice, and student balance.
    """

    def post(self, request):
        try:
            payload = request.body
            data = json.loads(payload.decode("utf-8"))
            event = data.get("event")

            if event not in ["payment.captured", "payment.failed"]:
                return custom_response({"message": "Event ignored"}, status=status.HTTP_200_OK)

            payment_data = data.get("payload", {}).get("payment", {}).get("entity", {})
            razorpay_order_id = payment_data.get("order_id")
            amount = payment_data.get("amount", 0) / 100  # Convert paise → INR
            status_str = "success" if event == "payment.captured" else "failed"

            # Fetch payment record
            payment = Payment.objects.filter(razorpay_order_id=razorpay_order_id).first()
            if not payment:
                return custom_response({"message": "Payment not found"}, status=status.HTTP_404_NOT_FOUND)

            # Update payment
            payment.status = status_str
            payment.raw_response = payment_data
            payment.save()

            invoice = payment.invoice
            student = invoice.assigned_fee.student

            # ✅ Update invoice status
            if status_str == "success":
                invoice.status = "paid"
                invoice.paid_at = timezone.now()
                invoice.save()

                # ✅ Update balance
                balance, _ = PaymentBalance.objects.get_or_create(student=student)
                balance.total_paid += amount
                assigned_fees = student.assigned_fees.all()
                balance.total_assigned = sum(af.base_amount for af in assigned_fees)
                balance.update_balance()

                # ✅ WebSocket notification
                channel_layer = get_channel_layer()
                async_to_sync(channel_layer.group_send)(
                    f"user_{student.user.id}",
                    {
                        "type": "send_notification",
                        "notification": {
                            "type": "payment_success",
                            "message": f"Payment of ₹{amount} received for invoice {invoice.invoice_no}.",
                            "invoice_no": invoice.invoice_no,
                            "status": "paid",
                        },
                    },
                )

                # ✅ Email confirmation
                send_mail(
                    subject="Payment Successful",
                    message=(
                        f"Dear {student.user.username},\n\n"
                        f"We have received your payment of ₹{amount} "
                        f"for invoice {invoice.invoice_no}. Thank you!"
                    ),
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[student.user.email],
                    fail_silently=False,
                )

            return custom_response({"message": f"Payment {status_str} processed successfully"}, status=status.HTTP_200_OK)

        except Exception as e:
            return custom_response({"message": f"Error: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
