"""Les pages du RAF (responsable administratif et financier) : relire, décider, consolider, exporter."""
import csv
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import user_passes_test
from django.db.models import Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from .calculs import (ETAPES, annee_prev, annee_reelle, avancement, budget_de, consolider, consommation, est_raf, etape,
                      mois_choix, mouvements_par_ligne, par_sens)
from .models import Budget, Delegation, Journal, LigneBudget, Mouvement, Poste, SaisieHeures
from .views import mois_courant

reserve_au_raf = user_passes_test(est_raf, login_url="accueil", redirect_field_name=None)


@reserve_au_raf
def raf_liste(request):
    budgets = list(Budget.objects.filter(annee=annee_prev()).select_related("delegation").prefetch_related("lignes__poste"))
    for b in budgets:
        b.avancement = avancement(b)
        b.k = consolider(budget_de(b.delegation, annee_reelle(), statut=Budget.APPROUVE))
    compte = {s: sum(1 for b in budgets if b.statut == s) for s, _ in Budget.STATUTS}
    return render(request, "budget/raf_liste.html", {
        "budgets": budgets, "annee": annee_prev(), "compte": compte,
        "total_recettes": sum(b.total_recettes for b in budgets),
        "total_depenses": sum(b.total_depenses for b in budgets),
    })


def _decider(request, budget):
    """Approuver ou renvoyer : seulement un budget que la délégation a soumis."""
    if budget.statut != Budget.SOUMIS:
        messages.error(request, "Ce budget n'est pas soumis : il n'y a rien à décider.")
        return redirect("raf_detail", pk=budget.pk)
    action = request.POST.get("action")
    if action == "approuver":
        budget.statut, budget.motif_renvoi = Budget.APPROUVE, ""
        texte = "Budget approuvé"
    elif action == "renvoyer":
        motif = request.POST.get("motif", "").strip()
        if not motif:
            messages.error(request, "Indiquez le motif du renvoi.")
            return redirect("raf_detail", pk=budget.pk)
        budget.statut, budget.motif_renvoi = Budget.RENVOYE, motif
        texte = f"Budget renvoyé : {motif}"
    else:
        return redirect("raf_detail", pk=budget.pk)
    budget.save()
    Journal.objects.create(user=request.user, budget=budget, action=texte)
    messages.success(request, f"{budget.delegation.nom} : {texte.lower()}.")
    return redirect("raf_liste")


@reserve_au_raf
def raf_detail(request, pk):
    """Un budget, en deux onglets : Prévisionnel (détails déroulants) et Réalisé (engagé / facturé)."""
    budget = get_object_or_404(Budget.objects.select_related("delegation"), pk=pk)
    if request.method == "POST":
        return _decider(request, budget)
    ar = annee_reelle()
    reel = budget_de(budget.delegation, ar, statut=Budget.APPROUVE)
    conso = {l.poste_id: l for l in consommation(reel)}
    mvts = mouvements_par_ligne(reel)
    lignes = list(budget.lignes.select_related("poste").prefetch_related("details"))
    for l in lignes:
        c = conso.get(l.poste_id)
        l.budget_n = c.budget_vote if c else None
        l.realise_n = c.facture if c else None
        l.ecart_n = (round(float((l.prevision - l.budget_n) / l.budget_n * 100), 1)
                     if l.prevision is not None and l.budget_n else None)
    reel_lignes = list(conso.values())
    for l in reel_lignes:
        l.mvts = mvts.get(l.id, [])
    dep = [l for l in reel_lignes if l.poste.sens == Poste.DEPENSE]
    vue = "realise" if request.GET.get("vue") == "realise" else "prevision"
    return render(request, "budget/raf_detail.html", {
        "budget": budget, "sections": par_sens(lignes), "ar": ar, "ap": annee_prev(), "vue": vue,
        "dep": dep, "k": consolider(reel), "etapes": ETAPES, "etape": etape(budget),
        "journal": Journal.objects.filter(budget__delegation=budget.delegation).select_related("user", "budget")[:12],
    })


@reserve_au_raf
def raf_suivi(request):
    """Réalisé de l'année en cours, toutes délégations : budget / engagé / facturé / reste."""
    ar = annee_reelle()
    lignes = []
    for d in Delegation.objects.all():
        reel = budget_de(d, ar, statut=Budget.APPROUVE)
        k = consolider(reel)
        k["delegation"], k["prev"] = d, Budget.objects.filter(delegation=d, annee=annee_prev()).first()
        lignes.append(k)
    t = {c: sum((x[c] for x in lignes), Decimal(0)) for c in ("budget_vote", "engage", "facture", "reste")}
    t["pct"] = round(float((t["engage"] + t["facture"]) / t["budget_vote"] * 100)) if t["budget_vote"] else 0
    derniers = (Mouvement.objects.filter(ligne__budget__annee=ar)
                .select_related("ligne__poste", "ligne__budget__delegation").order_by("-cree_le", "-id")[:10])
    return render(request, "budget/raf_suivi.html", {"ar": ar, "lignes": lignes, "t": t, "derniers": derniers})


@reserve_au_raf
def raf_historique(request):
    journal = Journal.objects.select_related("user", "budget__delegation")[:600]
    return render(request, "budget/historique.html", {"journal": journal, "tout": True})


@reserve_au_raf
def raf_consolidation(request):
    delegations = list(Delegation.objects.all())
    postes = list(Poste.objects.all())
    valeurs = {(l.poste_id, l.budget.delegation_id): l.prevision
               for l in LigneBudget.objects.filter(budget__annee=annee_prev()).select_related("budget")}
    tableau = []
    for p in postes:
        cases = [valeurs.get((p.id, d.id)) for d in delegations]
        tableau.append((p, cases, sum(c or 0 for c in cases)))
    max_poste = max((t for _, _, t in tableau), default=1) or 1

    mois = mois_courant(request)
    heures = list(SaisieHeures.objects.filter(mois=mois).values("produit__code", "produit__libelle")
                  .annotate(total=Sum("heures")).order_by("-total"))
    max_h = max((h["total"] for h in heures), default=1) or 1
    return render(request, "budget/raf_consolidation.html", {
        "delegations": delegations, "tableau": tableau, "annee": annee_prev(), "max_poste": max_poste,
        "heures": heures, "max_h": max_h, "total_h": sum(h["total"] for h in heures),
        "mois": mois, "mois_choix": mois_choix(),
    })


@reserve_au_raf
def raf_export(request):
    """Fichier CSV des prévisions : base d'un import comptable."""
    reponse = HttpResponse(content_type="text/csv; charset=utf-8")
    reponse["Content-Disposition"] = f'attachment; filename="budget_{annee_prev()}_consolide.csv"'
    reponse.write("\ufeff")
    w = csv.writer(reponse, delimiter=";")
    w.writerow(["annee", "delegation", "compte", "libelle", "sens", "prevision", "statut"])
    for l in LigneBudget.objects.filter(budget__annee=annee_prev()).select_related("budget__delegation", "poste"):
        w.writerow([annee_prev(), l.budget.delegation.code, l.poste.compte, l.poste.libelle,
                    l.poste.get_sens_display(), l.prevision if l.prevision is not None else "",
                    l.budget.get_statut_display()])
    Journal.objects.create(user=request.user, action="Export CSV de la consolidation")
    return reponse
