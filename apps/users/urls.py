from django.urls import path
from djoser import views
from rest_framework.routers import SimpleRouter

from .views import ChangePasswordView, LoginThrottle, UserManagementViewSet, UserProfileView

router = SimpleRouter()
router.register("management/users", UserManagementViewSet, basename="management-users")

urlpatterns = router.urls + [
    path("token/login", views.TokenCreateView.as_view(throttle_classes=[LoginThrottle]), name="login"),
    path("token/logout", views.TokenDestroyView.as_view(), name="logout"),
    path("profile", UserProfileView.as_view(), name="profile"),
    path("change-password", ChangePasswordView.as_view(), name="change-password"),
]
