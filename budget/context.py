"""Les années affichées partout (menu de gauche)."""
import datetime as dt


def annees(request):
    a = dt.date.today().year
    return {"annee_real": a, "annee_prev": a + 1}
