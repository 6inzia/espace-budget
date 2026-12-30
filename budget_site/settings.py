"""Réglages de la MAQUETTE (données fictives, usage local uniquement).

Pour un vrai serveur, la DSI devra changer : SECRET_KEY, DEBUG=False, ALLOWED_HOSTS,
HTTPS, base de données (PostgreSQL par ex.), sauvegardes, et si possible la connexion
avec les comptes de l'entreprise (annuaire / LDAP).
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Sur un serveur, ces 3 réglages sont donnés au lancement (variables BUDGET_*).
SECRET_KEY = os.environ.get("BUDGET_SECRET_KEY", "maquette-locale-pas-pour-la-production")
DEBUG = os.environ.get("BUDGET_DEBUG", "1") == "1"
ALLOWED_HOSTS = os.environ.get("BUDGET_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",")
# Date de la démonstration (ex. 2026-12-30). Vide = la vraie date. Sans elle, les pages se vident au 1er janvier.
BUDGET_DATE = os.environ.get("BUDGET_DATE", "")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "budget",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "budget_site.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "budget.context.annees",
            ],
        },
    },
]

WSGI_APPLICATION = "budget_site.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "maquette.sqlite3",
    }
}

LANGUAGE_CODE = "fr-fr"
TIME_ZONE = "Europe/Paris"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "accueil"
LOGOUT_REDIRECT_URL = "login"

SESSION_COOKIE_NAME = "budget_demo_session"
CSRF_COOKIE_NAME = "budget_demo_csrf"
