"""Les années affichées partout (menu de gauche)."""
import datetime as dt

from django.conf import settings


def aujourdhui():
    """La date du jour, ou celle de la démonstration (réglage BUDGET_DATE)."""
    return dt.date.fromisoformat(settings.BUDGET_DATE) if settings.BUDGET_DATE else dt.date.today()


def annees(request):
    a = aujourdhui().year
    return {"annee_real": a, "annee_prev": a + 1}
