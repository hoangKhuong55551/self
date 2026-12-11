from django.urls import path

from . import views

app_name = 'english'

urlpatterns = [
    path('', views.home, name='home'),
    path('esp/', views.esp, name='esp'),
    path('esp/<slug:course_id>/', views.course_home, name='course'),
    path('esp/<slug:course_id>/review/', views.review, name='review'),

    path('unit/<slug:unit_id>/', views.unit, name='unit'),
    path('unit/<slug:unit_id>/learn/', views.learn, name='learn'),
    path('unit/<slug:unit_id>/speak/', views.speak, name='speak'),
    path('unit/<slug:unit_id>/focus/', views.focus, name='focus'),
    path('unit/<slug:unit_id>/focus/practice/', views.practice, {'kind': 'focus'}, name='focus_practice'),
    path('unit/<slug:unit_id>/reading/', views.practice, {'kind': 'reading'}, name='reading'),

    path('word/learned/', views.word_learned, name='word_learned'),
    path('word/star/', views.word_star, name='word_star'),
]
