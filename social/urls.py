from django.urls import path

from . import views

app_name = 'social'

urlpatterns = [
    path('', views.hub, name='hub'),
    path('feed/', views.feed, name='feed'),
    path('saved/', views.saved, name='saved'),
    path('edit/', views.edit_profile, name='edit_profile'),
    path('cover/', views.cover, name='cover'),
    path('posts/<int:post_id>/', views.post_detail, name='post'),
    path('posts/<int:post_id>/image/', views.post_image, name='post_image'),
    path('posts/<int:post_id>/<slug:action>/', views.post_action, name='post_action'),
    path('comments/<int:comment_id>/delete/', views.comment_delete, name='comment_delete'),
    path('comments/<int:comment_id>/react/', views.comment_react, name='comment_react'),
    path('comments/<int:comment_id>/quote/', views.comment_quote, name='comment_quote'),
    path('alerts/', views.alert_list, name='alerts'),
    path('send-targets/', views.share_targets, name='share_targets'),
    path('blocked/', views.blocked, name='blocked'),
    path('communities/', views.community_list, name='communities'),
    path('communities/<int:community_id>/', views.community_detail, name='community'),
    path('communities/<int:community_id>/<slug:action>/', views.community_action, name='community_action'),
    path('group/new/', views.group_new, name='group_new'),
    path('group/<int:group_id>/', views.group_thread, name='group'),
    path('group/<int:group_id>/send/', views.group_send, name='group_send'),
    path('group/<int:group_id>/messages/', views.group_messages, name='group_messages'),
    path('group/<int:group_id>/<slug:action>/', views.group_action, name='group_action'),
    path('call/<int:call_id>/', views.call_state, name='call_state'),
    path('call/<int:call_id>/<slug:action>/', views.call_action, name='call_action'),
    path('chat/<str:username>/call/', views.call_start, name='call_start'),
    path('counts/', views.counts, name='counts'),
    path('u/<str:username>/', views.profile, name='profile'),
    path('u/<str:username>/<slug:action>/', views.friend_action, name='friend_action'),
    path('chat/', views.inbox, name='inbox'),
    path('chat/file/<int:message_id>/', views.attachment, name='attachment'),
    path('chat/<str:username>/', views.thread, name='thread'),
    path('chat/<str:username>/send/', views.thread_send, name='thread_send'),
    path('chat/<str:username>/messages/', views.thread_messages, name='thread_messages'),
]
