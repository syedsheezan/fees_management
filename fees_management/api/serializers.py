from rest_framework import serializers
from django.contrib.auth.hashers import make_password
from api.models import *
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework.permissions import AllowAny
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.utils.encoding import force_str, smart_str, smart_bytes
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode
from django.contrib.auth import get_user_model
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken



class UserSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=True)
    email = serializers.EmailField(required=True)
    phone = serializers.CharField(required=True)
    institution = serializers.PrimaryKeyRelatedField(
        queryset=Institution.objects.all(),  # must exist
        required=False,  # because your FK is nullable
        allow_null=True
    )

    class Meta:
        model = User
        fields = [
            "id","username","email", "phone", "password",
            "is_admin", "is_accountant", "is_student",
            "is_teacher", "is_it_integrator","institution","first_name","last_name","father_name"
        ]
        extra_kwargs = {
            "username": {"required": True},
            "password": {"write_only": True},
            "email": {"required": True},
            "phone": {"required": True}
        }
        read_only_fields = ["id"]
          

    def create(self, validated_data):
        # hash password before saving
        validated_data["password"] = make_password(validated_data["password"])
        return super().create(validated_data)

    def update(self, instance, validated_data):
        # hash password if updated
        if "password" in validated_data:
            validated_data["password"] = make_password(validated_data["password"])
        return super().update(instance, validated_data)
   


class InstitutionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Institution
        fields = [
            "name", "type", "address",
            "contact_email", "logo", "theme", "created_at"
        ]
class FeeCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = FeeCategory
        fields = "__all__"


class FeeStructureSerializer(serializers.ModelSerializer):
    class Meta:
        model = FeeStructure
        fields = [
            "id", "institution", "name",
            "term_type", "created_by",
            "active", "created_at"
        ]
        
class StudentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Student
        fields = [
            "user", "roll_no", "class_name", "address",
            "section", "scholarship_percent", "metadata",
            "institution"
        ]
        extra_kwargs = {
            "institution": {"required": False}  # let us handle it manually
        }

    def create(self, validated_data):
         request = self.context.get("request")

        # Case 1: Superuser must provide institution
         if request.user.is_superuser:
            if "institution" not in validated_data:
                raise serializers.ValidationError(
                    {"institution": "Superusers must specify institution."}
                )

        # Case 2: Staff user → auto-assign institution
         else:
            if hasattr(request.user, "institution") and request.user.institution:
                validated_data["institution"] = request.user.institution
            else:
                raise serializers.ValidationError(
                    {"institution": "Your account is not tied to an institution."}
                )

         return super().create(validated_data)

class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    username_field = "email" 
    permission_classes = [AllowAny]
    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)

        token["is_admin"] = user.is_admin
        token["is_accountant"] = user.is_accountant
        token["is_student"] = user.is_student
        token["is_teacher"] = user.is_teacher
        token["is_it_integrator"] = user.is_it_integrator
        token["username"] = user.username


        token["email"] = user.email

        return token
    
User=get_user_model

class ResetPasswordEmailRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()

    def validate_email(self, value):
        if not User.objects.filter(email=value).exists():
            raise serializers.ValidationError("No account found with this email.")
        return value


class SetNewPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True, min_length=6)
    token = serializers.CharField(write_only=True)
    uidb64 = serializers.CharField(write_only=True)

    def validate(self, attrs):
        try:
            uid = smart_str(urlsafe_base64_decode(attrs["uidb64"]))
            user = User.objects.get(pk=uid)

            if not PasswordResetTokenGenerator().check_token(user, attrs["token"]):
                raise serializers.ValidationError("Invalid or expired reset token.")

            # Set new password
            user.set_password(attrs["password"])
            user.save()

            # 🔥 Blacklist all existing tokens for this user
            tokens = OutstandingToken.objects.filter(user=user)
            for token in tokens:
                BlacklistedToken.objects.get_or_create(token=token)

            return user
        except Exception:
            raise serializers.ValidationError("Invalid reset details.")
        
class FeeAmountSerializer(serializers.ModelSerializer):
    
    class Meta:
        model = FeeAmount
        fields = "__all__"

class FeeAdjustmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = FeeAdjustment
        fields = "__all__"


class AssignedFeeSerializer(serializers.ModelSerializer):
    adjustments = FeeAdjustmentSerializer(many=True, read_only=True)
    
    class Meta:
        model = AssignedFee
        fields = ["id", "student", "student_name", "structure", "structure_name", "due_date", "adjustments"]

class AssignedFeeSerializer(serializers.ModelSerializer):
    adjustments = FeeAdjustmentSerializer(many=True, read_only=True)
    
    class Meta:
        model = AssignedFee
        fields = ["id", "student", "structure", "base_amount", "due_date", "adjustments"]
        
class FeeInvoiceCreateSerializer(serializers.Serializer):
    assigned_fee = serializers.UUIDField()

    def validate_assigned_fee(self, value):
        from .models import AssignedFee
        if not AssignedFee.objects.filter(id=value).exists():
            raise serializers.ValidationError("Assigned fee not found.")
        return value
    
class FeeInvoiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = FeeInvoice
        fields = [
            "id", "invoice_no", "assigned_fee", "total_amount",
            "status", "approved", "approved_by", "created_by",
            "created_at", "paid_at"
        ]
        depth = 1
        
class ExpenseSerializer(serializers.ModelSerializer):
    class Meta:
        model = Expense
        fields = "__all__"
        read_only_fields = ("created_by",)
        
class EventSerializer(serializers.ModelSerializer):
    class Meta:
        model = Event
        fields = '__all__'

class NotificationSerializer(serializers.ModelSerializer):
    invoice = FeeInvoiceSerializer(read_only=True)
    event = EventSerializer(read_only=True)

    class Meta:
        model = Notification
        fields = ["id", "type", "message", "status", "created_at", "invoice", "event"]
        

class PaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = "__all__"
        read_only_fields = ["status", "created_at", "updated_at"]
        
class ProfitLossSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProfitLoss
        fields = "__all__"