from django.db import models
from django.contrib.auth.models import AbstractUser
from django.core.validators import RegexValidator
from django.conf import settings
from django.utils import timezone
from django.db.models import JSONField
import uuid
from django.db.models.signals import post_save
from django.dispatch import receiver
class Institution(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False,unique=True)

    INSTITUTION_TYPES = (("school","School"), ("college","College"))
    name = models.CharField(max_length=255)
    type = models.CharField(max_length=20, choices=INSTITUTION_TYPES)
    address = models.TextField(blank=True)
    contact_email = models.EmailField()
    logo = models.ImageField(upload_to="institution_logos/", null=True, blank=True)
    theme = JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
 
class User(AbstractUser):
    institution = models.ForeignKey(Institution, null=True, blank=True, on_delete=models.SET_NULL)
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False,unique=True)
    is_admin = models.BooleanField(default=False)
    is_accountant = models.BooleanField(default=False)
    is_student = models.BooleanField(default=False)
    is_teacher = models.BooleanField(default=False)
    is_it_integrator = models.BooleanField(default=False)
    father_name=models.CharField(null=True,max_length=50)



    phone = models.CharField(
        max_length=15, blank=False, null=False,
        validators=[RegexValidator(r'^\+?[0-9\- ]{7,15}$')]
    )

    email = models.EmailField(unique=True)
    USERNAME_FIELD = "email"      
    REQUIRED_FIELDS = ["username","phone"] 

    def __str__(self):
        return self.email
    

class FeeCategory(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False,unique=True)

    institution = models.ForeignKey(Institution, on_delete=models.CASCADE)
    name = models.CharField(max_length=100)  # tuition, transport, hostel, lab
    description = models.TextField(blank=True)
    
class FeeStructure(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False,unique=True)
    class_name = models.CharField(max_length=50, null=True, blank=True)  # 🔹 Add this line

    institution = models.ForeignKey(Institution, on_delete=models.CASCADE)
    name = models.CharField(max_length=255)
    term_type = models.CharField(max_length=20, choices=(("monthly","Monthly"),("quarterly","Quarterly"),("semester","Semester"),("annual","Annual")))
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
class Student(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False,unique=True)
    user = models.OneToOneField(User, on_delete=models.CASCADE)   
    institution = models.ForeignKey(Institution, on_delete=models.CASCADE)
    roll_no = models.CharField(max_length=50, null=True, blank=True)
    class_name = models.CharField(max_length=50)  
    address = models.TextField(blank=True)
    section = models.CharField(max_length=10, blank=True)
    scholarship_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    metadata = JSONField(default=dict, blank=True)
    advance_balance = models.DecimalField(max_digits=12, decimal_places=2, default=0)


class FeeAmount(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False,unique=True)

    structure = models.ForeignKey(FeeStructure, related_name="lines", on_delete=models.CASCADE)
    category = models.ForeignKey(FeeCategory, on_delete=models.CASCADE)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    refundable = models.BooleanField(default=False)
    description = models.TextField(blank=True)

class AssignedFee(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, unique=True)
    student = models.ForeignKey("Student", on_delete=models.CASCADE, related_name="assigned_fees")
    structure = models.ForeignKey("FeeStructure", on_delete=models.CASCADE)
    base_amount = models.DecimalField(max_digits=10,null=True ,decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)
    due_date=models.DateField(blank=True,null=True)

    def __str__(self):
        return f"{self.student.user.email} - {self.structure.name}"

class FeeInvoice(models.Model):
   
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, unique=True)
    assigned_fee = models.ForeignKey(AssignedFee, on_delete=models.CASCADE, related_name="invoices")
    invoice_no = models.CharField(max_length=64, unique=True)
    total_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(max_length=20, choices=(("pending","Pending"),("paid","Paid")), default="pending")
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)

    approved = models.BooleanField(default=False)
    approved_by = models.ForeignKey(
    User, null=True, blank=True, on_delete=models.SET_NULL, related_name="approved_invoices"
)
    created_by = models.ForeignKey(
    User, null=True, blank=True, on_delete=models.SET_NULL, related_name="created_invoices"
) 

    def calculate_total(self):
        total = self.assigned_fee.base_amount or 0
        for adj in self.assigned_fee.adjustments.filter():
            total += adj.apply_adjustment(self.assigned_fee.base_amount)
        self.total_amount = max(total, 0)
        self.save()
        return self.total_amount

class FeeAdjustment(models.Model):
    ADJUSTMENT_TYPES = (
        ("discount", "Discount"),
        ("penalty", "Penalty"),
        ("late_fee", "Late Fee"),
        ("fine", "Fine"),
    )

    STATUS_CHOICES = (
        ("pending", "Pending"),
        ("approved", "Approved"),
        ("rejected", "Rejected"),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, unique=True)
    assigned_fee = models.ForeignKey(AssignedFee,null=True, on_delete=models.CASCADE, related_name="adjustments")
    adjustment_type = models.CharField(max_length=20, choices=ADJUSTMENT_TYPES)
    value = models.DecimalField(max_digits=10, decimal_places=2)
    is_percentage = models.BooleanField(default=True)  # True = % of base_amount, False = flat
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    created_at = models.DateTimeField(auto_now_add=True)

    def apply_adjustment(self, base_amount):
        
        multiplier = -1 if self.adjustment_type == "discount" else 1
        if self.is_percentage:
            return multiplier * (base_amount * (self.value / 100))
        return multiplier * self.value
    
    def apply_for_term(self, assigned_fee):
        """
        Adjusts amount dynamically based on the FeeStructure term type.
        e.g., Apply smaller adjustments if monthly; larger if annual.
        """
        structure = assigned_fee.structure
        term_multipliers = {
            "monthly": 1,
            "quarterly": 3,
            "semester": 6,
            "annual": 12
        }
        months = term_multipliers.get(structure.term_type, 1)
        return self.apply_adjustment(assigned_fee.base_amount * months)
    
class Payment(models.Model):
    STATUS_CHOICES = (
        ("initiated", "initiated"),
        ("success", "success"),
        ("failed", "failed"),
        ("refunded", "refunded"),
    )
    invoice = models.ForeignKey(
        FeeInvoice, on_delete=models.CASCADE, related_name="payments"
    )
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, unique=True)

    gateway = models.CharField(max_length=50)
    gateway_payment_id = models.CharField(max_length=255, null=True, blank=True)
    student = models.ForeignKey("Student", on_delete=models.CASCADE, null=True, blank=True)
    razorpay_order_id = models.CharField(max_length=100, null=True, blank=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=10, default="INR")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    raw_response = JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    reconciled = models.BooleanField(default=False)
    
    @receiver(post_save, sender=FeeInvoice)  
    def create_payment_for_invoice(sender, instance, created, **kwargs):
      if created:
        payment = Payment.objects.create(
            invoice=instance,
            amount=instance.total_amount,
            status="pending"
        )

        # Trigger Celery to send payment link email
        from .tasks import send_payment_link
        #send_payment_link.delay(payment.id)


class Expense(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, unique=True)

    institution = models.ForeignKey(Institution, on_delete=models.CASCADE)
    category = models.CharField(max_length=100)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    note = models.TextField(blank=True)
    date = models.DateField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)


class Event(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, unique=True)

    institution = models.ForeignKey(Institution, on_delete=models.CASCADE)
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    fee_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    due_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class FeeRequest(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, unique=True)

    STATUS_CHOICES = (("pending", "pending"), ("approved", "approved"), ("rejected", "rejected"))
    event = models.ForeignKey(Event, on_delete=models.CASCADE)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    approval_by = models.ForeignKey(
        User, null=True, blank=True, related_name="approvals", on_delete=models.SET_NULL
    )
    created_at = models.DateTimeField(auto_now_add=True)


# ✅ NEW: Notifications

class Notification(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, unique=True)

    TYPE_CHOICES = (
        ("fee_due", "Fee Due"),
        ("payment_success", "Payment Success"),
        ("event_fee", "Event Fee"),
        ("reminder", "Reminder"),
    )

    user = models.ForeignKey(User, on_delete=models.CASCADE)
    type = models.CharField(max_length=30, choices=TYPE_CHOICES)
    message = models.TextField()
    status = models.CharField(
        max_length=10,
        choices=(("unread", "Unread"), ("read", "Read")),
        default="unread"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    # 🔹 New references
    invoice = models.ForeignKey("FeeInvoice", on_delete=models.CASCADE, null=True, blank=True, related_name="notifications")
    event = models.ForeignKey("Event", on_delete=models.CASCADE, null=True, blank=True, related_name="notifications")

    def __str__(self):
        return f"{self.type} - {self.user.email}"


# ✅ NEW: Audit Logs
class AuditLog(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, unique=True)

    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    action = models.CharField(max_length=255)
    metadata = JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user} - {self.action}"
    
# api/models.py
class ProfitLoss(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, unique=True)
    institution = models.ForeignKey(
        Institution, null=True, blank=True, on_delete=models.SET_NULL
    )
    start_date = models.DateField()
    end_date = models.DateField()
    total_income = models.DecimalField(max_digits=12, decimal_places=2)
    total_expenses = models.DecimalField(max_digits=12, decimal_places=2)
    net_profit = models.DecimalField(max_digits=12, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        if self.institution:
            return f"{self.institution.name} ({self.start_date} - {self.end_date})"
        return f"All Institutions ({self.start_date} - {self.end_date})"
    
class PaymentBalance(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, unique=True)
    student = models.ForeignKey("Student", on_delete=models.CASCADE)
    total_credit = models.DecimalField(max_digits=12, decimal_places=2, default=0)  # advance/overpaid
    total_debit = models.DecimalField(max_digits=12, decimal_places=2, default=0)   # used towards fees
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def available_balance(self):
        return self.total_credit - self.total_debit

    def add_credit(self, amount):
        self.total_credit += amount
        self.save()

    def use_credit(self, amount):
        self.total_debit += amount
        self.save()
