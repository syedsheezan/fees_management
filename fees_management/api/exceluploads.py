import pandas as pd
from rest_framework.views import APIView
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.permissions import IsAuthenticated
from .permissions import *
from rest_framework.response import Response
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from .models import *
from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync

class StudentImportView(APIView):
    permission_classes = [IsAuthenticated,IsAdminOrAccountant] 
    parser_classes = [MultiPartParser, FormParser]  # allows Excel file upload

    def post(self, request):
        file_obj = request.FILES.get("file")
        if not file_obj:
            return Response({"error": "No file uploaded"}, status=400)

        try:
            df = pd.read_excel(file_obj)  # reads .xlsx
        except Exception as e:
            return Response({"error": f"Invalid Excel file: {str(e)}"}, status=400)

        success_count = 0
        failed_count = 0
        errors = []

        # Loop through rows
        for idx, row in df.iterrows():
            row_number = idx + 2  # Excel headers start at row 1
            try:
                # ✅ Basic validations
                name = str(row.get("Name", "")).strip()
                email = str(row.get("Email", "")).strip()
                roll_no = str(row.get("Roll No", "")).strip()
                class_name = str(row.get("Class", "")).strip()
                section = str(row.get("Section", "")).strip()
                scholarship = row.get("Scholarship %", 0) or 0
                parent_email = str(row.get("Parent Email", "")).strip()

                if not name or not email or not class_name:
                    raise ValueError("Name, Email, and Class are required.")

                # email validation
                try:
                    validate_email(email)
                except ValidationError:
                    raise ValueError("Invalid email")

                # check duplicates
                if Student.objects.filter(roll_no=roll_no).exists():
                    raise ValueError("Duplicate roll number")

                # 🔐 Create User for Student
                user = User.objects.create(
                    username=email,  # or use name
                    email=email,
                    is_student=True,
                )
                user.set_password("Temp1234")  # temp password, or random like before
                user.save()

                # Institution (assign default or take from request.user)
                institution = getattr(request.user, "institution", None)
                if not institution:
                    institution = Institution.objects.first()  # fallback, can adjust later

                # 🎓 Create Student
                Student.objects.create(
                    user=user,
                    institution=institution,
                    roll_no=roll_no,
                    class_name=class_name,
                    section=section,
                    scholarship_percent=scholarship,
                    metadata={"parent_email": parent_email}
                )

                success_count += 1

            except Exception as e:
                failed_count += 1
                errors.append({"row": row_number, "error": str(e)})

        return Response({
            "success": success_count,
            "failed": failed_count,
            "errors": errors
        }, status=200)