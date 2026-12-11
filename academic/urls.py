from django.urls import path
from . import views

app_name = 'academic'

urlpatterns = [
    path('', views.academic_dashboard, name='dashboard'),
    path('gpa/', views.gpa_tracker, name='gpa_tracker'),
    path('gpa/simulator/', views.gpa_simulator, name='gpa_simulator'),
    path('semesters/<int:pk>/edit/', views.semester_edit, name='semester_edit'),
    path('semesters/<int:pk>/delete/', views.semester_delete, name='semester_delete'),
    path('courses/', views.course_list, name='course_list'),
    path('courses/<int:pk>/', views.course_detail, name='course_detail'),
    path('courses/<int:pk>/grades/add/', views.course_grade_add, name='course_grade_add'),
    path('courses/<int:pk>/absences/add/', views.course_absence_add, name='course_absence_add'),
    path('courses/<int:pk>/apply-grade/', views.course_apply_grade, name='course_apply_grade'),
    path('grades/<int:pk>/edit/', views.grade_item_edit, name='grade_item_edit'),
    path('grades/<int:pk>/delete/', views.grade_item_delete, name='grade_item_delete'),
    path('absences/<int:pk>/delete/', views.absence_delete, name='absence_delete'),
    path('courses/<int:pk>/edit/', views.course_edit, name='course_edit'),
    path('courses/<int:pk>/delete/', views.course_delete, name='course_delete'),
    path('schedule/', views.schedule, name='schedule'),
    path('schedule/<int:pk>/edit/', views.class_session_edit, name='class_session_edit'),
    path('schedule/<int:pk>/delete/', views.class_session_delete, name='class_session_delete'),
    path('exams/', views.exam_list, name='exam_list'),
    path('exams/<int:pk>/edit/', views.exam_edit, name='exam_edit'),
    path('exams/<int:pk>/delete/', views.exam_delete, name='exam_delete'),
    path('notes/', views.note_list, name='note_list'),
    path('notes/<int:pk>/', views.note_detail, name='note_detail'),
    path('notes/<int:pk>/edit/', views.note_edit, name='note_edit'),
    path('notes/<int:pk>/delete/', views.note_delete, name='note_delete'),
    path('snippets/', views.snippet_list, name='snippet_list'),
    path('snippets/<int:pk>/', views.snippet_detail, name='snippet_detail'),
    path('snippets/<int:pk>/edit/', views.snippet_edit, name='snippet_edit'),
    path('snippets/<int:pk>/delete/', views.snippet_delete, name='snippet_delete'),
]
