from django.urls import path

from . import api, views, views_delegation, views_raf

urlpatterns = [
    path("", views.accueil, name="accueil"),
    path("visite/", views.visite, name="visite"),
    # Délégation : prévisionnel, réalisé, factures, historique
    path("previsionnel/", views_delegation.prevision, name="prevision"),
    path("realise/", views_delegation.realise, name="realise"),
    path("factures/", views_delegation.factures, name="factures"),
    path("historique/", views_delegation.historique, name="historique"),
    path("api/detail/", api.api_detail, name="api_detail"),
    path("api/detail/<int:pk>/supprimer/", api.api_detail_supprimer, name="api_detail_supprimer"),
    path("api/ligne/<int:pk>/commentaire/", api.api_commentaire, name="api_commentaire"),
    path("api/mouvement/", api.api_mouvement, name="api_mouvement"),
    path("api/mouvement/<int:pk>/facturer/", api.api_mouvement_facturer, name="api_mouvement_facturer"),
    path("api/mouvement/<int:pk>/supprimer/", api.api_mouvement_supprimer, name="api_mouvement_supprimer"),
    path("mes-heures/", views.mes_heures, name="mes_heures"),
    path("raf/", views_raf.raf_liste, name="raf_liste"),
    path("raf/budget/<int:pk>/", views_raf.raf_detail, name="raf_detail"),
    path("raf/realise/", views_raf.raf_suivi, name="raf_suivi"),
    path("raf/historique/", views_raf.raf_historique, name="raf_historique"),
    path("raf/consolidation/", views_raf.raf_consolidation, name="raf_consolidation"),
    path("raf/export.csv", views_raf.raf_export, name="raf_export"),
]
