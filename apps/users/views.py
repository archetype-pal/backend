from django.contrib.auth import get_user_model
from djoser.serializers import SetPasswordSerializer
from rest_framework.generics import RetrieveUpdateAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle, UserRateThrottle
from rest_framework.views import APIView

from apps.common.serializers import validated_data
from apps.common.viewsets import ActionSerializerMixin, ManagementViewSet

from .serializers import UserListManagementSerializer, UserProfileSerializer, UserWriteManagementSerializer
from .services import change_user_password

User = get_user_model()


class LoginThrottle(SimpleRateThrottle):
    scope = "login"
    rate = "10/min"  # hardcoded: DEFAULT_THROTTLE_RATES is {} under DEBUG

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class PasswordChangeThrottle(UserRateThrottle):
    scope = "password_change"
    rate = "10/min"


class UserProfileView(RetrieveUpdateAPIView):
    http_method_names = ["get", "patch", "head", "options"]
    permission_classes = [IsAuthenticated]
    serializer_class = UserProfileSerializer

    def get_object(self):
        return self.request.user


class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [PasswordChangeThrottle]

    def post(self, request):
        new_password = validated_data(SetPasswordSerializer, request.data, request=request)["new_password"]
        return Response({"auth_token": change_user_password(request.user, new_password)})


class UserManagementViewSet(ActionSerializerMixin, ManagementViewSet):
    queryset = User.objects.all().order_by("-date_joined")
    serializer_class = UserListManagementSerializer
    action_serializer_classes = {
        "create": UserWriteManagementSerializer,
        "update": UserWriteManagementSerializer,
        "partial_update": UserWriteManagementSerializer,
    }
