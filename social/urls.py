from django.urls import path

from . import views

app_name = 'social'

urlpatterns = [
    path('', views.hub, name='hub'),
    path('counts/', views.counts, name='counts'),
    path('u/<str:username>/', views.profile, name='profile'),
    path('u/<str:username>/<slug:action>/', views.friend_action, name='friend_action'),
    path('chat/', views.inbox, name='inbox'),
    path('chat/file/<int:message_id>/', views.attachment, name='attachment'),
    path('chat/<str:username>/', views.thread, name='thread'),
    path('chat/<str:username>/send/', views.thread_send, name='thread_send'),
    path('chat/<str:username>/messages/', views.thread_messages, name='thread_messages'),
]
