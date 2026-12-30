from django.urls import path

from users import views


app_name = "users"

urlpatterns = [
    path("", views.account, name="account"),
    path("delete", views.account_delete, name="delete"),
]
