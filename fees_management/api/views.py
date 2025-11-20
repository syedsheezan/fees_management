from django.shortcuts import render
from django.db import transaction
from google.oauth2 import id_token
from google.auth.transport import requests
from rest_framework.exceptions import NotFound, ValidationError
from drf_yasg.utils import swagger_auto_schema
from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework import viewsets
from rest_framework_simplejwt.views import TokenObtainPairView
from .serializers import CustomTokenObtainPairSerializer
from rest_framework.views import APIView
from rest_framework.response import Response
from django.shortcuts import get_object_or_404
from rest_framework import status
from datetime import datetime
from .permissions import *
from .models import *
from .serializers import *
from .response import custom_response
from .email_utils import send_student_welcome_email
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode
from django.utils.encoding import smart_str, smart_bytes,force_bytes
from django.core.mail import send_mail
from django.urls import reverse
import secrets,string
from django.contrib.auth import get_user_model
from django.conf import settings
from . import tasks

class CustomTokenObtainPairView(TokenObtainPairView):
    serializer_class = CustomTokenObtainPairSerializer
    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)

        try:
            serializer.is_valid(raise_exception=True)
        except TokenError as e:
            raise InvalidToken(e.args[0])

        return custom_response(
            message="Login successful, tokens generated",
            data=serializer.validated_data,
            status_code=200,
            request=request
        )
     
class GoogleAuthAPIView(APIView):
    """
    POST { "token": "<google id token>" }

    Verifies Google token, fetches or creates user, and returns JWT pair.
    """

    def post(self, request):
        token = request.data.get("token")
        if not token:
            return Response({"detail": "Missing Google ID token"}, status=status.HTTP_400_BAD_REQUEST)

        try:
            # ✅ Verify token using Google's library
            idinfo = id_token.verify_oauth2_token(token, requests.Request(), settings.GOOGLE_CLIENT_ID)

            # Extract details
            email = idinfo.get("email")
            name = idinfo.get("name") or email.split("@")[0]

            if not email:
                return Response({"detail": "Google token invalid: no email found"}, status=400)

            # ✅ Get or create user
            user, created = User.objects.get_or_create(
                email=email,
                defaults={
                    "username": name,
                    "is_student": True,  # You can change this default role
                },
            )

            # ✅ Generate JWT tokens
            refresh = RefreshToken.for_user(user)

            return Response({
                "refresh": str(refresh),
                "access": str(refresh.access_token),
                "user": {
                    "id": str(user.id),
                    "email": user.email,
                    "name": user.username,
                    "is_student": user.is_student,
                    "is_teacher": user.is_teacher,
                    "is_accountant": user.is_accountant,
                    "is_admin": user.is_admin,
                },
                "new_user": created
            }, status=status.HTTP_200_OK)

        except ValueError as e:
            # Token is invalid, expired, or wrong audience
            return Response({"detail": f"Invalid Google token: {str(e)}"}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response({"detail": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

# ---------------- User CRUD ----------------
class UserView(APIView):
    permission_classes = [IsAdmin]

    @swagger_auto_schema(
        operation_description="Retrieve all users or a single user by ID",
        responses={200: UserSerializer(many=True)}
    )
    def get(self, request, pk=None):
        if pk:
            user = get_object_or_404(User, pk=pk)
            serializer = UserSerializer(user)
            return custom_response("User retrieved successfully", serializer.data, request=request)
        users = User.objects.all()
        serializer = UserSerializer(users, many=True)
        return custom_response("Users retrieved successfully", serializer.data, request=request)

    @swagger_auto_schema(
        operation_description="Create a new user with a random password (sent to email)",
        request_body=UserSerializer,
        responses={201: UserSerializer, 400: "Validation error"}
    )
    def post(self, request):
        serializer = UserSerializer(data=request.data)
        if serializer.is_valid():
            # Generate random password
            alphabet = string.ascii_letters + string.digits
            random_password = ''.join(secrets.choice(alphabet) for _ in range(10))

            # Save user with generated password
            user = serializer.save()
            user.set_password(random_password)
            user.save()
            
            uidb64 = urlsafe_base64_encode(force_bytes(user.pk))
            token = PasswordResetTokenGenerator().make_token(user)
            reset_link = f"http://127.0.0.1:8000/api/password-reset-confirm/{uidb64}/{token}/"

            # Send password via email
            send_mail(
                subject="Welcome! Your Account Credentials",
                message=(
                    f"Hello {user.email},\n\n"
                    f"Your account has been created.\n"
                    f"Temporary password: {random_password}\n\n"
                    f"You can change it anytime using the password reset link below:\n\n"
                    f"{reset_link}\n\n"
                    f"If you didn’t request this, please ignore this email."
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[user.email],
                fail_silently=False,
            )

            return custom_response("User created successfully. Password has been sent to email.", serializer.data, status_code=201, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(
        operation_description="Update a user (replace all fields)",
        request_body=UserSerializer,
        responses={200: UserSerializer, 400: "Validation error"}
    )
    def put(self, request, pk):
        user = get_object_or_404(User, pk=pk)
        serializer = UserSerializer(user, data=request.data)
        if serializer.is_valid():
            serializer.save()
            return custom_response("User updated successfully", serializer.data, status_code=200, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(
        operation_description="Partial update of a user",
        request_body=UserSerializer,
        responses={200: UserSerializer, 400: "Validation error"}
    )
    def patch(self, request, pk):
        user = get_object_or_404(User, pk=pk)
        serializer = UserSerializer(user, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return custom_response("User patched successfully", serializer.data, status_code=200, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(
        operation_description="Delete a user by ID",
        responses={204: "User deleted successfully"}
    )
    def delete(self, request, pk):
        user = get_object_or_404(User, pk=pk)
        user.delete()
        return custom_response("User deleted successfully", status_code=204, request=request)
# ---------------- Institution CRUD ----------------
class InstitutionAPIView(APIView):
    permission_classes = [IsAdmin]

    @swagger_auto_schema(
        operation_description="Retrieve all institutions or a single institution by ID",
        responses={200: InstitutionSerializer(many=True)}
    )
    def get(self, request, pk=None):
        if pk:
            obj = get_object_or_404(Institution, pk=pk)
            serializer = InstitutionSerializer(obj)
            return custom_response("Institution retrieved successfully", serializer.data, request=request)
        objs = Institution.objects.all()
        serializer = InstitutionSerializer(objs, many=True)
        return custom_response("Institutions retrieved successfully", serializer.data, request=request)

    @swagger_auto_schema(
        operation_description="Create a new institution",
        request_body=InstitutionSerializer,
        responses={201: InstitutionSerializer, 400: "Validation error"}
    )
    def post(self, request):
        serializer = InstitutionSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return custom_response("Institution created successfully", serializer.data, status_code=201, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(
        operation_description="Update an institution (replace all fields)",
        request_body=InstitutionSerializer,
        responses={200: InstitutionSerializer, 400: "Validation error"}
    )
    def put(self, request, pk):
        obj = get_object_or_404(Institution, pk=pk)
        serializer = InstitutionSerializer(obj, data=request.data)
        if serializer.is_valid():
            serializer.save()
            return custom_response("Institution updated successfully", serializer.data, status_code=200, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(
        operation_description="Partial update of an institution",
        request_body=InstitutionSerializer,
        responses={200: InstitutionSerializer, 400: "Validation error"}
    )
    def patch(self, request, pk):
        obj = get_object_or_404(Institution, pk=pk)
        serializer = InstitutionSerializer(obj, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return custom_response("Institution patched successfully", serializer.data, status_code=200, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(
        operation_description="Delete an institution by ID",
        responses={204: "Institution deleted successfully"}
    )
    def delete(self, request, pk):
        obj = get_object_or_404(Institution, pk=pk)
        obj.delete()
        return custom_response("Institution deleted successfully", status_code=204, request=request)


# ---------------- FeeCategory CRUD ----------------
class FeeCategoryAPIView(APIView):
    permission_classes = [IsAdminOrAccountant]

    @swagger_auto_schema(
        operation_description="Retrieve all fee categories or a single fee category by ID",
        responses={200: FeeCategorySerializer(many=True)}
    )
    def get(self, request, pk=None):
        if pk:
            obj = get_object_or_404(FeeCategory, pk=pk)
            serializer = FeeCategorySerializer(obj)
            return custom_response("Fee category retrieved successfully", serializer.data, request=request)
        objs = FeeCategory.objects.all()
        serializer = FeeCategorySerializer(objs, many=True)
        return custom_response("Fee categories retrieved successfully", serializer.data, request=request)

    @swagger_auto_schema(
        operation_description="Create a new fee category",
        request_body=FeeCategorySerializer,
        responses={201: FeeCategorySerializer, 400: "Validation error"}
    )
    def post(self, request):
        serializer = FeeCategorySerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return custom_response("Fee category created successfully", serializer.data, status_code=201, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(
        operation_description="Update a fee category (replace all fields)",
        request_body=FeeCategorySerializer,
        responses={200: FeeCategorySerializer, 400: "Validation error"}
    )
    def put(self, request, pk):
        obj = get_object_or_404(FeeCategory, pk=pk)
        serializer = FeeCategorySerializer(obj, data=request.data)
        if serializer.is_valid():
            serializer.save()
            return custom_response("Fee category updated successfully", serializer.data, status_code=200, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(
        operation_description="Partial update of a fee category",
        request_body=FeeCategorySerializer,
        responses={200: FeeCategorySerializer, 400: "Validation error"}
    )
    def patch(self, request, pk):
        obj = get_object_or_404(FeeCategory, pk=pk)
        serializer = FeeCategorySerializer(obj, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return custom_response("Fee category patched successfully", serializer.data, status_code=200, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(
        operation_description="Delete a fee category by ID",
        responses={204: "Fee category deleted successfully"}
    )
    def delete(self, request, pk):
        obj = get_object_or_404(FeeCategory, pk=pk)
        obj.delete()
        return custom_response("Fee category deleted successfully", status_code=204, request=request)


# ---------------- FeeStructure CRUD ----------------
class FeeStructureAPIView(APIView):
    permission_classes = [IsAdminOrAccountant]

    @swagger_auto_schema(
        operation_description="Retrieve all fee structures or a single fee structure by ID",
        responses={200: FeeStructureSerializer(many=True)}
    )
    def get(self, request, pk=None):
        if pk:
            obj = get_object_or_404(FeeStructure, pk=pk)
            serializer = FeeStructureSerializer(obj)
            return custom_response("Fee structure retrieved successfully", serializer.data, request=request)
        objs = FeeStructure.objects.all()
        serializer = FeeStructureSerializer(objs, many=True)
        return custom_response("Fee structures retrieved successfully", serializer.data, request=request)

    @swagger_auto_schema(
        operation_description="Create a new fee structure",
        request_body=FeeStructureSerializer,
        responses={201: FeeStructureSerializer, 400: "Validation error"}
    )
    def post(self, request):
        serializer = FeeStructureSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save(created_by=request.user)
            return custom_response("Fee structure created successfully", serializer.data, status_code=201, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(
        operation_description="Update a fee structure (replace all fields)",
        request_body=FeeStructureSerializer,
        responses={200: FeeStructureSerializer, 400: "Validation error"}
    )
    def put(self, request, pk):
        obj = get_object_or_404(FeeStructure, pk=pk)
        serializer = FeeStructureSerializer(obj, data=request.data)
        if serializer.is_valid():
            serializer.save()
            return custom_response("Fee structure updated successfully", serializer.data, status_code=200, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(
        operation_description="Partial update of a fee structure",
        request_body=FeeStructureSerializer,
        responses={200: FeeStructureSerializer, 400: "Validation error"}
    )
    def patch(self, request, pk):
        obj = get_object_or_404(FeeStructure, pk=pk)
        serializer = FeeStructureSerializer(obj, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return custom_response("Fee structure patched successfully", serializer.data, status_code=200, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(
        operation_description="Delete a fee structure by ID",
        responses={204: "Fee structure deleted successfully"}
    )
    def delete(self, request, pk):
        obj = get_object_or_404(FeeStructure, pk=pk)
        obj.delete()
        return custom_response("Fee structure deleted successfully", status_code=204, request=request)


# ---------------- Student CRUD ----------------
class StudentAPIView(APIView):
    permission_classes = [IsAuthenticatedCustom, IsAdminOrStudent]

    @swagger_auto_schema(
        operation_description="Retrieve all students (admin) or own record (student). Optionally retrieve by ID.",
        responses={200: StudentSerializer(many=True)}
    )
    def get(self, request, pk=None):
        if request.user.is_admin:
            qs = Student.objects.all()
        else:
            qs = Student.objects.filter(user=request.user)

        if pk:
            obj = get_object_or_404(qs, pk=pk)
            serializer = StudentSerializer(obj, context={"request": request})
            return custom_response("Student retrieved successfully", serializer.data, request=request)

        serializer = StudentSerializer(qs, many=True, context={"request": request})
        return custom_response("Students retrieved successfully", serializer.data, request=request)

    @swagger_auto_schema(
        operation_description="Create a new student (admin only). Superuser must provide institution, staff auto-assigns.",
        request_body=StudentSerializer,
        responses={201: StudentSerializer, 400: "Validation error", 403: "Not authorized"}
    )
    def post(self, request):
        if not request.user.is_admin:
            return custom_response("Not authorized", status_code=403, request=request)

        serializer = StudentSerializer(data=request.data, context={"request": request})
        if serializer.is_valid():
            serializer.save()  # institution handled inside serializer.create()
            return custom_response("Student created successfully", serializer.data, status_code=201, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(
        operation_description="Update a student (replace all fields).",
        request_body=StudentSerializer,
        responses={200: StudentSerializer, 400: "Validation error"}
    )
    def put(self, request, pk):
        obj = get_object_or_404(Student, pk=pk)
        serializer = StudentSerializer(obj, data=request.data, context={"request": request})
        if serializer.is_valid():
            serializer.save()
            return custom_response("Student updated successfully", serializer.data, status_code=200, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(
        operation_description="Partial update of a student (only given fields).",
        request_body=StudentSerializer,
        responses={200: StudentSerializer, 400: "Validation error"}
    )
    def patch(self, request, pk):
        obj = get_object_or_404(Student, pk=pk)
        serializer = StudentSerializer(obj, data=request.data, partial=True, context={"request": request})
        if serializer.is_valid():
            serializer.save()
            return custom_response("Student patched successfully", serializer.data, status_code=200, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(
        operation_description="Delete a student by ID",
        responses={204: "Student deleted successfully"}
    )
    def delete(self, request, pk):
        obj = get_object_or_404(Student, pk=pk)
        obj.delete()
        return custom_response("Student deleted successfully", status_code=204, request=request)
class RequestPasswordResetEmail(APIView):
    def post(self, request):
        serializer = ResetPasswordEmailRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data['email']
        user = User.objects.get(email=email)
        uidb64 = urlsafe_base64_encode(smart_bytes(user.id))
        token = PasswordResetTokenGenerator().make_token(user)

        reset_link = request.build_absolute_uri(
    reverse("password-reset-confirm", kwargs={"uidb64": uidb64, "token": token})
)

        send_mail(
            "Password Reset Request",
            f"Hello,\nUse the link below to reset your password:\n{reset_link}",
            settings.DEFAULT_FROM_EMAIL,
            [user.email],
            fail_silently=False,
        )

        return Response({"message": "Password reset link sent."}, status=status.HTTP_200_OK)
    
class PasswordTokenCheckAPI(APIView):
    def get(self, request, uidb64, token):
        try:
            uid = smart_str(urlsafe_base64_decode(uidb64))
            user = User.objects.get(pk=uid)

            if not PasswordResetTokenGenerator().check_token(user, token):
                return Response({"error": "Token is invalid or expired"}, status=status.HTTP_400_BAD_REQUEST)

            return Response({"success": True, "uidb64": uidb64, "token": token}, status=status.HTTP_200_OK)

        except Exception:
            return Response({"error": "Invalid request"}, status=status.HTTP_400_BAD_REQUEST)


class SetNewPasswordAPIView(APIView):
    def patch(self, request):
        serializer = SetNewPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response({"message": "Password reset successful"}, status=status.HTTP_200_OK)

# ---------------- FeeLineItem CRUD ----------------
class FeeAmountAPIView(APIView):
    permission_classes = [IsAdminOrAccountant]

    @swagger_auto_schema(
        operation_description="Retrieve all fee line items or a single item by ID",
        responses={200: FeeAmountSerializer(many=True)}
    )
    def get(self, request, pk=None):
        if pk:
            obj = get_object_or_404(FeeAmount, pk=pk)
            serializer = FeeAmountSerializer(obj)
            return custom_response("Fee line item retrieved successfully", serializer.data, request=request)
        objs = FeeAmount.objects.all()
        serializer = FeeAmountSerializer(objs, many=True)
        return custom_response("Fee line items retrieved successfully", serializer.data, request=request)

    @swagger_auto_schema(
        operation_description="Create a new fee line item",
        request_body=FeeAmountSerializer,
        responses={201: FeeAmountSerializer, 400: "Validation error"}
    )
    def post(self, request):
        serializer = FeeAmountSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return custom_response("Fee line item created successfully", serializer.data, status_code=201, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(
        operation_description="Update a fee line item (replace all fields)",
        request_body=FeeAmountSerializer,
        responses={200: FeeAmountSerializer, 400: "Validation error"}
    )
    def put(self, request, pk):
        obj = get_object_or_404(FeeAmount, pk=pk)
        serializer = FeeAmountSerializer(obj, data=request.data)
        if serializer.is_valid():
            serializer.save()
            return custom_response("Fee line item updated successfully", serializer.data, status_code=200, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(
        operation_description="Partial update of a fee line item",
        request_body=FeeAmountSerializer,
        responses={200: FeeAmountSerializer, 400: "Validation error"}
    )
    def patch(self, request, pk):
        obj = get_object_or_404(FeeAmount, pk=pk)
        serializer = FeeAmountSerializer(obj, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return custom_response("Fee line item patched successfully", serializer.data, status_code=200, request=request)
        return custom_response("Validation error", error=serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(
        operation_description="Delete a fee line item by ID",
        responses={204: "Fee line item deleted successfully"}
    )
    def delete(self, request, pk):
        obj = get_object_or_404(FeeAmount, pk=pk)
        obj.delete()
        return custom_response("Fee line item deleted successfully", status_code=204, request=request)


# ---------------- AssignedFee CRUD ----------------
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi


class AssignedFeeAPIView(APIView):
    permission_classes = [IsAdminOrAccountant,IsAuthenticatedCustom]

    @swagger_auto_schema(
        manual_parameters=[
            openapi.Parameter("student_id", openapi.IN_QUERY, description="Filter by student ID", type=openapi.TYPE_STRING),
        ],
        responses={200: AssignedFeeSerializer(many=True)}
    )
    def get(self, request):
        student_id = request.query_params.get("student_id")
        fees = AssignedFee.objects.all()
        if student_id:
            fees = fees.filter(student_id=student_id)
        serializer = AssignedFeeSerializer(fees, many=True)
        return custom_response("Assigned fees retrieved successfully", serializer.data, request=request)

    @swagger_auto_schema(
        request_body=AssignedFeeSerializer,
        responses={201: AssignedFeeSerializer}
    )
    def post(self, request):
        serializer = AssignedFeeSerializer(data=request.data)
        if serializer.is_valid():
            student = get_object_or_404(Student, pk=request.data.get("student"))
            structure = get_object_or_404(FeeStructure, pk=request.data.get("structure"))
            base_amount = sum(line.amount for line in structure.lines.all())
            fee = AssignedFee.objects.create(
                student=student,
                structure=structure,
                base_amount=base_amount,
                due_date=request.data.get("due_date")
            )
            return custom_response("Assigned fee created", AssignedFeeSerializer(fee).data, status_code=201, request=request)
        return custom_response("Validation error", serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(request_body=AssignedFeeSerializer, responses={200: AssignedFeeSerializer})
    def put(self, request, pk):
        fee = get_object_or_404(AssignedFee, pk=pk)
        serializer = AssignedFeeSerializer(fee, data=request.data)
        if serializer.is_valid():
            serializer.save()
            return custom_response("Assigned fee updated", serializer.data, request=request)
        return custom_response("Validation error", serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(request_body=AssignedFeeSerializer, responses={200: AssignedFeeSerializer})
    def patch(self, request, pk):
        fee = get_object_or_404(AssignedFee, pk=pk)
        serializer = AssignedFeeSerializer(fee, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return custom_response("Assigned fee partially updated", serializer.data, request=request)
        return custom_response("Validation error", serializer.errors, status_code=400, request=request)

    @swagger_auto_schema(responses={200: "Deleted successfully"})
    def delete(self, request, pk):
        fee = get_object_or_404(AssignedFee, pk=pk)
        fee.delete()
        return custom_response("Assigned fee deleted successfully", request=request)


# ---------------- FeeInvoice CRUD ----------------
class FeeInvoiceAPIView(APIView):
    permission_classes = [IsAdminOrAccountantorTeacher, IsAuthenticatedCustom]

    @swagger_auto_schema(responses={200: FeeInvoiceSerializer(many=True)})
    def get(self, request):
        invoices = FeeInvoice.objects.all().order_by("-created_at")
        serializer = FeeInvoiceSerializer(invoices, many=True)
        return custom_response("Invoices retrieved successfully", serializer.data, request=request)

    @swagger_auto_schema(request_body=FeeInvoiceCreateSerializer, responses={201: FeeInvoiceSerializer})
    def post(self, request):
        serializer = FeeInvoiceCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        assigned_fee = get_object_or_404(AssignedFee, pk=serializer.validated_data["assigned_fee"])
        user = request.user

        invoice_no = f"INV-{assigned_fee.id.hex[:6]}-{FeeInvoice.objects.count() + 1}"

        # ✅ Admin-created invoice → auto-approved
        if user.is_superuser or user.is_staff:
            invoice = FeeInvoice.objects.create(
                assigned_fee=assigned_fee,
                invoice_no=invoice_no,
                status="pending",
                approved=True,
                approved_by=user,
                created_by=user,
                due_date=getattr(assigned_fee, "due_date", None)
            )
            invoice.calculate_total()
            message = "Invoice created and auto-approved by Admin."
            student_user = invoice.assigned_fee.student.user
            channel_layer = get_channel_layer()
            async_to_sync(channel_layer.group_send)(
    f"user_{student_user.id}",
    {
        "type": "send_notification",
        "notification": {
            "type": "invoice_status",
            "message": f"Your invoice #{invoice.invoice_no} has been approved and is ready for payment.",
            "status": "approved"
        }
    }
)

        # ⚠️ Accountant-created invoice → pending approval
        else:
            invoice = FeeInvoice.objects.create(
                assigned_fee=assigned_fee,
                invoice_no=invoice_no,
                status="pending",
                approved=False,
                created_by=user,
            )
            invoice.calculate_total()
            message = "Invoice created and sent for Admin approval."

            # Optional: track the request for admin audit
            FeeRequest.objects.create(
                student=assigned_fee.student,
                amount=invoice.total_amount,
                reason="Invoice request",
                requested_by=user,
                approved=invoice.approved
            )

        return custom_response(message, FeeInvoiceSerializer(invoice).data, status_code=201, request=request)

    @swagger_auto_schema(
        manual_parameters=[
            openapi.Parameter(
                "pk",
                openapi.IN_PATH,
                description="Invoice UUID to delete",
                type=openapi.TYPE_STRING
            )
        ],
        responses={200: "Deleted successfully"}
    )
    def delete(self, request, pk):
        invoice = get_object_or_404(FeeInvoice, pk=pk)
        user = request.user

        # ✅ Allow delete only for Admins or the Accountant who created it
        if user.is_superuser or user.is_staff:
            if invoice.created_by != user:
                return custom_response("You can only delete invoices you created.", success=False, status_code=403)
            if invoice.approved:
                return custom_response("Approved invoices cannot be deleted.", success=False, status_code=403)

        # ❌ Prevent deleting paid invoices
        if invoice.status == "paid":
            return custom_response("Paid invoices cannot be deleted.", success=False, status_code=403)

        invoice.delete()
        return custom_response(f"Invoice {invoice.invoice_no} deleted successfully.", status_code=200, request=request)

class FeeInvoiceApprovalAPIView(APIView):
    permission_classes = [IsAuthenticatedCustom, IsAdmin]

    @swagger_auto_schema(
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                "approve": openapi.Schema(type=openapi.TYPE_BOOLEAN, description="True to approve, False to reject")
            },
            required=["approve"]
        ),
        responses={200: FeeInvoiceSerializer}
    )
    def patch(self, request, pk):
        invoice = get_object_or_404(FeeInvoice, pk=pk)
        approve = request.data.get("approve", True)

        if approve:
            invoice.approved = True
            invoice.approved_by = request.user
            invoice.calculate_total()  # ✅ ensures latest adjustments applied
            invoice.save()
            msg = "Invoice approved successfully and recalculated."
        else:
            invoice.approved = False
            invoice.approved_by = None
            invoice.save()
            msg = "Invoice rejected by Admin."

        return custom_response(msg, FeeInvoiceSerializer(invoice).data, request=request)

    @swagger_auto_schema(
        manual_parameters=[
            openapi.Parameter(
                "pk",
                openapi.IN_PATH,
                description="Invoice UUID to delete",
                type=openapi.TYPE_STRING
            )
        ],
        responses={200: "Deleted successfully"}
    )
    def delete(self, request, pk):
        invoice = get_object_or_404(FeeInvoice, pk=pk)

        if invoice.status == "paid":
            return custom_response("Cannot delete paid invoices.", success=False, status_code=403)
        invoice.delete()
        return custom_response(f"Invoice {invoice.invoice_no} deleted by Admin.", status_code=200, request=request)

class ExpenseAPIView(APIView):
    permission_classes = [IsAuthenticatedCustom, IsAdminOrAccountant]

    # ---------------- GET all ----------------
    @swagger_auto_schema(responses={200: ExpenseSerializer(many=True)})
    def get(self, request):
        expenses = Expense.objects.all()
        serializer = ExpenseSerializer(expenses, many=True)
        return custom_response("Expenses retrieved", serializer.data, request=request)

    # ---------------- POST create ----------------
    @swagger_auto_schema(request_body=ExpenseSerializer, responses={201: ExpenseSerializer})
    def post(self, request):
        serializer = ExpenseSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save(created_by=request.user)
            return custom_response("Expense created", serializer.data, status_code=201, request=request)
        return custom_response("Validation error", serializer.errors, status_code=400, request=request)


    @swagger_auto_schema(request_body=ExpenseSerializer, responses={200: ExpenseSerializer})
    def patch(self, request, pk):
        expense = get_object_or_404(Expense, pk=pk)
        serializer = ExpenseSerializer(expense, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return custom_response("Expense updated", serializer.data, request=request)
        return custom_response("Validation error", serializer.errors, status_code=400, request=request)

    # ---------------- DELETE ----------------
    @swagger_auto_schema(responses={200: "Deleted successfully"})
    def delete(self, request, pk):
        expense = get_object_or_404(Expense, pk=pk)
        expense.delete()
        return custom_response("Expense deleted", request=request)
    
class BulkAssignFeeAPIView(APIView):
    permission_classes = [IsAuthenticatedCustom, IsAdminOrAccountant]

    # ---------------- POST ----------------
    @swagger_auto_schema(
        operation_summary="Bulk assign fees to students by class",
        operation_description=(
            "Assigns a FeeStructure to all students in the given class.\n\n"
            "- Provide `class_name` and `structure_id`.\n"
            "- Optionally include a `due_date` for all assigned fees."
        ),
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["class_name", "structure_id"],
            properties={
                "class_name": openapi.Schema(type=openapi.TYPE_STRING, description="Class name to assign fees to"),
                "structure_id": openapi.Schema(type=openapi.TYPE_STRING, description="UUID of FeeStructure"),
                "due_date": openapi.Schema(type=openapi.TYPE_STRING, format="date", description="Optional due date (YYYY-MM-DD)")
            },
        ),
    )
    def post(self, request):
        class_name = request.data.get("class_name")
        structure_id = request.data.get("structure_id")
        due_date_str = request.data.get("due_date")

        if not class_name or not structure_id:
            return custom_response("class_name and structure_id are required", status_code=400, request=request)

        # ✅ Parse due date safely
        due_date = None
        if due_date_str:
            try:
                due_date = datetime.strptime(due_date_str, "%Y-%m-%d").date()
            except ValueError:
                return custom_response("Invalid date format. Use YYYY-MM-DD.", status_code=400, request=request)

        try:
            structure = get_object_or_404(FeeStructure, id=structure_id)

            # ✅ More flexible match — supports "9" matching "9A"
            students = Student.objects.filter(class_name__icontains=class_name)

            if not students.exists():
                return custom_response(f"No students found in class {class_name}", status_code=404, request=request)

            assigned_fees = []

            with transaction.atomic():
                for student in students:
                    base_amount = sum(structure.lines.values_list("amount", flat=True))

                    # ✅ Prevent duplicates
                    if AssignedFee.objects.filter(student=student, structure=structure).exists():
                        continue

                    assigned_fee = AssignedFee.objects.create(
                        student=student,
                        structure=structure,
                        base_amount=base_amount,
                        due_date=due_date
                    )

                    assigned_fees.append({
                        "student": student.user.email,
                        "class": student.class_name,
                        "due_date": due_date.isoformat() if due_date else None,
                        "base_amount": float(base_amount),
                    })

            if not assigned_fees:
                return custom_response("All students already have this structure assigned.", status_code=200, request=request)

            return custom_response("Fees assigned successfully", assigned_fees, status_code=201, request=request)

        except Exception as e:
            return custom_response(str(e), status_code=500, request=request)

    # ---------------- GET ----------------
    @swagger_auto_schema(
        operation_summary="List assigned fees by class or student",
        manual_parameters=[
            openapi.Parameter("class_name", openapi.IN_QUERY, type=openapi.TYPE_STRING, description="Filter by class name"),
            openapi.Parameter("student_id", openapi.IN_QUERY, type=openapi.TYPE_STRING, description="Filter by student ID")
        ]
    )
    def get(self, request):
        class_name = request.query_params.get("class_name")
        student_id = request.query_params.get("student_id")

        qs = AssignedFee.objects.select_related("student__user", "structure")

        if class_name:
            qs = qs.filter(student__class_name__icontains=class_name)
        if student_id:
            qs = qs.filter(student_id=student_id)

        data = [
            {
                "student": af.student.user.email,
                "class": af.student.class_name,
                "structure": af.structure.name,
                "base_amount": float(af.base_amount),
                "due_date": af.due_date.isoformat() if af.due_date else None,
                "created_at": af.created_at.strftime("%Y-%m-%d"),
            }
            for af in qs
        ]

        return custom_response("Assigned fees retrieved successfully", data, status_code=200, request=request)

    # ---------------- PATCH ----------------
    @swagger_auto_schema(
        operation_summary="Update due date or base amount for assigned fees",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            required=["id"],
            properties={
                "id": openapi.Schema(type=openapi.TYPE_STRING, description="UUID of AssignedFee"),
                "due_date": openapi.Schema(type=openapi.TYPE_STRING, format="date"),
                "base_amount": openapi.Schema(type=openapi.TYPE_NUMBER),
            },
        ),
    )
    def patch(self, request):
        try:
            assigned_fee = get_object_or_404(AssignedFee, id=request.data.get("id"))

            if "due_date" in request.data:
                try:
                    assigned_fee.due_date = datetime.strptime(request.data["due_date"], "%Y-%m-%d").date()
                except ValueError:
                    return custom_response("Invalid date format. Use YYYY-MM-DD.", status_code=400, request=request)

            if "base_amount" in request.data:
                assigned_fee.base_amount = request.data["base_amount"]

            assigned_fee.save()
            return custom_response("Assigned fee updated successfully", request=request)
        except Exception as e:
            return custom_response(str(e), status_code=500, request=request)

    # ---------------- DELETE ----------------
    @swagger_auto_schema(
        operation_summary="Delete assigned fees for a class or specific student",
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                "class_name": openapi.Schema(type=openapi.TYPE_STRING),
                "student_id": openapi.Schema(type=openapi.TYPE_STRING),
            },
        )
    )
    def delete(self, request):
        class_name = request.data.get("class_name")
        student_id = request.data.get("student_id")

        qs = AssignedFee.objects.all()
        if class_name:
            qs = qs.filter(student__class_name__icontains=class_name)
        if student_id:
            qs = qs.filter(student_id=student_id)

        count = qs.count()
        qs.delete()

        return custom_response(f"Deleted {count} assigned fee(s)", request=request)


