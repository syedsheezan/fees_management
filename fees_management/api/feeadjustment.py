# api/views.py
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from drf_yasg.utils import swagger_auto_schema
from django.shortcuts import get_object_or_404
from .models import *
from .serializers import *
from .permissions import *
from .response import custom_response
from .utils import update_assigned_fees_for_invoices
from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync


class FeeAdjustmentAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminOrAccountant]

    # ---------------- GET ----------------
    @swagger_auto_schema(responses={200: FeeAdjustmentSerializer(many=True)})
    def get(self, request):
        adjustments = FeeAdjustment.objects.all()
        serializer = FeeAdjustmentSerializer(adjustments, many=True)
        return custom_response("Fee adjustments retrieved", serializer.data, request=request)

    # ---------------- POST ----------------
    @swagger_auto_schema(request_body=FeeAdjustmentSerializer, responses={201: FeeAdjustmentSerializer})
    def post(self, request):
        serializer = FeeAdjustmentSerializer(data=request.data)
        if serializer.is_valid():
            # Always create adjustment as pending
            adj = serializer.save(status="pending")

            # ✅ Fetch related student user from AssignedFee relation
            assigned_fee = adj.assigned_fee
            student_user = assigned_fee.student.user

            # ✅ WebSocket notification
            channel_layer = get_channel_layer()
            async_to_sync(channel_layer.group_send)(
                f"user_{student_user.id}",
                {
                    "type": "send_notification",
                    "notification": {
                        "type": "fee_adjustment",
                        "message": f"A fee adjustment of ₹{adj.amount} has been created and is pending approval.",
                        "status": adj.status,
                    },
                },
            )

            return custom_response(
                "Fee adjustment created successfully",
                FeeAdjustmentSerializer(adj).data,
                status_code=201,
                request=request
            )
        return custom_response("Validation error", serializer.errors, status_code=400, request=request)

    # ---------------- PATCH ----------------
    @swagger_auto_schema(request_body=FeeAdjustmentSerializer, responses={200: FeeAdjustmentSerializer})
    def patch(self, request, pk):
        adj = get_object_or_404(FeeAdjustment, pk=pk)
        serializer = FeeAdjustmentSerializer(adj, data=request.data, partial=True)

        if serializer.is_valid():
            prev_status = adj.status
            adj = serializer.save()

            # ✅ Recalculate all invoices if approved
            if prev_status != "approved" and adj.status == "approved":
                invoices = adj.assigned_fee.invoices.all()
                for invoice in invoices:
                    invoice.calculate_total()

                # ✅ Notify student on approval
                student_user = adj.assigned_fee.student.user
                channel_layer = get_channel_layer()
                async_to_sync(channel_layer.group_send)(
                    f"user_{student_user.id}",
                    {
                        "type": "send_notification",
                        "notification": {
                            "type": "fee_adjustment_approved",
                            "message": f"Your fee adjustment (₹{adj.amount}) has been approved by admin.",
                            "status": adj.status,
                        },
                    },
                )

            return custom_response("Fee adjustment updated", FeeAdjustmentSerializer(adj).data, request=request)

        return custom_response("Validation error", serializer.errors, status_code=400, request=request)

    # ---------------- DELETE ----------------
    @swagger_auto_schema(responses={200: "Deleted successfully"})
    def delete(self, request, pk):
        adj = get_object_or_404(FeeAdjustment, pk=pk)
        adj.delete()
        return custom_response("Fee adjustment deleted", request=request)