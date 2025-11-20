from django.conf import settings
from django.urls import re_path
from rest_framework import permissions
from drf_yasg.views import get_schema_view
from drf_yasg import openapi
from django.contrib import admin
from django.urls import path
from django.conf.urls.static import static
from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView,TokenBlacklistView
from api.views import *
from api.exceluploads import *
from api.feeadjustment import *
from api.event_notifications import *


schema_view = get_schema_view(
   openapi.Info(
      title="Snippets API",
      default_version='v1',
      description="Test description",
      terms_of_service="https://www.google.com/policies/terms/",
      contact=openapi.Contact(email="contact@snippets.local"),
      license=openapi.License(name="BSD License"),
   ),
   public=True,
   permission_classes=(permissions.AllowAny,),
)

urlpatterns = [

    path("login", CustomTokenObtainPairView.as_view(), name="token_obtain_pair"),
    path("refresh", TokenRefreshView.as_view(), name="token_refresh"),
    path("blacklist",TokenBlacklistView.as_view(), name="token_blacklist"),
    
    path("users", UserView.as_view(), name="user-list-create"),          
    path("users/<uuid:pk>", UserView.as_view(), name="user-detail"),     

    path("institutions", InstitutionAPIView.as_view(), name="institution-list-create"),
    path("institutions/<uuid:pk>", InstitutionAPIView.as_view(), name="institution-detail"),
    
    path("fee-categories", FeeCategoryAPIView.as_view(), name="fee-category-list-create"),
    path("fee-categories/<uuid:pk>", FeeCategoryAPIView.as_view(), name="fee-category-detail"),

    path("feestructure", FeeStructureAPIView.as_view(), name="fee-list-create"),
    path("feestructure/<uuid:pk>", FeeStructureAPIView.as_view(), name="fee-detail"),

    path("student", StudentAPIView.as_view(), name="student-list-create"),
    path("student/<uuid:pk>", StudentAPIView.as_view(), name="student-detail"),
    path("students/import/", StudentImportView.as_view(), name="student-import"),

    
    
    path('swagger<format>', schema_view.without_ui(cache_timeout=0), name='schema-json'),
    path('swagger', schema_view.with_ui('swagger', cache_timeout=0), name='schema-swagger-ui'),
    path('redoc', schema_view.with_ui('redoc', cache_timeout=0), name='schema-redoc'),
    
    path("password-reset", RequestPasswordResetEmail.as_view(), name="password-reset"),
    path("password-reset-confirm/<uidb64>/<token>", PasswordTokenCheckAPI.as_view(), name="password-reset-confirm"),
    path("password-reset-complete", SetNewPasswordAPIView.as_view(), name="password-reset-complete"),
   
    path("fee-amount", FeeAmountAPIView.as_view(), name="fee-line-item-list"),
    path("fee-amount/<uuid:pk>", FeeAmountAPIView.as_view(), name="fee-line-item-detail"),

    path("assigned-fees", AssignedFeeAPIView.as_view(), name="assigned-fee-list"),
    path("assigned-fees/<uuid:pk>", AssignedFeeAPIView.as_view(), name="assigned-fee-detail"),

    path('fee-invoice', FeeInvoiceAPIView.as_view(), name='fee-invoice'),
    path('fee-invoice/<uuid:pk>', FeeInvoiceAPIView.as_view(), name='fee-invoice-detail'),
    path('fee-invoice/<uuid:pk>/approve', FeeInvoiceApprovalAPIView.as_view(), name='fee-invoice-approve'),
    
    path("fee-adjustment", FeeAdjustmentAPIView.as_view(), name="fee-discount-list"),
    path("fee-adjustment/<uuid:pk>", FeeAdjustmentAPIView.as_view(), name="fee-discount-detail"),
    
    path("expenses", ExpenseAPIView.as_view(), name="expenses-list"),
    path("expenses/<uuid:pk>", ExpenseAPIView.as_view(), name="expenses-detail"),
    
    path("events", EventAPIView.as_view(), name="event-list-create"),           # GET (list), POST (create)
    path("events/<uuid:pk>", EventAPIView.as_view(), name="event-detail"),  
    
    path("notifications", NotificationAPIView.as_view(), name="notifications"),
    path("notifications/<uuid:pk>", NotificationAPIView.as_view(), name="notification-detail"),
    
    path("payments", PaymentAPIView.as_view(), name="payment-list-create"),   # GET all, POST new
    path("payments/<uuid:pk>", PaymentAPIView.as_view(), name="payment-detail"),  # PATCH, DELETE
    path("payment/webhook", RazorpayWebhookView.as_view(), name="payment-webhook"),

    
    path("profit-loss", ProfitLossAPIView.as_view(), name="profit-loss-list"),  # GET, POST
    path("profit-loss/<uuid:pk>", ProfitLossAPIView.as_view(), name="profit-loss-detail"),  # PATCH, DELETE
    
    path("bulk-assign-fees", BulkAssignFeeAPIView.as_view(), name="bulk-assign-fees"),
    path("auth/google", GoogleAuthAPIView.as_view(), name="google_auth"),
    
]





if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)