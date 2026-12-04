from django.urls import path

from users.views import CurrentUserView, UserRoleView, UserView

urlpatterns = [
    path("", UserView.as_view(), name="users"),
    path("role/", UserRoleView.as_view(), name="user-role"),
    path("me/", CurrentUserView.as_view(), name="current-user"),
]
