from django.core.mail import send_mail
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.utils.http import urlsafe_base64_encode
from django.utils.encoding import force_bytes
from django.urls import reverse
from django.conf import settings

def send_student_welcome_email(request, user):
    """
    Sends an email to the student with login info and reset password link.
    """
    token = PasswordResetTokenGenerator().make_token(user)
    uid = urlsafe_base64_encode(force_bytes(user.pk))

    # Build reset password API link
    reset_link = request.build_absolute_uri(
        reverse("password-reset-confirm", kwargs={"uidb64": uid, "token": token})
    )

    subject = "Welcome to Fees Management System"
    message = (
        f"Hello {user.username},\n\n"
        f"Your account has been created in the Fees Management portal.\n\n"
        f"Login Email: {user.email}\n"
        f"Password: Please reset your password using the link below:\n{reset_link}\n\n"
        f"Regards,\nFees Management Team"
    )

    send_mail(
        subject,
        message,
        settings.DEFAULT_FROM_EMAIL,
        [user.email],
        fail_silently=False,
    )
