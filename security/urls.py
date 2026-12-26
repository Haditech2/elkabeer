from django.urls import path
from . import views

app_name = 'security'

urlpatterns = [
    path('', views.security_dashboard_view, name='dashboard'),
    path('gate-passes/', views.gate_codes_view, name='gate_codes'),
    path('gate-passes/verify/', views.gate_code_verify_view, name='gate_code_verify'),
    path('gate-passes/<str:code>/', views.gate_pass_view, name='gate_pass'),
    path('gate-passes/<str:code>/revoke/', views.gate_code_revoke_view, name='gate_code_revoke'),
    path('gate-passes/<str:code>/checkout/', views.gate_code_checkout_view, name='gate_code_checkout'),
    path('residents/', views.resident_lookup_view, name='resident_lookup'),
    path('incidents/', views.incidents_view, name='incidents'),
    path('incidents/create/', views.incident_create_view, name='incident_create'),
    path('incidents/<int:pk>/update/', views.incident_update_view, name='incident_update'),
    path('shifts/log/', views.shift_log_create_view, name='shift_log_create'),
]
