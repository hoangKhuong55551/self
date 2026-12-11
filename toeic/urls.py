from django.urls import path

from . import views

app_name = 'toeic'

urlpatterns = [
    path('', views.home, name='home'),
    path('history/', views.history, name='history'),
    path('roadmap/', views.roadmap_view, name='roadmap'),

    path('grammar/', views.grammar_list, name='grammar'),
    path('grammar/mix/<slug:level>/', views.grammar_mix, name='grammar_mix'),
    path('grammar/mix/<slug:level>/submit/', views.grammar_mix_submit, name='grammar_mix_submit'),
    path('grammar/<slug:lesson_id>/', views.grammar_lesson, name='grammar_lesson'),
    path('grammar/<slug:lesson_id>/practice/', views.grammar_practice, name='grammar_practice'),
    path('grammar/<slug:lesson_id>/submit/', views.grammar_submit, name='grammar_submit'),
    path('grammar/<slug:lesson_id>/flag/', views.grammar_flag, name='grammar_flag'),

    path('vocab/', views.vocab_home, name='vocab'),
    path('vocab/review/', views.vocab_review, name='vocab_review'),
    path('vocab/star/', views.word_star, name='word_star'),
    path('vocab/learned/', views.word_learned, name='word_learned'),
    path('vocab/level/<slug:level>/', views.vocab_level, name='vocab_level'),
    path('vocab/list/<slug:scope>/', views.vocab_words, name='vocab_words'),
    path('vocab/<slug:topic_id>/', views.vocab_topic, name='vocab_topic'),
    path('vocab/<slug:topic_id>/learn/', views.vocab_learn, name='vocab_learn'),
    path('vocab/<slug:topic_id>/speak/', views.vocab_speak, name='vocab_speak'),

    path('listening/', views.area, {'area': 'listening'}, name='listening'),
    path('reading/', views.area, {'area': 'reading'}, name='reading'),
    path('practice/<slug:set_id>/', views.practice, name='practice'),
    path('dictation/<slug:dictation_id>/', views.dictation, name='dictation'),

    path('insights/', views.insights, name='insights'),
    path('notebook/', views.notebook, name='notebook'),
    path('drill/', views.drill, name='drill'),

    path('skills/', views.skill_list, name='skills'),
    path('skills/<slug:skill_id>/', views.skill, name='skill'),
    path('skills/<slug:skill_id>/practice/', views.skill_practice, name='skill_practice'),

    path('tests/', views.test_list, name='tests'),
    path('tests/new/', views.test_mix, name='test_mix'),
    path('tests/<slug:test_id>/', views.test_take, name='test_take'),

    path('attempt/<int:pk>/', views.attempt, name='attempt'),
]
