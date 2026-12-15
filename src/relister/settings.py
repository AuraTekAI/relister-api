from pathlib import Path

import os
import json

import environ
from datetime import timedelta

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()

env_file_path = BASE_DIR / '.env'
if not env_file_path.exists():
    raise ValueError(f"\n\n----> .env file does not exists. Please create .env file in this directory ({BASE_DIR}).\n\n")

environ.Env.read_env(os.path.join(BASE_DIR, '.env'), overwrite=True)

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = env("DEBUG")
if DEBUG == 'True':
    DEBUG = True
else:
    DEBUG = False



# Application definition
INSTALLED_APPS = [
    # Daphne must come first so `runserver` uses the ASGI/Channels server
    # (enables websockets in development). Production runs daphne/uvicorn directly.
    "daphne",

    # Pre installed apps
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",

    # User defined apps
    'accounts',
    'VehicleListing',
    'payments',
    'zip_manager',
    'extension_logs',
    'team_alerts',
    'blog',

    # Third party apps
    "django_celery_beat",
    "rest_framework",
    "corsheaders",
    "drf_yasg",
    'rest_framework_simplejwt',
    'rest_framework_simplejwt.token_blacklist',
    'django_filters',
    "channels",

]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "relister.urls"
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(days=env.int('ACCESS_TOKEN_LIFETIME_DAYS', default=1)),
    "REFRESH_TOKEN_LIFETIME": timedelta(weeks=env.int('REFRESH_TOKEN_LIFETIME_WEEKS', default=2)),
    "ROTATE_REFRESH_TOKENS": True,
}
REST_FRAMEWORK = {
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    "UNAUTHENTICATED_USER": None,
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    "DEFAULT_VERSIONING_CLASS": "rest_framework.versioning.NamespaceVersioning",
    "DEFAULT_PAGINATION_CLASS": "utils.custom_pagination.CustomPageNumberPagination",
    "PAGE_SIZE": 100,
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.OrderingFilter",
        "rest_framework.filters.SearchFilter",
    ],
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "20/minute",
        "user": "200/minute",
        "login": "5/minute",
        "register": "10/hour",
        "password_reset": "5/hour",
    },
}
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / 'templates'],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "relister.wsgi.application"


# Database
# https://docs.djangoproject.com/en/5.1/ref/settings/#databases

# USE_SQLITE = env('USE_SQLITE')
# if USE_SQLITE == 'True':
#     DATABASES = {
#         'default' : {
#             'ENGINE': 'django.db.backends.sqlite3',
#             'NAME': BASE_DIR / 'db.sqlite3',
#         }
#     }
# else:
DATABASES = {
    'default' : {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': env('POSTGRES_DB'),
        'USER': env('POSTGRES_USER'),
        'PASSWORD': env('POSTGRES_PASSWORD'),
        'HOST': env('DB_HOST'),
        'PORT': env('DB_PORT')
    }
}

CACHES = {
    'default': {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": env("REDIS_URL") + env("REDIS_DB"),
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient"
        }
    }
}




# Password validation
# https://docs.djangoproject.com/en/5.1/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",},
]


# Internationalization
# https://docs.djangoproject.com/en/5.1/topics/i18n/

LANGUAGE_CODE = "en-us"

USE_I18N = True
TIME_ZONE = 'Australia/Perth'
USE_TZ = True

ZENROWS_API_KEY = env('ZENROWS_API_KEY')

STRIPE_SECRET_KEY = env('STRIPE_SECRET_KEY')
STRIPE_PUBLISHABLE_KEY = env('STRIPE_PUBLISHABLE_KEY')
STRIPE_WEBHOOK_SECRET = env('STRIPE_WEBHOOK_SECRET')
STRIPE_SUCCESS_URL = env('STRIPE_SUCCESS_URL')
STRIPE_CANCEL_URL = env('STRIPE_CANCEL_URL')
FRONTEND_URL = env('FRONTEND_URL', default='http://localhost:3000')


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.1/howto/static-files/

STATIC_URL = "static/"
STATICFILES_DIRS = [
    BASE_DIR / 'static',
]
STATIC_ROOT = BASE_DIR / 'staticfiles'

# Default primary key field type
# https://docs.djangoproject.com/en/5.1/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


PARENT_DIR = os.path.dirname(BASE_DIR)


SWAGGER_SETTINGS = {
'SECURITY_DEFINITIONS': {
 'Bearer':{
    'type':'apiKey',
    'name':'Authorization',
    'in':'header'
  }
 }
}
AUTH_USER_MODEL = "accounts.User"

ALLOWED_HOSTS = env('ALLOWED_HOSTS').split(',')
CSRF_TRUSTED_ORIGINS = env('CSRF_TRUSTED_ORIGINS').split(',')

SECRET_KEY = env("SECRET_KEY")

ENVIRONMENT = env("ENVIRONMENT")



CELERY_ENABLED = env('CELERY_ENABLED')
if CELERY_ENABLED == 'True' or CELERY_ENABLED == 'true':
    CELERY_ENABLED = True
else:
    CELERY_ENABLED = False

CELERY_BROKER_URL = env('CELERY_BROKER_URL')
CELERY_RESULT_BACKEND = env('CELERY_RESULT_BACKEND')

CELERY_TIMEZONE = env('CELERY_TIMEZONE')

REDIS_HOST = env('REDIS_HOST')
REDIS_PORT = env('REDIS_PORT')
REDIS_DB = env('REDIS_DB')
REDIS_PASSWORD = env('REDIS_PASSWORD', default='')  # local Redis has no password (see CHANNELS comment below)
REDIS_URL = env('REDIS_URL')

# CORS Settings
CORS_ALLOW_ALL_ORIGINS = DEBUG  # Only allow all origins in development
# The Chrome extension calls the API from a chrome-extension://<id> origin. With
# DEBUG=False, CORS_ALLOW_ALL_ORIGINS is False, so that origin gets no
# Access-Control-Allow-Origin header and the browser blocks the response — the
# extension then reports "Network error". Allow any chrome-extension origin so the
# extension works in production/testing builds too.
CORS_ALLOWED_ORIGIN_REGEXES = [r"^chrome-extension://.*$"]
CORS_ALLOW_CREDENTIALS = True
CORS_ALLOWED_ORIGINS = env.list('CORS_ALLOWED_ORIGINS', default=[
    "http://localhost:3000",
    "http://127.0.0.1:3000",
])

# Optional: If you need to allow specific HTTP methods
CORS_ALLOW_METHODS = [
    "DELETE",
    "GET",
    "OPTIONS",
    "PATCH",
    "POST",
    "PUT",
]

# ── Channels (websocket real-time extension control) ──────────────────────────
# The ASGI app (relister.asgi.application) wraps Django's HTTP handler with a
# websocket router. The channel layer uses the same Redis that Celery/cache use,
# on a dedicated DB index so control messages never collide with other keys.
ASGI_APPLICATION = "relister.asgi.application"
# Connect the channel layer EXACTLY like the cache does — via REDIS_URL, a plain
# redis:// URL with NO auth. The local Redis has no password (cache/Celery use
# REDIS_URL, not REDIS_PASSWORD); passing REDIS_PASSWORD here made every WS
# connect fail with "AUTH called without any password configured". A dedicated DB
# index (default 3) keeps control-channel keys isolated from cache/Celery.
CHANNELS_REDIS_URL = REDIS_URL.rstrip("/") + "/" + str(env.int("CHANNELS_REDIS_DB", default=3))
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            "hosts": [CHANNELS_REDIS_URL],
        },
    },
}

# Optional: If you need to allow specific headers
CORS_ALLOW_HEADERS = [
    "accept",
    "accept-encoding",
    "authorization",
    "content-type",
    "dnt",
    "origin",
    "user-agent",
    "x-csrftoken",
    "x-requested-with",
]


IMAGES_DIR = os.path.join(os.path.dirname(__file__), '..', 'static', 'images')
# Logging configuration
LOG_DIR = os.path.join(PARENT_DIR, 'logs')
# Ensure the log directory exists
if not os.path.exists(LOG_DIR):
    os.makedirs(LOG_DIR)  # Create the directory if it doesn't exist

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '{levelname} {asctime} {module} {message}',
            'style': '{',
        },
        'simple': {
            'format': '{levelname} {message}',
            'style': '{',
        }
    },
    'handlers': {
        'console': {
            'level': 'INFO',
            'class': 'logging.StreamHandler',
            'formatter': 'simple'
        },
        'gumtree_file': {
            'level': 'DEBUG',
            'class': 'logging.FileHandler',
            'filename': os.path.join(LOG_DIR, 'gumtree_listing.log'),
            'formatter': 'verbose'
        },
        'facebook_file': {
            'level': 'DEBUG',
            'class': 'logging.FileHandler',
            'filename': os.path.join(LOG_DIR, 'facebook_listing.log'),
            'formatter': 'verbose'
        },
        'facebook_listing_cronjob_file': {
            'level': 'DEBUG',
            'class': 'logging.FileHandler',
            'filename': os.path.join(LOG_DIR, 'facebook_listing_cronjob.log'),
            'formatter': 'verbose'
        },
        'relister_views_file': {
            'level': 'DEBUG',
            'class': 'logging.FileHandler',
            'filename': os.path.join(LOG_DIR, 'relister_views.log'),
            'formatter': 'verbose'
        },
        'custom_domain_file': {
            'level': 'DEBUG',
            'class': 'logging.FileHandler',
            'filename': os.path.join(LOG_DIR, 'custom_domain_listing.log'),
            'formatter': 'verbose'
        },
    },
    'loggers': {
        'gumtree': {
            'handlers': ['console', 'gumtree_file'],
            'level': 'DEBUG',
            'propagate': False
        },
        'facebook': {
            'handlers': ['console', 'facebook_file'],
            'level': 'DEBUG',
            'propagate': False
        },
        'facebook_listing_cronjob': {
            'handlers': ['console', 'facebook_listing_cronjob_file'],
            'level': 'DEBUG',
            'propagate': False
        },
        'relister_views': {
            'handlers': ['console', 'relister_views_file'],
            'level': 'DEBUG',
            'propagate': False
        },
        'custom_domain': {
            'handlers': ['console', 'custom_domain_file'],
            'level': 'DEBUG',
            'propagate': False
        },
    }
}


# ── AWS S3 (zip_manager) ────────────────────────────────────────────────────
AWS_ACCESS_KEY_ID = env('AWS_ACCESS_KEY_ID', default='')
AWS_SECRET_ACCESS_KEY = env('AWS_SECRET_ACCESS_KEY', default='')
AWS_S3_REGION_NAME = env('AWS_S3_REGION_NAME', default='ap-southeast-2')
AWS_STORAGE_BUCKET_NAME = env('AWS_STORAGE_BUCKET_NAME', default='')
AWS_S3_ZIP_PREFIX = env('AWS_S3_ZIP_PREFIX', default='zip-files/')
AWS_S3_PRESIGNED_URL_EXPIRY = env.int('AWS_S3_PRESIGNED_URL_EXPIRY', default=3600)
# ─────────────────────────────────────────────────────────────────────────────

# ── Vehicle image hosting pipeline (VehicleListing.image_pipeline) ─────────
# Its own bucket/credentials, each defaulting to the shared AWS settings above
# so nothing changes for a deployment that doesn't set them.
#
# These exist because the pipeline originally read AWS_STORAGE_BUCKET_NAME
# directly — the same variable zip_manager serves the browser-extension zips
# from. Pointing that at an image bucket would have made every extension
# download 404, so the two subsystems get independent config instead of being
# separated only by an S3 prefix.
AWS_VEHICLE_IMAGE_BUCKET = env('AWS_VEHICLE_IMAGE_BUCKET', default=AWS_STORAGE_BUCKET_NAME)
AWS_VEHICLE_IMAGE_ACCESS_KEY_ID = env('AWS_VEHICLE_IMAGE_ACCESS_KEY_ID', default=AWS_ACCESS_KEY_ID)
AWS_VEHICLE_IMAGE_SECRET_ACCESS_KEY = env('AWS_VEHICLE_IMAGE_SECRET_ACCESS_KEY', default=AWS_SECRET_ACCESS_KEY)
AWS_VEHICLE_IMAGE_REGION = env('AWS_VEHICLE_IMAGE_REGION', default=AWS_S3_REGION_NAME)
AWS_S3_VEHICLE_IMAGE_PREFIX = env('AWS_S3_VEHICLE_IMAGE_PREFIX', default='vehicle-images/')
# CloudFront distribution domain fronting the bucket (e.g. d123abc.cloudfront.net
# or a custom domain like images.autorelister.com.au). Left blank in dev to fall
# back to a direct virtual-hosted S3 URL; set in production.
AWS_CLOUDFRONT_DOMAIN = env('AWS_CLOUDFRONT_DOMAIN', default='')
# When True (and no CloudFront distribution is configured), public_url_for
# signs each S3 image URL instead of emitting a bare virtual-hosted one.
#
# NOTE ON WHY THIS IS OPTIONAL: the vehicle-images prefix is in fact already
# publicly readable and already serves CORS `Access-Control-Allow-Origin: *`
# — verified 2026-08-19 by fetching a real object unsigned from an off-origin
# request: HTTP 200, image/jpeg, with the CORS headers present. An earlier
# note in this file claimed the bucket denied anonymous reads based on a 403
# from s3.../vehicle-images/<nonexistent-key>; that was a false signal. S3
# answers 403 rather than 404 for a missing key whenever the caller lacks
# s3:ListBucket, so a 403 there says nothing about whether real objects are
# readable. They are.
#
# Signing is kept on anyway because it is correct regardless of what the
# bucket policy says, so a future policy tightening can't silently break
# publishing. Set VEHICLE_IMAGE_PRESIGN_URLS=False to go back to plain
# unsigned URLs (no code change needed) — verified to work today.
VEHICLE_IMAGE_PRESIGN_URLS = env.bool('VEHICLE_IMAGE_PRESIGN_URLS', default=True)
# Lifetime of those presigned URLs. Must comfortably outlast the gap between
# the extension fetching a listing from the API and finishing its Facebook
# upload — a bulk relist run works through its queue for hours, and an expired
# URL would surface as a silently dropped photo. 12h is generous for that and
# still far short of a link being worth passing around. SigV4 caps this at 7 days.
VEHICLE_IMAGE_PRESIGNED_URL_TTL = env.int('VEHICLE_IMAGE_PRESIGNED_URL_TTL', default=12 * 60 * 60)
# Max width in px for each generated WebP variant. Keys must stay exactly
# 'thumbnail'/'medium'/'large' — image_pipeline.get_or_create_ready_hosted_image
# indexes the render result by these names.
VEHICLE_IMAGE_SIZES = {'thumbnail': 320, 'medium': 800, 'large': 1600}
VEHICLE_IMAGE_WEBP_QUALITY = env.int('VEHICLE_IMAGE_WEBP_QUALITY', default=82)
# Quality for the FB-safe JPEG upload variant the extension re-uploads to
# Facebook Marketplace (WebP is rejected there). Slightly higher than the WebP
# quality since JPEG is less efficient at the same perceptual quality.
VEHICLE_IMAGE_UPLOAD_JPEG_QUALITY = env.int('VEHICLE_IMAGE_UPLOAD_JPEG_QUALITY', default=85)
# mode=auto (see image_pipeline.download_image_bytes) can escalate a blocked
# request to premium/residential proxies or JS rendering server-side before
# answering, which takes longer than a plain proxied fetch — 20s was tuned for
# the latter and was at risk of timing out an escalated request.
VEHICLE_IMAGE_DOWNLOAD_TIMEOUT = env.int('VEHICLE_IMAGE_DOWNLOAD_TIMEOUT', default=35)
# Celery per-task rate limit for process_vehicle_listing_image_task — throttles
# how fast we hit Gumtree/dealer sites for image downloads regardless of how
# many listings get scraped at once.
VEHICLE_IMAGE_DOWNLOAD_RATE_LIMIT = env('VEHICLE_IMAGE_DOWNLOAD_RATE_LIMIT', default='60/m')
# When True, the Chrome extension's publish payload serves our own
# S3/CloudFront-hosted copy of each processed photo instead of proxying the
# full-size dealer original through custom_domain_image_proxy — this keeps the
# worker-pinning proxy off the publish hot path and fixes PARTIAL_IMAGE_UPLOAD
# drops for custom-domain dealers.
#
# The pipeline now stores an FB-safe JPEG upload variant (HostedImage.upload_image)
# that _resolve_extension_images serves; images without it yet fall back to the
# proxy automatically.
#
# DEFAULT TRUE: the staged rollout is complete, so custom-domain dealers
# (carsforsale/virtualyard, DNA, Buckingham, easyvehicles) now publish our own
# S3 copy — the same path Gumtree listings already take. Previously this was
# False, which meant the publish-time ingest uploaded every photo to S3 and the
# extension was then handed the raw dealer URL anyway, discarding the upload.
#
# Requires `manage.py backfill_upload_variants` to have run: a photo hosted
# before the upload variant existed serves upload_url() -> None, falls back to
# the proxy, and holds `images_ready` False — which the extension's publish
# guard waits on. Photos ingested by the current lazy pipeline always get the
# variant, so this only affects images hosted before that change.
#
# Set EXTENSION_USE_HOSTED_IMAGES=False in the env to instantly revert to the
# old proxy-everything path (no code deploy needed).
EXTENSION_USE_HOSTED_IMAGES = env.bool('EXTENSION_USE_HOSTED_IMAGES', default=True)

# Lazy image pipeline (default): scraping only records image slots — the
# actual download + S3 upload for a listing's photos is deferred until that
# ONE listing is about to be published (extension hits
# /api/vehicle-listing/listing/<id>/images-status/, which queues its ingest).
# Prevents a scrape of 50 products × 20 photos from storing ~1,000 images
# upfront for listings that may never be published. Set True to restore the
# old eager behaviour (enqueue every photo at scrape time) — env-only flip,
# no code deploy needed.
IMAGE_INGEST_ON_SCRAPE = env.bool('IMAGE_INGEST_ON_SCRAPE', default=False)

# ── TEMPORARY: bypass the S3 hosted-image pipeline for Gumtree listings ────
# For testing, Gumtree-sourced listings skip HostedImage/VehicleListingImage
# ingestion entirely: no download/convert/upload Celery work runs for new
# Gumtree scrapes, and every read path (extension publish payload + public
# storefront) serves the original scraped Gumtree URL straight through
# instead of a HostedImage/S3 copy — including for listings that already have
# hosted rows from before this flag was flipped on.
#
# Custom-domain dealer listings are untouched by this flag; they keep using
# the hosted pipeline exactly as before (their images still need CORS
# proxying/hosting that Gumtree's own CDN doesn't require).
#
# This does NOT delete or disable the HostedImage/VehicleListingImage models,
# the image_pipeline module, or its Celery tasks — it only short-circuits the
# call sites that invoke them for Gumtree. Set BYPASS_GUMTREE_IMAGE_HOSTING=False
# in the env (no code changes needed) to fully restore the S3-backed pipeline
# for Gumtree.
#
# DEFAULT FALSE as of the presigned-URL change: Gumtree listings use the S3
# pipeline again.
#
# This flag defaulted True only because the images bucket blocks anonymous
# reads — an anonymous GET to
# official-relister-image-storage.s3.ap-southeast-2.amazonaws.com returns
# 403 AccessDenied, not 404 NoSuchKey — so a hosted photo rendered as a broken
# <img> on the extension's home page and, less visibly, could not be uploaded
# to Facebook either (the extension fetches each URL itself from the Facebook
# tab). public_url_for now issues presigned GET URLs instead of bare
# virtual-hosted ones, so both of those work without a bucket policy change or
# a CloudFront distribution, and the bypass is no longer needed.
#
# With it off, _resolve_gumtree_hosted_only_images resolves each photo
# per-slot: the raw Gumtree URL shows on the home page the moment a listing is
# scraped, and each photo switches to its S3 copy as the async pipeline
# finishes it — which is the URL the extension then uploads to Facebook.
# Set BYPASS_GUMTREE_IMAGE_HOSTING=True in the env to fall back to serving raw
# Gumtree URLs everywhere again (no code change needed).
BYPASS_GUMTREE_IMAGE_HOSTING = env.bool('BYPASS_GUMTREE_IMAGE_HOSTING', default=False)
# When True, the EasyVehicles adapter checks each gallery photo while parsing
# and, for any full-size URL that isn't serving, stores the slide's displayed
# (640x480) rendition instead.
#
# On by default because the dealer's full-size bucket is unreliable in a way
# that stops listings publishing at all: measured 2026-07-29, 5 of 23 full-size
# photos serving on one listing, 7 of 20 and 8 of 17 on others — while the
# displayed rendition was 20 of 20 and 17 of 17 on those same pages. Below 15
# fetchable photos the extension aborts the publish outright, so a lower-
# resolution photo is strictly better than no listing.
#
# The cost is one request per photo at parse time (~1.4s each against this
# dealer's CDN). Set False to skip the check and store whatever the page lists,
# accepting that some listings will not publish.
EASYVEHICLES_VERIFY_IMAGE_URLS = env.bool('EASYVEHICLES_VERIFY_IMAGE_URLS', default=True)
# ─────────────────────────────────────────────────────────────────────────────

EMAIL_BACKEND = 'relister.email_backend.FlashpostEmailBackend'
DEFAULT_FROM_EMAIL = env('DEFAULT_FROM_EMAIL', default='hello@autorelister.com.au')
FLASHPOST_API_URL = env('FLASHPOST_API_URL')
FLASHPOST_API_KEY = env('FLASHPOST_API_KEY')
# Compatibility alias — accounts/views.py, payments/tasks.py, VehicleListing/utils.py
# all import EMAIL_HOST_USER by name; this alias keeps them working without any changes.
EMAIL_HOST_USER = DEFAULT_FROM_EMAIL
MAX_RETRIES_ATTEMPTS = int(env('MAX_RETRIES_ATTEMPTS'))
ADMIN_EMAIL = env('ADMIN_EMAIL')
TECH_SUPPORT_EMAIL = env('TECH_SUPPORT_EMAIL')

# ── Central alert sender (team_alerts/alerting.py) ───────────────────────────
# Every monitoring email goes through raise_alert / resolve_alert: first
# occurrence immediately, a reminder only if still failing after
# ALERT_REMIND_HOURS, and one [RESOLVED] email when fixed. Two recipient lists:
#   ADMIN_ONLY      Gumtree, Facebook, restricted / checkpoint / logged-out alerts
#   ADMIN_AND_TEAM  website, database, Redis, disk, backups, email + image
#                 storage, scheduled tasks (and ZenRows credits)
# support@autorelister.com.au is dropped automatically (Flashpost rejects it).
ALERT_REMIND_HOURS = env.float('ALERT_REMIND_HOURS', default=24)
# Hysteresis: [RESOLVED] goes out only once the issue has not been raised for
# this long, so a check that flaps between runs sends one [ALERT], not a pair
# of emails per run. 0 disables it.
ALERT_RESOLVE_GRACE_MINUTES = env.float('ALERT_RESOLVE_GRACE_MINUTES', default=10)
ALERT_STATE_FILE = env('ALERT_STATE_FILE', default=os.path.join(LOG_DIR, 'alert_state.json'))
# Fallback transport for alerts ABOUT Flashpost (403 sending suspended, 422
# recipient suppressed, network errors): Amazon SES in admin's AWS account.
# The SES sender address must be verified in that account.
ALERT_FALLBACK_SES_REGION = env('ALERT_FALLBACK_SES_REGION', default='')
ALERT_FALLBACK_SES_ACCESS_KEY_ID = env('ALERT_FALLBACK_SES_ACCESS_KEY_ID', default='')
ALERT_FALLBACK_SES_SECRET_ACCESS_KEY = env('ALERT_FALLBACK_SES_SECRET_ACCESS_KEY', default='')
ALERT_FALLBACK_SES_FROM_EMAIL = env('ALERT_FALLBACK_SES_FROM_EMAIL', default='')
# ── RDS backup monitoring (team_alerts/rds_monitor.py, via Beat) ─────────────
# Latest restorable time of the Sydney database and the Melbourne copy; alerts
# ADMIN_AND_TEAM when either is more than MAX_LAG_MINUTES behind now. Uses a
# DEDICATED read-only IAM user (rds:Describe* only) — never the S3 app key.
# RDS_MONITOR_DATABASES: "name=region=db-instance-identifier", comma separated.
RDS_MONITOR_ACCESS_KEY_ID = env('RDS_MONITOR_ACCESS_KEY_ID', default='')
RDS_MONITOR_SECRET_ACCESS_KEY = env('RDS_MONITOR_SECRET_ACCESS_KEY', default='')
RDS_MONITOR_DATABASES = env.list('RDS_MONITOR_DATABASES', default=[])
RDS_MONITOR_MAX_LAG_MINUTES = env.int('RDS_MONITOR_MAX_LAG_MINUTES', default=60)
RDS_MONITOR_INTERVAL_MINUTES = env.int('RDS_MONITOR_INTERVAL_MINUTES', default=30)
# Weekly "[TEST]" email to BOTH lists (Beat task Weekly_Alert_Test_Email).
ALERT_WEEKLY_TEST_DAY = env('ALERT_WEEKLY_TEST_DAY', default='mon')   # cron day_of_week
ALERT_WEEKLY_TEST_HOUR = env.int('ALERT_WEEKLY_TEST_HOUR', default=9)  # UTC

# Monthly reliability report (Beat task monthly_report_of_relister): one
# ADMIN_ONLY email on the 1st covering the PREVIOUS calendar month. Hour only —
# the day is fixed to the 1st so the reported month is always complete.
MONTHLY_REPORT_HOUR = env.int('MONTHLY_REPORT_HOUR', default=7)
# Detail cards are written only for dealers with something to report, capped at
# this many: Gmail clips a message over ~102 KB and hides the rest, and every
# dealer still appears in the summary table.
MONTHLY_REPORT_MAX_DETAIL = env.int('MONTHLY_REPORT_MAX_DETAIL', default=25)

# ── Host-level server monitoring (team_alerts/host_monitor.py, via Beat) ──────
# Disk + memory of the SERVER (not the container). All tunable from .env.
# Alerts go to ADMIN_AND_TEAM through the central sender.
HOST_MONITOR_INTERVAL_MINUTES = env.int('HOST_MONITOR_INTERVAL_MINUTES', default=5)
HOST_MONITOR_DISK_WARN_PCT = env.int('HOST_MONITOR_DISK_WARN_PCT', default=80)
HOST_MONITOR_DISK_CRIT_PCT = env.int('HOST_MONITOR_DISK_CRIT_PCT', default=90)
HOST_MONITOR_MEMORY_LOW_MB = env.int('HOST_MONITOR_MEMORY_LOW_MB', default=300)
HOST_MONITOR_MEMORY_LOW_MINUTES = env.int('HOST_MONITOR_MEMORY_LOW_MINUTES', default=10)
# Mount the host root into the worker (`- /:/host:ro`) so /host is the real server disk.
HOST_MONITOR_DISK_PATHS = env.list('HOST_MONITOR_DISK_PATHS', default=['/host', '/'])
HOST_MONITOR_STATE_FILE = env('HOST_MONITOR_STATE_FILE', default=os.path.join(LOG_DIR, 'host_monitor_state.json'))
# ── Scheduled-task monitoring (team_alerts/schedule_monitor.py, via Beat) ────
# Watches the Beat tasks below via PeriodicTask.last_run_at; alerts ADMIN_AND_TEAM
# when one has not run by its schedule + grace. Replaces the queue-backlog alert.
ADMIN_AND_TEAM = env.list('ADMIN_AND_TEAM', default=['autorelister@gmail.com'])
SCHEDULE_MONITOR_INTERVAL_MINUTES = env.int('SCHEDULE_MONITOR_INTERVAL_MINUTES', default=60)
SCHEDULE_MONITOR_GRACE_MINUTES = env.int('SCHEDULE_MONITOR_GRACE_MINUTES', default=120)
SCHEDULE_MONITOR_TASK_NAMES = env.list('SCHEDULE_MONITOR_TASK_NAMES', default=[
    'Check_Gumtree_Profile_Re-Listings',
    'Check_Custom_Domain_Profile_Re-Listings',
    'Check_Trial_Expiry',
    'Check_Subscription_Renewal_Warnings',
    'Mark_Overdue_Invoices',
    'Report_Listing_Overage_Usage',
    'Clean_30_days_Old_logs',
])
SCHEDULE_MONITOR_STATE_FILE = env('SCHEDULE_MONITOR_STATE_FILE', default=os.path.join(LOG_DIR, 'schedule_monitor_state.json'))

# ── ZenRows credit monitoring (team_alerts/zenrows_monitor.py) ──────────────
# Usage is read from ZenRows' subscription endpoint daily; once usage reaches
# ELEVATED_FROM_PCT the check runs every ELEVATED_INTERVAL_HOURS instead.
# Alerts (to ADMIN_AND_TEAM): WARN_PCT, CRIT_PCT, and a run-out projection when
# the current rate exhausts credits before the renewal date. A 402 from any
# scraper call alerts immediately (repeats handled by the central sender).
ZENROWS_USAGE_URL = env('ZENROWS_USAGE_URL', default='https://api.zenrows.com/v1/subscriptions/self/details')
ZENROWS_MONITOR_INTERVAL_HOURS = env.int('ZENROWS_MONITOR_INTERVAL_HOURS', default=24)
ZENROWS_MONITOR_ELEVATED_INTERVAL_HOURS = env.int('ZENROWS_MONITOR_ELEVATED_INTERVAL_HOURS', default=3)
ZENROWS_MONITOR_ELEVATED_FROM_PCT = env.int('ZENROWS_MONITOR_ELEVATED_FROM_PCT', default=80)
ZENROWS_MONITOR_WARN_PCT = env.int('ZENROWS_MONITOR_WARN_PCT', default=80)
ZENROWS_MONITOR_CRIT_PCT = env.int('ZENROWS_MONITOR_CRIT_PCT', default=95)
ZENROWS_MONITOR_PROJECTION_MIN_ELAPSED_PCT = env.int('ZENROWS_MONITOR_PROJECTION_MIN_ELAPSED_PCT', default=10)
ZENROWS_MONITOR_STATE_FILE = env('ZENROWS_MONITOR_STATE_FILE', default=os.path.join(LOG_DIR, 'zenrows_monitor_state.json'))

# ── Failure-spike + Facebook account issue alerts (admin only) ─────────────────
# team_alerts/failure_monitor.py: per kind (publish / delete / form_fill), the
# failures in the last WINDOW are a spike when >= MIN_COUNT and >= FACTOR × the
# average per-window count over the previous BASELINE_DAYS. One email per spike.
# team_alerts/account_events.py: extension reports restricted / checkpoint /
# logged_out per dealer; one email per open issue, re-armed by a "resolved"
# report (or after REALERT_DAYS with no resolution).
ADMIN_ONLY = env.list('ADMIN_ONLY', default=['autorelister@gmail.com'])
FAILURE_SPIKE_CHECK_MINUTES = env.int('FAILURE_SPIKE_CHECK_MINUTES', default=15)
FAILURE_SPIKE_WINDOW_MINUTES = env.int('FAILURE_SPIKE_WINDOW_MINUTES', default=60)
FAILURE_SPIKE_BASELINE_DAYS = env.int('FAILURE_SPIKE_BASELINE_DAYS', default=7)
FAILURE_SPIKE_MIN_COUNT = env.int('FAILURE_SPIKE_MIN_COUNT', default=5)
FAILURE_SPIKE_FACTOR = env.float('FAILURE_SPIKE_FACTOR', default=3.0)
FAILURE_SPIKE_STATE_FILE = env('FAILURE_SPIKE_STATE_FILE', default=os.path.join(LOG_DIR, 'failure_spike_state.json'))
# team_alerts/gumtree_listing_monitor.py: after each scheduled Gumtree check, a
# dealer returning 0 listings or fewer than this fraction of their previous run
# is reported to ADMIN_ONLY (failed fetches are skipped, never read as 0).
GUMTREE_DROP_ALERT_RATIO = env.float('GUMTREE_DROP_ALERT_RATIO', default=0.5)
# A dealer whose Gumtree fetch fails this many times in a row → one ADMIN_ONLY
# email, nothing more until a fetch succeeds again. Default 3 = the scheduled
# attempt plus both retries below, so the email means "failed after all retries".
GUMTREE_FETCH_FAIL_ALERT_AFTER = env.int('GUMTREE_FETCH_FAIL_ALERT_AFTER', default=3)
# ── Scheduled Gumtree check (VehicleListing/tasks.py) ────────────────────────
# Hours (comma-separated, in the Beat schedule's timezone — Australia/Perth)
# the Check_Gumtree_Profile_Re-Listings task runs. 3 and 8 cover the morning;
# 13 (1 pm Perth = 4 pm Sydney) catches cars listed during the business day
# while dealers still have working hours left to publish them.
GUMTREE_CHECK_HOURS_UTC = env('GUMTREE_CHECK_HOURS_UTC', default='3,8,13')
# Dealers are spread over about this many minutes with random gaps instead of
# being hit back-to-back (fewer Gumtree/ZenRows rejections). 0 = old 1–3 s gaps.
GUMTREE_CHECK_SPREAD_MINUTES = env.float('GUMTREE_CHECK_SPREAD_MINUTES', default=25)
# A dealer whose fetch fails is retried after these delays (minutes), in order:
# straight after the scheduled run → ~15 min → ~1 h.
GUMTREE_FETCH_RETRY_DELAYS_MINUTES = env.list('GUMTREE_FETCH_RETRY_DELAYS_MINUTES', default=['15', '60'])
# Still failing after every retry → one extra check this many minutes later
# (before the next scheduled run). 0 disables it.
GUMTREE_FETCH_EXTRA_CHECK_MINUTES = env.float('GUMTREE_FETCH_EXTRA_CHECK_MINUTES', default=120)
# Extra ZenRows request parameters for the Gumtree profile fetch, e.g.
# "premium_proxy=true" or "premium_proxy=true,proxy_country=au" — a stronger
# scraper setting to test against rejections. Empty = plain request.
GUMTREE_ZENROWS_PARAMS = env('GUMTREE_ZENROWS_PARAMS', default='')
# Daily Gumtree ⇄ database check (team_alerts/gumtree_missing_ads_monitor.py):
# ads on Gumtree with no database row trigger an automatic re-sync; an ad still
# missing GUMTREE_MISSING_ALERT_HOURS after it was first seen → ADMIN_ONLY.
GUMTREE_MISSING_CHECK_HOUR_UTC = env.int('GUMTREE_MISSING_CHECK_HOUR_UTC', default=9)
GUMTREE_MISSING_ALERT_HOURS = env.float('GUMTREE_MISSING_ALERT_HOURS', default=20)

# These monitors are not tasks.py modules, so tell Celery to import them.
CELERY_IMPORTS = ('team_alerts.alerting', 'team_alerts.host_monitor', 'team_alerts.schedule_monitor', 'team_alerts.zenrows_monitor', 'team_alerts.failure_monitor', 'team_alerts.rds_monitor', 'team_alerts.listing_comparison_monitor', 'team_alerts.stale_dealer_monitor', 'team_alerts.gumtree_missing_ads_monitor')
# team_alerts/stale_dealer_monitor.py: on working days (Sydney), a dealer whose
# Gumtree ads were not fetched, or whose extension did not report, for more
# than STALE_DEALER_HOURS → ADMIN_ONLY (initial / reminder / resolved). On Monday
# the extension window is STALE_DEALER_WEEKEND_HOURS so a Friday report is fine.
STALE_DEALER_CHECK_HOUR_UTC = env.int('STALE_DEALER_CHECK_HOUR_UTC', default=22)   # 08:00/09:00 Sydney
STALE_DEALER_HOURS = env.float('STALE_DEALER_HOURS', default=24)
STALE_DEALER_WEEKEND_HOURS = env.float('STALE_DEALER_WEEKEND_HOURS', default=72)
# team_alerts/listing_comparison_monitor.py: daily ad-by-ad Gumtree ⇄ Facebook
# comparison per dealer (missing cars only) → ADMIN_ONLY. Photo counts are NOT
# compared: a dropped connection mid-upload can leave fewer photos on Facebook
# and the listing is still valid, so that would only be noise.
LISTING_COMPARE_HOUR_UTC = env.int('LISTING_COMPARE_HOUR_UTC', default=21)   # 07:00/08:00 Sydney
LISTING_COMPARE_SNAPSHOT_MAX_AGE_HOURS = env.float('LISTING_COMPARE_SNAPSHOT_MAX_AGE_HOURS', default=24)

# ── Infrastructure health check (team_alerts/tasks.py, every 5 min via Beat) ──
# Database + Redis are checked; after this many consecutive failures the alert
# goes to ADMIN_AND_TEAM through the central sender. State lives in a file
# because the DB/Redis themselves may be the thing that is down.
HEALTHCHECK_INTERVAL_MINUTES = env.int('HEALTHCHECK_INTERVAL_MINUTES', default=5)
HEALTHCHECK_FAILURES_BEFORE_ALERT = env.int('HEALTHCHECK_FAILURES_BEFORE_ALERT', default=2)
HEALTHCHECK_STATE_FILE = env('HEALTHCHECK_STATE_FILE', default=os.path.join(LOG_DIR, 'infra_healthcheck_state.json'))
MAX_DAILY_LISTINGS_COUNT = int(env('MAX_DAILY_LISTINGS_COUNT'))

DELAY_START_TIME_BEFORE_ACCESS_BROWSER = int(env('DELAY_START_TIME_BEFORE_ACCESS_BROWSER'))
DELAY_END_TIME_BEFORE_ACCESS_BROWSER = int(env('DELAY_END_TIME_BEFORE_ACCESS_BROWSER'))
LONG_DELAY_START_TIME_BETWEEN_ELEMENTS_SELECTION = int(env('LONG_DELAY_START_TIME_BETWEEN_ELEMENTS_SELECTION'))
LONG_DELAY_END_TIME_BETWEEN_ELEMENTS_SELECTION = int(env('LONG_DELAY_END_TIME_BETWEEN_ELEMENTS_SELECTION'))
SHORT_DELAY_START_TIME_BETWEEN_ELEMENTS_SELECTION = int(env('SHORT_DELAY_START_TIME_BETWEEN_ELEMENTS_SELECTION'))
SHORT_DELAY_END_TIME_BETWEEN_ELEMENTS_SELECTION = int(env('SHORT_DELAY_END_TIME_BETWEEN_ELEMENTS_SELECTION'))
SIMPLE_DELAY_START_TIME = int(env('SIMPLE_DELAY_START_TIME'))
SIMPLE_DELAY_END_TIME = int(env('SIMPLE_DELAY_END_TIME'))
DELAY_START_TIME_FOR_LOADING_PAGE = int(env('DELAY_START_TIME_FOR_LOADING_PAGE'))
DELAY_END_TIME_FOR_LOADING_PAGE = int(env('DELAY_END_TIME_FOR_LOADING_PAGE'))

# ── Overage billing ─────────────────────────────────────────────────────────
# When True (default), the daily overage task only LOGS what it would charge and
# makes NO Stripe calls. Set OVERAGE_BILLING_DRYRUN=False in .env to go live.
OVERAGE_BILLING_DRYRUN = env.bool('OVERAGE_BILLING_DRYRUN', default=True)

# ── Web Push (VAPID) ────────────────────────────────────────────────────────
# Private key must never be committed — set both in .env on the server.
VAPID_PUBLIC_KEY = env('VAPID_PUBLIC_KEY', default='')
VAPID_PRIVATE_KEY = env('VAPID_PRIVATE_KEY', default='')
VAPID_SUBJECT = env('VAPID_SUBJECT', default='mailto:support@autorelister.com.au')

# ── Error monitoring (Sentry) ───────────────────────────────────────────────
# Entirely inert unless SENTRY_DSN is set, so shipping this changes nothing
# until the DSN is configured in .env — no behaviour change on deploy, and
# turning it off again is removing one env var plus a restart.
#
# Covers the web process AND the Celery workers (relist/scheduling/image), which
# is where the failures that reach dealers actually happen: a task that dies in
# the image pipeline currently leaves only a line in a container log nobody
# tails.
SENTRY_DSN = env('SENTRY_DSN', default='')
if SENTRY_DSN:
    import sentry_sdk
    from sentry_sdk.integrations.celery import CeleryIntegration
    from sentry_sdk.integrations.django import DjangoIntegration

    sentry_sdk.init(
        dsn=SENTRY_DSN,
        integrations=[DjangoIntegration(), CeleryIntegration()],
        environment=env('SENTRY_ENVIRONMENT', default='production'),
        release=env('SENTRY_RELEASE', default=None),
        # Errors are the point; tracing defaults to OFF so enabling monitoring
        # adds no measurable latency to the publish path. Raise deliberately.
        traces_sample_rate=env.float('SENTRY_TRACES_SAMPLE_RATE', default=0.0),
        # Never ship dealer PII or JWTs to a third party: extension requests
        # carry access tokens in the query string and dealer emails in payloads.
        send_default_pii=False,
    )


