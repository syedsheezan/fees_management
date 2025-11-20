# api/consumers.py
import json
from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken
from django.contrib.auth import get_user_model
from .serializers import NotificationSerializer

User = get_user_model()

class NotificationConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        """
        Handles WebSocket connection.
        Expects JWT access token in query string: ws://.../ws/notifications/?token=ACCESS_TOKEN
        """
        # Parse token from query string
        query_string = self.scope['query_string'].decode()
        token = query_string.split("token=")[-1] if "token=" in query_string else None

        if not token:
            await self.close()
            return

        jwt_auth = JWTAuthentication()
        try:
            # Validate token
            validated_token = jwt_auth.get_validated_token(token)
            # Get user
            self.user = await database_sync_to_async(jwt_auth.get_user)(validated_token)
        except InvalidToken:
            await self.close()
            return

        # Create a unique group for this user
        self.group_name = f"user_{self.user.id}"
        await self.channel_layer.group_add(self.group_name, self.channel_name)

        # Accept connection
        await self.accept()

    async def disconnect(self, close_code):
        """Handles WebSocket disconnection."""
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        """Optional: respond to client messages."""
        await self.send(text_data=json.dumps({"message": "WebSocket connected!"}))

    async def send_notification(self, event):
        """
        Called when a message is sent to the group.
        Expects 'message' in event dict.
        """
        message = event.get('message')
        if message:
            await self.send(text_data=json.dumps(message))
