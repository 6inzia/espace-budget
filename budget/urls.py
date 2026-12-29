from django.urls import path

from . import views, views_v2

urlpatterns = [
    path("", views.accueil, name="accueil"),
    path("visite/", views.visite, name="visite"),
    # Délégation (v2) : prévisionnel, réalisé, factures, historique
    path("previsionnel/", views_v2.prevision, name="prevision"),
    path("realise/", views_v2.realise, name="realise"),
    path("factures/", views_v2.factures, name="factures"),
    path("historique/", views_v2.historique, name="historique"),
    path("api/detail/", views_v2.api_detail, name="api_detail"),
    path("api/detail/<int:pk>/supprimer/", views_v2.api_detail_supprimer, name="api_detail_supprimer"),
    path("api/ligne/<int:pk>/commentaire/", views_v2.api_commentaire, name="api_commentaire"),
    path("api/mouvement/", views_v2.api_mouvement, name="api_mouvement"),
    path("api/mouvement/<int:pk>/facturer/", views_v2.api_mouvement_facturer, name="api_mouvement_facturer"),
    path("api/mouvement/<int:pk>/supprimer/", views_v2.api_mouvement_supprimer, name="api_mouvement_supprimer"),
    path("mon-budget/", views_v2.ancien_mon_budget, name="mon_budget"),
    path("mes-heures/", views.mes_heures, name="mes_heures"),
    path("raf/", views.raf_liste, name="raf_liste"),
    path("raf/budget/<int:pk>/", views_v2.raf_detail, name="raf_detail"),
    path("raf/realise/", views_v2.raf_suivi, name="raf_suivi"),
    path("raf/historique/", views_v2.raf_historique, name="raf_historique"),
    path("raf/consolidation/", views.raf_consolidation, name="raf_consolidation"),
    path("raf/export.csv", views.raf_export, name="raf_export"),
]
