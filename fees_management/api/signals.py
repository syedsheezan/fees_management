from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from .models import Notification
from .serializers import NotificationSerializer

channel_layer = get_channel_layer()

@receiver(post_save, sender=Notification)
def broadcast_notification(sender, instance, created, **kwargs):
    data = NotificationSerializer(instance).data
    async_to_sync(channel_layer.group_send)(
        f"user_{instance.user.id}",
        {"type": "send_notification", "message": data}
    )

@receiver(post_delete, sender=Notification)
def broadcast_notification_delete(sender, instance, **kwargs):
    async_to_sync(channel_layer.group_send)(
        f"user_{instance.user.id}",
        {"type": "send_notification", "message": {"deleted_id": str(instance.id)}}
    )
