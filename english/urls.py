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

    path('review/', views.review_all, name='review_all'),
    path('my-words/', views.my_words, name='my_words'),
    path('my-words/<int:pk>/edit/', views.my_word_edit, name='my_word_edit'),
    path('my-words/<int:pk>/delete/', views.my_word_delete, name='my_word_delete'),
    path('my-words/<int:pk>/star/', views.my_word_star, name='my_word_star'),
    path('goal/', views.set_goal, name='set_goal'),

    path('word/learned/', views.word_learned, name='word_learned'),
    path('word/star/', views.word_star, name='word_star'),
]
