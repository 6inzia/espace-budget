from django.contrib import admin

from .models import Budget, Delegation, Journal, LigneBudget, Poste, Produit, Profil, SaisieHeures

admin.site.site_header = "Espace budget – administration (maquette)"


class LigneInline(admin.TabularInline):
    model = LigneBudget
    extra = 0


@admin.register(Budget)
class BudgetAdmin(admin.ModelAdmin):
    list_display = ("delegation", "annee", "statut", "mis_a_jour")
    list_filter = ("annee", "statut")
    inlines = [LigneInline]


@admin.register(Journal)
class JournalAdmin(admin.ModelAdmin):
    list_display = ("date", "user", "budget", "action")
    list_filter = ("user",)


admin.site.register([Delegation, Profil, Poste, Produit, SaisieHeures])
