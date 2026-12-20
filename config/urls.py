"""
Life OS - Root URL Configuration
"""
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static

from django.views.generic import RedirectView

from core import views_auth, views_deploy

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    # Quên mật khẩu: trang riêng của Life OS, đặt trước để thay các trang mặc định của Django
    path('accounts/password_reset/', views_auth.PasswordResetRequestView.as_view(), name='password_reset'),
    path('accounts/password_reset/done/', views_auth.PasswordResetDoneView.as_view(), name='password_reset_done'),
    path('accounts/reset/<uidb64>/<token>/', views_auth.PasswordResetConfirmView.as_view(),
         name='password_reset_confirm'),
    path('accounts/reset/done/', views_auth.PasswordResetCompleteView.as_view(), name='password_reset_complete'),
    # Đổi mật khẩu nằm trong trang Cài đặt
    path('accounts/password_change/', RedirectView.as_view(url='/me/settings/#password'), name='password_change'),
    path('accounts/', include('django.contrib.auth.urls')),
    path('', include('core.urls', namespace='core')),
    path('finance/', include('finance.urls', namespace='finance')),
    path('productivity/', include('productivity.urls', namespace='productivity')),
    path('academic/', include('academic.urls', namespace='academic')),
    path('auto/', include('automation.urls', namespace='automation')),
    path('library/', include('library.urls', namespace='library')),
    path('toeic/', include('toeic.urls', namespace='toeic')),
    path('english/', include('english.urls', namespace='english')),
    path('social/', include('social.urls', namespace='social')),
    path('cron/<path:secret>/', views_deploy.cron_run, name='cron_run'),
]

if settings.FILE_STORAGE == 'db':
    # Ảnh lưu trong database (host không có ổ đĩa lâu dài)
    urlpatterns += [path(settings.MEDIA_URL.lstrip('/') + '<path:name>', views_deploy.db_media, name='db_media')]
elif settings.FILE_STORAGE == 's3':
    # Ảnh lưu trong bucket S3: bucket đóng kín, web đứng giữa đọc ra rồi trả cho trình duyệt
    urlpatterns += [path(settings.MEDIA_URL.lstrip('/') + '<path:name>', views_deploy.s3_media, name='s3_media')]
elif settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

admin.site.site_header = '🚀 Life OS - Admin Panel'
admin.site.site_title = 'Life OS Admin'
admin.site.index_title = 'Quản lý hệ thống Life OS'
