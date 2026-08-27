"""
URL configuration for pms_gestion project.
"""

from django.urls import path

from dashboard import views

urlpatterns = [
    path("", views.import_view, name="import"),
    path("occupation/", views.occupation_view, name="occupation"),
    path("reservations/", views.reservations_view, name="reservations"),
    path("ca/", views.ca_view, name="ca"),
    path("revenue-management/", views.revenue_management_view, name="revenue_management"),
    path("nouvel-import/", views.reset_view, name="reset"),
    path("periode/", views.periode_view, name="set_periode"),
]
