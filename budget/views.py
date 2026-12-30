"""Les pages communes à tous : accueil, présentation, heures par produit.

- Délégation : views_delegation.py. Elle ne voit QUE son budget.
- RAF (responsable administratif et financier) : views_raf.py. Il voit tous les budgets.
- Enregistrement automatique : api.py. Règles et calculs : calculs.py.
"""
import datetime as dt

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render

from .calculs import (SaisieRefusee, annee_prev, annee_reelle, budget_de, consommation, delegation_de, est_raf, lire_montant,
                      mois_choix)
from .context import aujourdhui
from .models import Budget, Delegation, Journal, Poste, Produit, SaisieHeures

HEURES_MAX = 744  # 31 jours de 24 heures


@login_required
def accueil(request):
    if est_raf(request.user):
        return redirect("raf_liste")
    return redirect("prevision")


@login_required
def visite(request):
    """La visite animée, avec les chiffres du compte connecté : une délégation ne voit que les siens."""
    raf, deleg = est_raf(request.user), delegation_de(request.user)
    if not raf and not deleg:
        return HttpResponseForbidden("Aucune délégation n'est rattachée à ce compte.")
    delegations = list(Delegation.objects.all()) if raf else [deleg]
    budgets = [budget_de(d, annee_prev()) for d in delegations]
    lignes = [l for d in delegations for l in consommation(budget_de(d, annee_reelle(), statut=Budget.APPROUVE)) if l.poste.sens == Poste.DEPENSE]
    vote = sum(l.budget_vote for l in lignes)
    consomme = round(100 * sum(l.engage + l.facture for l in lignes) / vote) if vote else 0
    euros = lambda v: f"{v:,.0f} €".replace(",", "\u202f")
    if raf:
        rangs = [{"nom": b.delegation.nom, "sous": b.get_statut_display(), "valeur": euros(b.total_depenses), "tard": b.statut == Budget.SOUMIS} for b in budgets]
    else:
        rangs = [{"nom": l.poste.libelle, "sous": "À compléter" if l.prevision is None else "Complété",
                  "valeur": "–" if l.prevision is None else euros(l.prevision), "tard": l.prevision is None} for l in budgets[0].lignes.select_related("poste")]
    a_faire = [r for r in rangs if r["tard"]][:1]                 # une seule ligne remonte en tête
    rangs = [r for r in rangs if not r["tard"]][:3] + a_faire
    journal = Journal.objects.select_related("user").order_by("-date")
    if not raf:
        journal = journal.filter(budget__delegation=deleg)
    return render(request, "budget/visite.html", {
        "raf": raf, "annee": annee_prev(), "annee_reel": annee_reelle(), "consomme": consomme, "reste_pct": max(0, 100 - consomme),
        "rangs": rangs, "journal": journal[:4], "exemple": budgets[0] if budgets else None,
        "tuiles": {s: sum(b.statut == s for b in budgets) for s, _ in Budget.STATUTS},
        "n1": "Budgets" if raf else "Prévisionnel", "n2": "Consolidation" if raf else "Réalisé", "n3": "Réalisé" if raf else "Factures"})


def mois_courant(request):
    texte = request.GET.get("mois") or request.POST.get("mois")
    if texte:
        try:
            a, m = texte.split("-")
            return dt.date(int(a), int(m), 1)
        except ValueError:
            pass
    return aujourdhui().replace(day=1)


@login_required
def mes_heures(request):
    mois = mois_courant(request)
    produits = list(Produit.objects.all())
    if request.method == "POST":
        try:
            heures = {p: lire_montant(request.POST.get(f"h_{p.id}"), maximum=HEURES_MAX) or 0 for p in produits}
            if min(heures.values(), default=0) < 0:
                raise SaisieRefusee
        except SaisieRefusee:
            messages.error(request, f"Rien n'a été enregistré : les heures doivent être des nombres entre 0 et {HEURES_MAX}.")
            return redirect(f"{request.path}?mois={mois:%Y-%m}")
        for p, h in heures.items():
            SaisieHeures.objects.update_or_create(user=request.user, mois=mois, produit=p, defaults={"heures": h})
        Journal.objects.create(user=request.user, action=f"Heures saisies pour {mois:%m/%Y}")
        messages.success(request, f"Heures de {mois:%m/%Y} enregistrées.")
        return redirect(f"{request.path}?mois={mois:%Y-%m}")

    saisies = {s.produit_id: s.heures for s in SaisieHeures.objects.filter(user=request.user, mois=mois)}
    lignes = [(p, saisies.get(p.id)) for p in produits]
    total = sum((h or 0) for _, h in lignes)
    return render(request, "budget/mes_heures.html", {
        "mois": mois, "lignes": lignes, "total": total, "mois_choix": mois_choix(),
    })
