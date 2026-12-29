from django.urls import path
from . import views, views_auth

app_name = 'core'

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('register/', views.register_view, name='register'),
    path('search/', views.search_api, name='search'),
    path('quick-add/', views.quick_add, name='quick_add'),
    path('undo/', views.undo_delete, name='undo'),
    path('me/', views.profile_view, name='profile'),
    path('me/skills/', views.skills_view, name='skills'),
    path('me/room/', views.room_view, name='room'),
    path('me/room/equip/', views.room_equip, name='room_equip'),
    path('me/theme/', views.theme_save, name='theme_save'),
    path('gift/open/', views.gift_open, name='gift_open'),
    path('me/settings/', views.settings_view, name='settings'),
    path('me/delete/', views_auth.account_delete, name='account_delete'),
    path('achievements/', views.achievements_view, name='achievements'),
    path('review/', views.weekly_review, name='weekly_review'),
    path('calendar/', views.calendar_view, name='calendar'),
    path('calendar/move/', views.calendar_move, name='calendar_move'),
    path('calendar/events/new/', views.event_create, name='event_create'),
    path('calendar/events/<int:pk>/edit/', views.event_edit, name='event_edit'),
    path('calendar/events/<int:pk>/delete/', views.event_delete, name='event_delete'),
    path('calendar/events/<int:pk>/toggle/', views.event_toggle, name='event_toggle'),
    path('calendar/feed/<str:token>.ics', views.calendar_feed, name='calendar_feed'),
    path('calendar/link/', views.calendar_token_reset, name='calendar_token_reset'),
    path('export/', views.export_page, name='export'),
    path('export/restore/', views.restore_backup, name='restore'),
    path('sw.js', views.service_worker, name='service_worker'),
    path('push/subscribe/', views.push_subscribe, name='push_subscribe'),
    path('push/unsubscribe/', views.push_unsubscribe, name='push_unsubscribe'),
    path('push/test/', views.push_test, name='push_test'),
    path('offline/', views.offline_page, name='offline'),
    path('report/<slug:kind>/<slug:fmt>/', views.report_download, name='report_download'),
    path('export/<str:kind>/', views.export_download, name='export_download'),
]
