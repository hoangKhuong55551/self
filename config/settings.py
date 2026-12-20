"""
Django settings for Life OS project.
"""
import os
import sys
from datetime import timedelta
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Đọc biến môi trường từ .env (không commit file này, xem .env.example)
load_dotenv(BASE_DIR / '.env')


def env_bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in ('1', 'true', 'yes', 'on')


def env_list(name, default=''):
    return [item.strip() for item in os.environ.get(name, default).split(',') if item.strip()]


DEBUG = env_bool('DJANGO_DEBUG', False)

SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY')
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured('DJANGO_SECRET_KEY phải được đặt khi DJANGO_DEBUG=False')
    SECRET_KEY = 'django-insecure-dev-only-key'

ALLOWED_HOSTS = env_list('DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1' if not DEBUG else '*')
CSRF_TRUSTED_ORIGINS = env_list('DJANGO_CSRF_TRUSTED_ORIGINS')
# Render tự đặt biến này = tên miền của web (vd lifeos.onrender.com)
RENDER_EXTERNAL_HOSTNAME = os.environ.get('RENDER_EXTERNAL_HOSTNAME')
if RENDER_EXTERNAL_HOSTNAME:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)
    CSRF_TRUSTED_ORIGINS.append(f'https://{RENDER_EXTERNAL_HOSTNAME}')

# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # Chặn dò mật khẩu (khoá tạm sau nhiều lần đăng nhập sai)
    'axes',
    # Life OS Apps
    'core.apps.CoreConfig',
    'finance.apps.FinanceConfig',
    'productivity.apps.ProductivityConfig',
    'academic.apps.AcademicConfig',
    'library.apps.LibraryConfig',
    'automation.apps.AutomationConfig',
    'toeic.apps.ToeicConfig',
    'english.apps.EnglishConfig',
    'social.apps.SocialConfig',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    # Phục vụ file tĩnh khi chạy production (không cần nginx)
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    # Custom middleware
    'core.middleware.ContentSecurityPolicyMiddleware',
    'core.middleware.SubscriptionCheckMiddleware',
    # Mạng xã hội: từ chối thân yêu cầu quá lớn, chặn thao tác ghi của tài khoản đang bị khoá tạm
    'social.middleware.SocialGuardMiddleware',
    # Đặt cuối để bắt được mọi lần đăng nhập thất bại
    'axes.middleware.AxesMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'core.context_processors.user_profile_context',
                'core.context_processors.notifications_context',
                'core.context_processors.site_settings',
                'social.context_processors.social_counts',
            ],
            'libraries': {
                'core_tags': 'core.templatetags.core_tags',
            },
            'builtins': [
                'core.templatetags.core_tags',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

# Database: SQLite khi chạy trên máy; đặt DATABASE_URL (Postgres, vd Neon) khi deploy
DATABASE_URL = os.environ.get('DATABASE_URL')
TESTING = 'test' in sys.argv[1:2]
if TESTING:
    # Test không bao giờ chạy trên database thật (kể cả khi .env trỏ vào Neon).
    # Muốn test trên Postgres thì đặt TEST_DATABASE_URL.
    DATABASE_URL = os.environ.get('TEST_DATABASE_URL')
if DATABASE_URL:
    DATABASES = {'default': dj_database_url.parse(
        DATABASE_URL, conn_max_age=60, conn_health_checks=True,
        ssl_require=env_bool('DJANGO_DB_SSL', True),
    )}
    # An toàn cả khi dùng chuỗi kết nối qua pooler (PgBouncer) của Neon
    DATABASES['default']['DISABLE_SERVER_SIDE_CURSORS'] = True
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# Internationalization
LANGUAGE_CODE = 'vi'
TIME_ZONE = 'Asia/Ho_Chi_Minh'
USE_I18N = True
USE_TZ = True

# Static files
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'

# Media files
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'
# File riêng tư (ảnh hoá đơn): không phục vụ qua URL tĩnh, chỉ qua view có kiểm tra quyền
PRIVATE_MEDIA_ROOT = BASE_DIR / 'private_media'

# Nơi lưu file tải lên: 'filesystem' (thư mục media/), 'db' (trong database) hoặc 's3' (bucket S3: Cloudflare R2,
# Supabase Storage...). Hai cách sau dành cho host không có ổ đĩa lâu dài như Render miễn phí. Xem core/storage.py
# Test luôn dùng thư mục tạm, không phụ thuộc .env
FILE_STORAGE = 'filesystem' if TESTING else os.environ.get('DJANGO_FILE_STORAGE', 'filesystem').strip().lower()
if FILE_STORAGE not in ('filesystem', 'db', 's3'):
    raise ImproperlyConfigured("DJANGO_FILE_STORAGE phải là 'filesystem', 'db' hoặc 's3'.")
# Bucket S3. Đặt đủ các biến này trước rồi mới đổi DJANGO_FILE_STORAGE=s3 (lệnh move_files_to_object_storage
# chép file đang nằm trong database sang bucket khi web vẫn còn chạy ở chế độ db).
S3_BUCKET = os.environ.get('DJANGO_S3_BUCKET', '').strip()
S3_ENDPOINT_URL = os.environ.get('DJANGO_S3_ENDPOINT_URL', '').strip()   # bỏ trống = AWS S3
S3_ACCESS_KEY_ID = os.environ.get('DJANGO_S3_ACCESS_KEY_ID', '').strip()
S3_SECRET_ACCESS_KEY = os.environ.get('DJANGO_S3_SECRET_ACCESS_KEY', '').strip()
S3_REGION = os.environ.get('DJANGO_S3_REGION', '').strip() or 'auto'      # R2 dùng 'auto'
S3_CONFIGURED = bool(S3_BUCKET and S3_ACCESS_KEY_ID and S3_SECRET_ACCESS_KEY)
if FILE_STORAGE == 's3' and not S3_CONFIGURED:
    raise ImproperlyConfigured(
        'DJANGO_FILE_STORAGE=s3 cần DJANGO_S3_BUCKET, DJANGO_S3_ACCESS_KEY_ID và DJANGO_S3_SECRET_ACCESS_KEY.')
STORAGES = {
    'default': {'BACKEND': {'db': 'core.storage.DatabaseStorage', 's3': 'core.object_storage.ObjectStorage'}.get(
        FILE_STORAGE, 'django.core.files.storage.FileSystemStorage')},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage' if not DEBUG
                    else 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}

# Khoá bí mật cho đường link /cron/<khoá>/ (máy hẹn giờ gọi vào để gửi nhắc việc, trừ tiền định kỳ)
CRON_SECRET = os.environ.get('DJANGO_CRON_SECRET', '')

# Web Push (thông báo đẩy). Tạo khoá: python manage.py generate_vapid_keys
VAPID_PUBLIC_KEY = os.environ.get('DJANGO_VAPID_PUBLIC_KEY', '')
VAPID_PRIVATE_KEY = os.environ.get('DJANGO_VAPID_PRIVATE_KEY', '')
VAPID_SUBJECT = os.environ.get('DJANGO_VAPID_SUBJECT', 'mailto:admin@lifeos.local')

# Gọi thoại / video (WebRTC). STUN chỉ giúp hai máy tìm địa chỉ của nhau; khi một bên ở sau NAT chặt
# (4G, wifi trường / công ty) thì cần thêm máy chủ TURN để chuyển tiếp tiếng và hình.
# DJANGO_TURN_URLS: danh sách cách nhau bởi dấu phẩy, vd turn:turn.example.com:3478,turns:turn.example.com:5349
# Tên đăng nhập và mật khẩu TURN được gửi xuống trình duyệt của người đang gọi (WebRTC bắt buộc vậy),
# nên hãy dùng một tài khoản TURN riêng cho ứng dụng này.
WEBRTC_ICE_SERVERS = [{'urls': ['stun:stun.l.google.com:19302', 'stun:stun1.l.google.com:19302']}]
TURN_URLS = [url for url in env_list('DJANGO_TURN_URLS') if url.startswith(('turn:', 'turns:'))]
if TURN_URLS:
    WEBRTC_ICE_SERVERS.append({
        'urls': TURN_URLS,
        'username': os.environ.get('DJANGO_TURN_USERNAME', ''),
        'credential': os.environ.get('DJANGO_TURN_CREDENTIAL', ''),
    })
# Trợ lý AI (core/ai.py): đọc ảnh hoá đơn và viết nhận xét tuần bằng Claude. Bỏ trống ANTHROPIC_API_KEY = ẩn
# hẳn các nút AI. Test không bao giờ gọi API thật.
AI_API_KEY = os.environ.get('ANTHROPIC_API_KEY', '').strip()
AI_ENABLED = bool(AI_API_KEY) and not TESTING
AI_MODEL = os.environ.get('DJANGO_AI_MODEL', '').strip() or 'claude-opus-5-5'
# Số lần gọi AI tối đa mỗi người mỗi ngày (chặn việc một tài khoản tiêu hết tiền API)
AI_DAILY_LIMIT = int(os.environ.get('DJANGO_AI_DAILY_LIMIT', '30'))

# Gửi tóm tắt việc trong ngày lúc mấy giờ (giờ địa phương)
REMINDER_DIGEST_HOUR = 7
# Tối Chủ nhật: báo "Tổng kết tuần đã sẵn sàng" kèm nhận xét tự động
WEEKLY_REVIEW_HOUR = 20
REMINDER_MINUTES_BEFORE = 15

# Content-Security-Policy cho các trang HTML (core/middleware.py). Template còn dùng script và style viết
# thẳng trong trang nên phải có 'unsafe-inline'; chính sách này vẫn chặn script từ máy chủ lạ, plugin,
# việc nhúng trang vào khung của site khác, thẻ <base> giả và form gửi dữ liệu ra ngoài.
# Thêm CDN mới vào template thì phải thêm tên miền vào đây.
# DJANGO_CSP: enforce (mặc định) | report (chỉ cảnh báo ở console, không chặn) | off
CSP_MODE = os.environ.get('DJANGO_CSP', 'enforce').strip().lower()
CONTENT_SECURITY_POLICY = '; '.join([
    "default-src 'self'",
    "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net",
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com",
    "font-src 'self' data: https://cdn.jsdelivr.net https://fonts.gstatic.com",
    "img-src 'self' data: blob: https:",
    "media-src 'self' data: blob:",
    "connect-src 'self' https://cdn.jsdelivr.net",
    "worker-src 'self'",
    "manifest-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])

# Default primary key field type
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Auth settings
AUTHENTICATION_BACKENDS = [
    'axes.backends.AxesStandaloneBackend',
    'django.contrib.auth.backends.ModelBackend',
]

# django-axes: sai 5 lần (cùng username + IP) thì khoá 15 phút; đăng nhập đúng sẽ reset bộ đếm
AXES_FAILURE_LIMIT = int(os.environ.get('DJANGO_LOGIN_FAILURE_LIMIT', '5'))
AXES_COOLOFF_TIME = timedelta(minutes=int(os.environ.get('DJANGO_LOGIN_COOLOFF_MINUTES', '15')))
AXES_LOCKOUT_PARAMETERS = [['username', 'ip_address']]
AXES_RESET_ON_SUCCESS = True
AXES_LOCKOUT_TEMPLATE = 'registration/locked_out.html'
# Sau reverse proxy (nginx, Render...) IP thật nằm trong X-Forwarded-For
AXES_IPWARE_META_PRECEDENCE_ORDER = ['HTTP_X_FORWARDED_FOR', 'REMOTE_ADDR'] if env_bool('DJANGO_BEHIND_PROXY') else ['REMOTE_ADDR']

# Trừ tiền subscription đến hạn ngay khi user mở trang (tiện khi không có cron).
# Có cron chạy `manage.py process_subscriptions` mỗi ngày thì đặt False.
CHARGE_SUBSCRIPTIONS_ON_REQUEST = env_bool('DJANGO_CHARGE_SUBSCRIPTIONS_ON_REQUEST', True)

# Tắt để chỉ mình bạn dùng (tạo tài khoản bằng `createsuperuser`), tránh người lạ tự đăng ký
ALLOW_REGISTRATION = env_bool('DJANGO_ALLOW_REGISTRATION', True)

# Đường dẫn trang admin — nên đổi sang chuỗi khó đoán khi deploy
ADMIN_URL = os.environ.get('DJANGO_ADMIN_URL', 'admin/').strip('/') + '/'

# Email (dùng cho "Quên mật khẩu"). Đặt DJANGO_EMAIL_HOST cùng tài khoản SMTP thì luồng đặt lại mật khẩu
# được bật; không đặt thì khi DEBUG email in ra cửa sổ dòng lệnh, còn khi chạy thật link "Quên mật khẩu"
# bị ẩn hẳn (thà không có còn hơn hứa gửi một email không bao giờ tới).
EMAIL_HOST = os.environ.get('DJANGO_EMAIL_HOST', '').strip()
if EMAIL_HOST:
    EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
    EMAIL_PORT = int(os.environ.get('DJANGO_EMAIL_PORT', '587'))
    EMAIL_HOST_USER = os.environ.get('DJANGO_EMAIL_USER', '')
    EMAIL_HOST_PASSWORD = os.environ.get('DJANGO_EMAIL_PASSWORD', '')
    # Cổng 465 dùng SSL ngay từ đầu; các cổng khác (587, 2525) nâng cấp bằng STARTTLS
    EMAIL_USE_SSL = EMAIL_PORT == 465
    EMAIL_USE_TLS = not EMAIL_USE_SSL and env_bool('DJANGO_EMAIL_USE_TLS', True)
    EMAIL_TIMEOUT = 10
else:
    EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'
DEFAULT_FROM_EMAIL = os.environ.get('DJANGO_EMAIL_FROM', '').strip() or 'Life OS <no-reply@localhost>'
PASSWORD_RESET_ENABLED = bool(EMAIL_HOST) or DEBUG or TESTING
# Link đặt lại mật khẩu hết hạn sau 2 giờ (mặc định của Django là 3 ngày)
PASSWORD_RESET_TIMEOUT = 60 * 60 * 2

LOGIN_URL = '/accounts/login/'
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/accounts/login/'

# Cache trong bộ nhớ tiến trình (đủ cho 1 server; khi chạy nhiều worker nên đổi sang Redis)
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'lifeos',
    }
}

# Băm mật khẩu nhanh khi chạy test (không dùng cho môi trường thật)
if TESTING:
    PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
    # Client.login() trong test không truyền request nên tắt axes; test khoá đăng nhập tự bật lại
    AXES_ENABLED = False
    # DB test rollback sau mỗi test nhưng cache thì không, nên tắt cache để test không ảnh hưởng nhau
    CACHES = {'default': {'BACKEND': 'django.core.cache.backends.dummy.DummyCache'}}
    # Test không cần collectstatic: bỏ cảnh báo thiếu thư mục staticfiles của whitenoise
    import warnings
    warnings.filterwarnings('ignore', message='No directory at')

# Bảo mật khi chạy production (DEBUG=False)
if not DEBUG:
    SESSION_COOKIE_SECURE = env_bool('DJANGO_SECURE_COOKIES', True)
    CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
    SECURE_SSL_REDIRECT = env_bool('DJANGO_SSL_REDIRECT', False)
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SECURE_HSTS_SECONDS = int(os.environ.get('DJANGO_HSTS_SECONDS', '0'))
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = 'DENY'
