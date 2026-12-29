"""Les pages de la maquette.

- Délégation (DR) : saisir son budget, le soumettre ; saisir les heures par produit.
- RAF (responsable administratif et financier) : voir tous les budgets, approuver ou renvoyer,
  consolider, exporter.
Chaque DR ne voit QUE sa délégation ; seules les personnes du groupe « RAF » voient tout.
"""
import csv
import datetime as dt
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.db.models import Sum
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render

from .models import Budget, Delegation, Journal, LigneBudget, Poste, Produit, SaisieHeures

def annee_reelle():
    """Année en cours = celle du « Réalisé ». Elle avance toute seule au 1er janvier."""
    return dt.date.today().year


def annee_prev():
    """Année suivante = celle du « Prévisionnel »."""
    return annee_reelle() + 1


def mois_choix():
    return [dt.date(annee_reelle(), m, 1) for m in range(1, 13)]


def est_raf(user):
    return user.is_authenticated and user.groups.filter(name="RAF").exists()


def _decimal(texte):
    texte = (texte or "").replace("\u202f", "").replace("\u00a0", "").replace(" ", "").replace(",", ".").replace("€", "")
    if not texte:
        return None
    try:
        return Decimal(texte)
    except InvalidOperation:
        return None


def _sections(budget):
    lignes = list(budget.lignes.select_related("poste"))
    return [
        ("Recettes", "R", [l for l in lignes if l.poste.sens == Poste.RECETTE], budget.total_recettes,
         budget.total(Poste.RECETTE, "realise_n1")),
        ("Dépenses", "D", [l for l in lignes if l.poste.sens == Poste.DEPENSE], budget.total_depenses,
         budget.total(Poste.DEPENSE, "realise_n1")),
    ]


def _avancement(budget):
    lignes = list(budget.lignes.all())
    faites = sum(1 for l in lignes if l.prevision is not None)
    return round(100 * faites / len(lignes)) if lignes else 0


ETAPES = [("brouillon", "Saisie"), ("soumis", "Soumis au RAF"), ("approuve", "Approuvé")]


def _etape(budget):
    return {"brouillon": 0, "renvoye": 0, "soumis": 1, "approuve": 2}[budget.statut]


@login_required
def accueil(request):
    if est_raf(request.user):
        return redirect("raf_liste")
    return redirect("prevision")


@login_required
def visite(request):
    """La visite animée, avec les chiffres du compte connecté : une délégation ne voit que les siens."""
    from .views_v2 import _budget, _conso, _delegation
    raf, deleg = est_raf(request.user), _delegation(request.user)
    if not raf and not deleg:
        return HttpResponseForbidden("Aucune délégation n'est rattachée à ce compte.")
    delegations = list(Delegation.objects.all()) if raf else [deleg]
    budgets = [_budget(d, annee_prev()) for d in delegations]
    lignes = [l for d in delegations for l in _conso(_budget(d, annee_reelle(), statut=Budget.APPROUVE)) if l.poste.sens == Poste.DEPENSE]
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


@login_required
def mon_budget(request):
    profil = getattr(request.user, "profil", None)
    if not profil or not profil.delegation:
        return HttpResponseForbidden("Aucune délégation n'est rattachée à ce compte.")
    budget = get_object_or_404(Budget, delegation=profil.delegation, annee=annee_prev())

    if request.method == "POST" and budget.modifiable:
        for ligne in budget.lignes.all():
            ligne.prevision = _decimal(request.POST.get(f"prev_{ligne.id}"))
            ligne.commentaire = request.POST.get(f"com_{ligne.id}", "").strip()
            ligne.save()
        if request.POST.get("action") == "soumettre":
            manque = budget.lignes.filter(prevision__isnull=True).count()
            if manque:
                messages.error(request, f"{manque} ligne(s) sans prévision : complétez-les avant de soumettre.")
                Journal.objects.create(user=request.user, budget=budget, action="Enregistrement (brouillon)")
            else:
                budget.statut = Budget.SOUMIS
                budget.save()
                Journal.objects.create(user=request.user, budget=budget, action="Budget soumis au RAF")
                messages.success(request, "Budget soumis au RAF. Vous serez prévenu de sa décision.")
        else:
            budget.save()
            Journal.objects.create(user=request.user, budget=budget, action="Enregistrement (brouillon)")
            messages.success(request, "Saisie enregistrée.")
        return redirect("mon_budget")

    return render(request, "budget/mon_budget.html", {
        "budget": budget, "sections": _sections(budget), "annee": annee_prev(),
        "avancement": _avancement(budget), "etapes": ETAPES, "etape": _etape(budget),
        "journal": budget.journal.select_related("user")[:6],
    })


def _mois_courant(request):
    texte = request.GET.get("mois") or request.POST.get("mois")
    if texte:
        try:
            a, m = texte.split("-")
            return dt.date(int(a), int(m), 1)
        except ValueError:
            pass
    return dt.date.today().replace(day=1)


@login_required
def mes_heures(request):
    mois = _mois_courant(request)
    produits = list(Produit.objects.all())
    if request.method == "POST":
        for p in produits:
            h = _decimal(request.POST.get(f"h_{p.id}")) or Decimal(0)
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


@user_passes_test(est_raf)
def raf_liste(request):
    budgets = list(Budget.objects.filter(annee=annee_prev()).select_related("delegation").prefetch_related("lignes__poste"))
    from .views_v2 import _budget, _consolide
    for b in budgets:
        b.avancement = _avancement(b)
        b.k = _consolide(_budget(b.delegation, annee_reelle(), statut=Budget.APPROUVE))
    compte = {s: sum(1 for b in budgets if b.statut == s) for s, _ in Budget.STATUTS}
    return render(request, "budget/raf_liste.html", {
        "budgets": budgets, "annee": annee_prev(), "compte": compte,
        "total_recettes": sum(b.total_recettes for b in budgets),
        "total_depenses": sum(b.total_depenses for b in budgets),
    })


@user_passes_test(est_raf)
def raf_detail(request, pk):
    budget = get_object_or_404(Budget, pk=pk)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "approuver":
            budget.statut, budget.motif_renvoi = Budget.APPROUVE, ""
            texte = "Budget approuvé"
        elif action == "renvoyer":
            motif = request.POST.get("motif", "").strip()
            if not motif:
                messages.error(request, "Indiquez le motif du renvoi.")
                return redirect("raf_detail", pk=pk)
            budget.statut, budget.motif_renvoi = Budget.RENVOYE, motif
            texte = f"Budget renvoyé : {motif}"
        else:
            return redirect("raf_detail", pk=pk)
        budget.save()
        Journal.objects.create(user=request.user, budget=budget, action=texte)
        messages.success(request, f"{budget.delegation.nom} : {texte.lower()}.")
        return redirect("raf_liste")
    return render(request, "budget/raf_detail.html", {
        "budget": budget, "sections": _sections(budget), "annee": annee_prev(),
        "avancement": _avancement(budget), "etapes": ETAPES, "etape": _etape(budget),
        "journal": budget.journal.select_related("user")[:10],
    })


@user_passes_test(est_raf)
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

    mois = _mois_courant(request)
    heures = list(SaisieHeures.objects.filter(mois=mois).values("produit__code", "produit__libelle")
                  .annotate(total=Sum("heures")).order_by("-total"))
    max_h = max((h["total"] for h in heures), default=1) or 1
    return render(request, "budget/raf_consolidation.html", {
        "delegations": delegations, "tableau": tableau, "annee": annee_prev(), "max_poste": max_poste,
        "heures": heures, "max_h": max_h, "total_h": sum(h["total"] for h in heures),
        "mois": mois, "mois_choix": mois_choix(),
    })


@user_passes_test(est_raf)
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
