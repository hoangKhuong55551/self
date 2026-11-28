from django.urls import path

from . import views

app_name = 'automation'

urlpatterns = [
    path('', views.home, name='home'),
    path('rules/<int:pk>/edit/', views.rule_edit, name='rule_edit'),
    path('rules/<int:pk>/toggle/', views.rule_toggle, name='rule_toggle'),
    path('rules/<int:pk>/delete/', views.rule_delete, name='rule_delete'),
    path('keywords/<int:pk>/delete/', views.keyword_delete, name='keyword_delete'),
    path('suggestions/accept/', views.suggestion_accept, name='suggestion_accept'),
    path('suggestions/dismiss/', views.suggestion_dismiss, name='suggestion_dismiss'),
    path('tasks/<int:pk>/done/', views.task_done, name='task_done'),
    path('tasks/<int:pk>/triage/', views.task_triage, name='task_triage'),
]
