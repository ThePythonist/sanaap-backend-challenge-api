from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path('adm!n_p4nel/', admin.site.urls),
    path('api/v1/main/', include('main.urls')),
    path('api/v1/auth/', include('authentication.urls')),
]
