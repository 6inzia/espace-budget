"""Les pages d'une délégation : prévisionnel, réalisé, factures, historique."""
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q, Sum
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render

from .calculs import (ETAPES, annee_prev, annee_reelle, budget_de, consommation, delegation_de, est_raf, etape,
                      mouvements_par_ligne, par_sens, tracer)
from .context import aujourdhui
from .models import Budget, Journal, Mouvement, Poste


def page_delegation(request):
    """(délégation, None) ou (None, réponse) si le compte n'a pas de délégation."""
    d = delegation_de(request.user)
    if d:
        return d, None
    if est_raf(request.user):
        return None, redirect("raf_liste")
    return None, HttpResponseForbidden("Aucune délégation n'est rattachée à ce compte.")


@login_required
def prevision(request):
    d, refus = page_delegation(request)
    if refus:
        return refus
    ar, ap = annee_reelle(), annee_prev()
    budget = budget_de(d, ap)
    reel = budget_de(d, ar, statut=Budget.APPROUVE)

    if request.method == "POST" and request.POST.get("action") == "soumettre" and budget.modifiable:
        manque = budget.lignes.filter(prevision__isnull=True).count()
        if manque:
            messages.error(request, f"{manque} poste(s) sans montant : complétez-les avant de soumettre.")
        else:
            budget.statut = Budget.SOUMIS
            budget.save()
            tracer(request.user, budget, "Budget soumis au RAF", f"Prévisionnel {ap}")
            messages.success(request, "Budget soumis au RAF.")
        return redirect("prevision")

    conso = {l.poste_id: l for l in consommation(reel)}
    lignes = list(budget.lignes.select_related("poste").prefetch_related("details"))
    for l in lignes:
        c = conso.get(l.poste_id)
        l.budget_n = c.budget_vote if c else None
        l.realise_n = c.facture if c else None
    return render(request, "budget/prevision.html", {
        "budget": budget, "sections": par_sens(lignes), "ar": ar, "ap": ap,
        "etapes": ETAPES, "etape": etape(budget),
    })


@login_required
def realise(request):
    d, refus = page_delegation(request)
    if refus:
        return refus
    ar = annee_reelle()
    reel = budget_de(d, ar, statut=Budget.APPROUVE)
    lignes = consommation(reel)
    mvts = mouvements_par_ligne(reel)
    for l in lignes:
        l.mvts = mvts.get(l.id, [])
    dep = [l for l in lignes if l.poste.sens == Poste.DEPENSE]
    rec = [l for l in lignes if l.poste.sens == Poste.RECETTE]

    def tot(ls, champ):
        return sum((getattr(l, champ) for l in ls), Decimal(0))

    k = {c: tot(dep, c) for c in ("budget_vote", "engage", "facture", "reste")}
    k["pct"] = round(float((k["engage"] + k["facture"]) / k["budget_vote"] * 100)) if k["budget_vote"] else 0
    kr = {c: tot(rec, c) for c in ("budget_vote", "facture")}
    kr["pct"] = round(float(kr["facture"] / kr["budget_vote"] * 100)) if kr["budget_vote"] else 0
    return render(request, "budget/realise.html", {
        "budget": reel, "ar": ar, "dep": dep, "rec": rec, "k": k, "kr": kr,
        "aujourdhui": aujourdhui(),
    })


@login_required
def factures(request):
    d, refus = page_delegation(request)
    if refus:
        return refus
    ar = annee_reelle()
    reel = budget_de(d, ar, statut=Budget.APPROUVE)
    qs = Mouvement.objects.filter(ligne__budget=reel).select_related("ligne__poste", "cree_par")
    nature = request.GET.get("nature")
    if nature in (Mouvement.ENGAGE, Mouvement.FACTURE):
        qs = qs.filter(nature=nature)
    totaux = Mouvement.objects.filter(ligne__budget=reel).values("nature").annotate(t=Sum("montant"))
    totaux = {t["nature"]: t["t"] for t in totaux}
    return render(request, "budget/factures.html", {
        "budget": reel, "ar": ar, "mouvements": qs, "nature": nature,
        "lignes": reel.lignes.select_related("poste"),
        "t_engage": totaux.get("E") or 0, "t_facture": totaux.get("F") or 0,
        "aujourdhui": aujourdhui(),
    })


@login_required
def historique(request):
    d, refus = page_delegation(request)
    if refus:
        return refus
    journal = (Journal.objects.filter(Q(budget__delegation=d) | Q(budget__isnull=True, user__profil__delegation=d))
               .select_related("user", "budget")[:400])
    return render(request, "budget/historique.html", {"journal": journal, "delegation": d})
