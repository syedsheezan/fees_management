import os
from celery import Celery
from celery.schedules import crontab

# Set default Django settings module
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "fees_management.settings")

# Create Celery app with the project name
app = Celery("fees_management")

# Load config from Django settings (only keys starting with CELERY_)
app.config_from_object("django.conf:settings", namespace="CELERY")

# Autodiscover tasks.py from all installed apps (like api.tasks)
app.autodiscover_tasks()

app.conf.beat_schedule = {
    # ✅ Daily: smart reminders for invoices due in next 5 days (already term-aware)
    "send-unpaid-invoice-reminders-daily-9am": {
        "task": "api.tasks.send_unpaid_invoice_reminders",
        "schedule": crontab(minute=0, hour=9),  # every day 09:00 IST
    },

    # ✅ Monthly billing cycles → 1st of every month 09:30 IST
    "bulk-links-monthly-classes": {
        "task": "api.tasks.send_bulk_payment_links_for_all_classes",
        "schedule": crontab(minute=30, hour=9, day_of_month="1"),  # 1st every month
        "args": ("monthly",),
    },

    # ✅ Quarterly billing cycles → Jan/Apr/Jul/Oct 1st at 09:35 IST
    "bulk-links-quarterly-classes": {
        "task": "api.tasks.send_bulk_payment_links_for_all_classes",
        "schedule": crontab(minute=35, hour=9, day_of_month="1", month_of_year="1,4,7,10"),
        "args": ("quarterly",),
    },

    # ✅ Semester billing cycles → Apr 1 and Oct 1 at 09:40 IST (typical in India)
    "bulk-links-semester-classes": {
        "task": "api.tasks.send_bulk_payment_links_for_all_classes",
        "schedule": crontab(minute=40, hour=9, day_of_month="1", month_of_year="4,10"),
        "args": ("semester",),
    },

    # ✅ Annual billing cycles → Apr 1 at 09:45 IST (typical academic year start)
    "bulk-links-annual-classes": {
        "task": "api.tasks.send_bulk_payment_links_for_all_classes",
        "schedule": crontab(minute=45, hour=9, day_of_month="1", month_of_year="4"),
        "args": ("annual",),
    },
}
