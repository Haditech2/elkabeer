from django.urls import path
from . import views

app_name = 'accounts'

urlpatterns = [
    path('login/', views.login_view, name='login'),
    path('register/', views.register_view, name='register'),
    path('register/landlord-rooms/', views.landlord_rooms_api_view, name='landlord_rooms_api'),
    path('logout/', views.logout_view, name='logout'),
    path('pending/', views.pending_approval_view, name='pending_approval'),
    path('profile/', views.profile_view, name='profile'),
    path('tenants/', views.tenant_directory_view, name='tenant_directory'),
    path('rooms/add/', views.room_create_view, name='room_create'),
    path('rooms/<int:pk>/toggle/', views.room_toggle_view, name='room_toggle'),
    path('rooms/<int:pk>/delete/', views.room_delete_view, name='room_delete'),
    path('password/', views.change_password_view, name='change_password'),
    path('members/', views.member_directory_view, name='member_directory'),
    path('members/export/', views.export_members_csv_view, name='export_members_csv'),
    path('properties/', views.property_registry_view, name='property_registry'),
    path('members/create/', views.create_member_view, name='create_member'),
    path('members/<int:pk>/approve/', views.approve_member_view, name='approve_member'),
    path('members/<int:pk>/return/', views.return_member_view, name='return_member'),
    path('members/<int:pk>/reject/', views.reject_member_view, name='reject_member'),
    path('members/<int:pk>/manage/', views.manage_member_view, name='manage_member'),
]
