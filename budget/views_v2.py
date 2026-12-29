"""Pages de la version 2 côté délégation.

1. Tableau façon Excel : chaque poste se déroule en lignes de détail qui s'additionnent.
2. Deux onglets : Réalisé (année en cours) et Prévisionnel (année suivante), qui avancent seuls.
3. Enregistrement automatique : chaque frappe est envoyée au serveur, sans bouton.
4. Budget / Engagé / Facturé, avec un onglet Factures.
5. Piste d'audit : qui a fait quoi, sur quoi, quand, avant / après.
"""
import datetime as dt
import json
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Max, Q, Sum
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import Budget, DetailPrevision, Journal, LigneBudget, Mouvement, Poste
from .views import ETAPES, _decimal, _etape, annee_prev, annee_reelle, est_raf

FUSION = dt.timedelta(seconds=90)  # frappes rapprochées sur un même champ = une seule ligne d'historique


# ---------------------------------------------------------------- outils
def _delegation(user):
    profil = getattr(user, "profil", None)
    return profil.delegation if profil else None


def _budget(delegation, annee, **defaults):
    """Le budget de l'année ; créé (avec tous les postes) s'il n'existe pas encore : c'est ce qui fait
    avancer les onglets tout seuls au changement d'année."""
    budget, _ = Budget.objects.get_or_create(delegation=delegation, annee=annee, defaults=defaults)
    deja = set(budget.lignes.values_list("poste_id", flat=True))
    for poste in Poste.objects.exclude(id__in=deja):
        LigneBudget.objects.create(budget=budget, poste=poste)
    return budget


def _e(v):
    """Montant lisible pour l'historique."""
    if v in (None, ""):
        return "vide"
    texte = f"{Decimal(v):,.2f}".replace(",", "\u202f").replace(".", ",")
    if texte.endswith(",00"):  # compatible avec tout Python 3
        texte = texte[:-3]
    return texte + "\u00a0€"


def _tracer(user, budget, action, cible="", avant="", apres="", objet=""):
    if objet:
        dernier = Journal.objects.filter(user=user, objet=objet).order_by("-date").first()
        if dernier and timezone.now() - dernier.date < FUSION:
            if apres == dernier.avant:  # retour à la valeur de départ : rien n'a changé
                dernier.delete()
            else:
                dernier.apres = apres
                dernier.save()
            return
    Journal.objects.create(user=user, budget=budget, action=action, cible=cible[:200],
                           avant=str(avant)[:200], apres=str(apres)[:200], objet=objet)


def _json(request):
    try:
        return json.loads(request.body or "{}")
    except ValueError:
        return {}


def _refus(texte, code=403):
    return JsonResponse({"ok": False, "erreur": texte}, status=code)


def _heure():
    return timezone.localtime().strftime("%H:%M:%S")


def _recalculer(ligne):
    montants = [d.montant for d in ligne.details.all() if d.montant is not None]
    ligne.prevision = sum(montants, Decimal(0)) if montants else None
    ligne.save(update_fields=["prevision"])
    ligne.budget.save(update_fields=["mis_a_jour"])
    return ligne.prevision


def _conso(budget):
    """Lignes du budget avec engagé et facturé (somme des mouvements)."""
    lignes = (budget.lignes.select_related("poste")
              .annotate(engage=Sum("mouvements__montant", filter=Q(mouvements__nature=Mouvement.ENGAGE)),
                        facture=Sum("mouvements__montant", filter=Q(mouvements__nature=Mouvement.FACTURE))))
    for l in lignes:
        l.budget_vote = l.prevision or Decimal(0)
        l.engage = l.engage or Decimal(0)
        l.facture = l.facture or Decimal(0)
        l.reste = l.budget_vote - l.engage - l.facture
        l.pct = round(float((l.engage + l.facture) / l.budget_vote * 100)) if l.budget_vote else 0
    return list(lignes)


def _page_delegation(request):
    """(délégation, None) ou (None, réponse) si le compte n'a pas de délégation."""
    d = _delegation(request.user)
    if d:
        return d, None
    if est_raf(request.user):
        return None, redirect("raf_liste")
    return None, HttpResponseForbidden("Aucune délégation n'est rattachée à ce compte.")


# ---------------------------------------------------------------- pages
@login_required
def ancien_mon_budget(request):
    return redirect("prevision")


@login_required
def prevision(request):
    d, refus = _page_delegation(request)
    if refus:
        return refus
    ar, ap = annee_reelle(), annee_prev()
    budget = _budget(d, ap)
    reel = _budget(d, ar, statut=Budget.APPROUVE)

    if request.method == "POST" and request.POST.get("action") == "soumettre" and budget.modifiable:
        manque = budget.lignes.filter(prevision__isnull=True).count()
        if manque:
            messages.error(request, f"{manque} poste(s) sans montant : complétez-les avant de soumettre.")
        else:
            budget.statut = Budget.SOUMIS
            budget.save()
            _tracer(request.user, budget, "Budget soumis au RAF", f"Prévisionnel {ap}")
            messages.success(request, "Budget soumis au RAF.")
        return redirect("prevision")

    conso = {l.poste_id: l for l in _conso(reel)}
    lignes = list(budget.lignes.select_related("poste").prefetch_related("details"))
    for l in lignes:
        c = conso.get(l.poste_id)
        l.budget_n = c.budget_vote if c else None
        l.realise_n = c.facture if c else None
    sections = [("Recettes", "R", [l for l in lignes if l.poste.sens == Poste.RECETTE]),
                ("Dépenses", "D", [l for l in lignes if l.poste.sens == Poste.DEPENSE])]
    return render(request, "budget/v2_prevision.html", {
        "budget": budget, "sections": sections, "ar": ar, "ap": ap,
        "etapes": ETAPES, "etape": _etape(budget),
    })


@login_required
def realise(request):
    d, refus = _page_delegation(request)
    if refus:
        return refus
    ar = annee_reelle()
    reel = _budget(d, ar, statut=Budget.APPROUVE)
    lignes = _conso(reel)
    mvts = {}
    for m in Mouvement.objects.filter(ligne__budget=reel).select_related("cree_par"):
        mvts.setdefault(m.ligne_id, []).append(m)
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
    return render(request, "budget/v2_realise.html", {
        "budget": reel, "ar": ar, "dep": dep, "rec": rec, "k": k, "kr": kr,
        "aujourdhui": dt.date.today(),
    })


@login_required
def factures(request):
    d, refus = _page_delegation(request)
    if refus:
        return refus
    ar = annee_reelle()
    reel = _budget(d, ar, statut=Budget.APPROUVE)
    qs = Mouvement.objects.filter(ligne__budget=reel).select_related("ligne__poste", "cree_par")
    nature = request.GET.get("nature")
    if nature in (Mouvement.ENGAGE, Mouvement.FACTURE):
        qs = qs.filter(nature=nature)
    totaux = Mouvement.objects.filter(ligne__budget=reel).values("nature").annotate(t=Sum("montant"))
    totaux = {t["nature"]: t["t"] for t in totaux}
    return render(request, "budget/v2_factures.html", {
        "budget": reel, "ar": ar, "mouvements": qs, "nature": nature,
        "lignes": reel.lignes.select_related("poste"),
        "t_engage": totaux.get("E") or 0, "t_facture": totaux.get("F") or 0,
        "aujourdhui": dt.date.today(),
    })


@login_required
def historique(request):
    d, refus = _page_delegation(request)
    if refus:
        return refus
    journal = (Journal.objects.filter(Q(budget__delegation=d) | Q(budget__isnull=True, user__profil__delegation=d))
               .select_related("user", "budget")[:400])
    return render(request, "budget/v2_historique.html", {"journal": journal, "delegation": d})


# ---------------------------------------------------------------- enregistrement automatique (API)
def _detail_ou_ligne(request, data):
    d = _delegation(request.user)
    if data.get("id"):
        det = get_object_or_404(DetailPrevision.objects.select_related("ligne__budget", "ligne__poste"),
                                pk=data["id"], ligne__budget__delegation=d)
        return det.ligne, det
    ligne = get_object_or_404(LigneBudget.objects.select_related("budget", "poste"),
                              pk=data.get("ligne"), budget__delegation=d)
    return ligne, None


@login_required
@require_POST
def api_detail(request):
    data = _json(request)
    ligne, det = _detail_ou_ligne(request, data)
    if not ligne.budget.modifiable:
        return _refus("Budget verrouillé (soumis ou approuvé).")
    cible = f"{ligne.poste.compte} {ligne.poste.libelle}"
    if det is None:
        ordre = (ligne.details.aggregate(m=Max("ordre"))["m"] or 0) + 1
        det = DetailPrevision.objects.create(ligne=ligne, ordre=ordre, libelle=data.get("libelle", "")[:120],
                                             montant=_decimal(str(data.get("montant", ""))))
        _tracer(request.user, ligne.budget, "Détail ajouté", cible, "", det.libelle or "(nouvelle ligne)")
    else:
        champs = []  # on n'enregistre QUE le champ modifié (deux envois simultanés ne s'écrasent pas)
        if "libelle" in data and data["libelle"] != det.libelle:
            avant, det.libelle = det.libelle, data["libelle"][:120]
            _tracer(request.user, ligne.budget, "Libellé modifié", cible, avant or "vide", det.libelle or "vide",
                    objet=f"d{det.id}l")
            champs.append("libelle")
        if "montant" in data:
            nouveau = _decimal(str(data["montant"]))
            if nouveau != det.montant:
                avant, det.montant = det.montant, nouveau
                _tracer(request.user, ligne.budget, "Montant modifié",
                        f"{cible} › {det.libelle or 'détail'}", _e(avant), _e(nouveau), objet=f"d{det.id}m")
                champs.append("montant")
        if champs:
            det.save(update_fields=champs)
    total = _recalculer(ligne)
    return JsonResponse({"ok": True, "id": det.id, "prevision": str(total) if total is not None else None,
                         "heure": _heure()})


@login_required
@require_POST
def api_detail_supprimer(request, pk):
    det = get_object_or_404(DetailPrevision.objects.select_related("ligne__budget", "ligne__poste"),
                            pk=pk, ligne__budget__delegation=_delegation(request.user))
    ligne = det.ligne
    if not ligne.budget.modifiable:
        return _refus("Budget verrouillé (soumis ou approuvé).")
    _tracer(request.user, ligne.budget, "Détail supprimé", f"{ligne.poste.compte} {ligne.poste.libelle}",
            f"{det.libelle or 'détail'} · {_e(det.montant)}", "")
    det.delete()
    total = _recalculer(ligne)
    return JsonResponse({"ok": True, "prevision": str(total) if total is not None else None, "heure": _heure()})


@login_required
@require_POST
def api_commentaire(request, pk):
    ligne = get_object_or_404(LigneBudget.objects.select_related("budget", "poste"),
                              pk=pk, budget__delegation=_delegation(request.user))
    if not ligne.budget.modifiable:
        return _refus("Budget verrouillé (soumis ou approuvé).")
    texte = _json(request).get("texte", "").strip()
    if texte != ligne.commentaire:
        _tracer(request.user, ligne.budget, "Justification modifiée", f"{ligne.poste.compte} {ligne.poste.libelle}",
                ligne.commentaire or "vide", texte or "vide", objet=f"c{ligne.id}")
        ligne.commentaire = texte
        ligne.save(update_fields=["commentaire"])
    return JsonResponse({"ok": True, "heure": _heure()})


@login_required
@require_POST
def api_mouvement(request):
    data = _json(request)
    ligne = get_object_or_404(LigneBudget.objects.select_related("budget", "poste"), pk=data.get("ligne"),
                              budget__delegation=_delegation(request.user), budget__annee=annee_reelle())
    montant = _decimal(str(data.get("montant", "")))
    libelle = (data.get("libelle") or "").strip()
    if not libelle or not montant or montant <= 0:
        return _refus("Indiquez au moins un libellé et un montant positif.", 400)
    try:
        date = dt.date.fromisoformat(data.get("date") or "")
    except ValueError:
        date = dt.date.today()
    nature = data.get("nature") if data.get("nature") in (Mouvement.ENGAGE, Mouvement.FACTURE) else Mouvement.FACTURE
    m = Mouvement.objects.create(ligne=ligne, nature=nature, date=date, libelle=libelle[:120], montant=montant,
                                 fournisseur=(data.get("fournisseur") or "").strip()[:80], cree_par=request.user)
    quoi = "Facture ajoutée" if nature == Mouvement.FACTURE else "Engagement ajouté"
    _tracer(request.user, ligne.budget, quoi, f"{ligne.poste.compte} {ligne.poste.libelle}", "",
            f"{m.libelle}{' · ' + m.fournisseur if m.fournisseur else ''} · {_e(m.montant)}")
    messages.success(request, f"{quoi} : {m.libelle}, {_e(m.montant)} sur {ligne.poste.libelle}.")
    return JsonResponse({"ok": True, "id": m.id})


def _mon_mouvement(request, pk):
    return get_object_or_404(Mouvement.objects.select_related("ligne__budget", "ligne__poste"), pk=pk,
                             ligne__budget__delegation=_delegation(request.user))


@login_required
@require_POST
def api_mouvement_facturer(request, pk):
    m = _mon_mouvement(request, pk)
    if m.nature == Mouvement.ENGAGE:
        m.nature = Mouvement.FACTURE
        m.save(update_fields=["nature"])
        _tracer(request.user, m.ligne.budget, "Engagement passé en facturé",
                f"{m.ligne.poste.compte} {m.ligne.poste.libelle}", f"Engagé · {m.libelle} · {_e(m.montant)}",
                f"Facturé · {m.libelle} · {_e(m.montant)}")
        messages.success(request, f"« {m.libelle} » est passé en facturé.")
    return JsonResponse({"ok": True})


@login_required
@require_POST
def api_mouvement_supprimer(request, pk):
    m = _mon_mouvement(request, pk)
    quoi = "Engagement supprimé" if m.nature == Mouvement.ENGAGE else "Facture supprimée"
    _tracer(request.user, m.ligne.budget, quoi,
            f"{m.ligne.poste.compte} {m.ligne.poste.libelle}", f"{m.libelle} · {_e(m.montant)}", "")
    m.delete()
    messages.success(request, "Ligne supprimée (gardée dans l'historique).")
    return JsonResponse({"ok": True})


# ---------------------------------------------------------------- vue RAF (v2)
def _consolide(budget):
    """Totaux dépenses du réalisé : budget, engagé, facturé, reste, pourcentage consommé."""
    dep = [l for l in _conso(budget) if l.poste.sens == Poste.DEPENSE]
    k = {c: sum((getattr(l, c) for l in dep), Decimal(0)) for c in ("budget_vote", "engage", "facture", "reste")}
    k["pct"] = round(float((k["engage"] + k["facture"]) / k["budget_vote"] * 100)) if k["budget_vote"] else 0
    return k


@login_required
def raf_detail(request, pk):
    """Un budget, en deux onglets : Prévisionnel (détails déroulants) et Réalisé (engagé / facturé)."""
    from .views import raf_detail as decision  # approuver / renvoyer : logique inchangée
    if not est_raf(request.user):
        return redirect("accueil")
    if request.method == "POST":
        return decision(request, pk)
    budget = get_object_or_404(Budget.objects.select_related("delegation"), pk=pk)
    ar = annee_reelle()
    reel = _budget(budget.delegation, ar, statut=Budget.APPROUVE)
    conso = {l.poste_id: l for l in _conso(reel)}
    mvts = {}
    for m in Mouvement.objects.filter(ligne__budget=reel).select_related("cree_par"):
        mvts.setdefault(m.ligne_id, []).append(m)
    lignes = list(budget.lignes.select_related("poste").prefetch_related("details"))
    for l in lignes:
        c = conso.get(l.poste_id)
        l.budget_n = c.budget_vote if c else None
        l.realise_n = c.facture if c else None
        l.ecart_n = (round(float((l.prevision - l.budget_n) / l.budget_n * 100), 1)
                     if l.prevision is not None and l.budget_n else None)
    sections = [("Recettes", "R", [l for l in lignes if l.poste.sens == Poste.RECETTE]),
                ("Dépenses", "D", [l for l in lignes if l.poste.sens == Poste.DEPENSE])]
    reel_lignes = list(conso.values())
    for l in reel_lignes:
        l.mvts = mvts.get(l.id, [])
    dep = [l for l in reel_lignes if l.poste.sens == Poste.DEPENSE]
    vue = "realise" if request.GET.get("vue") == "realise" else "prevision"
    return render(request, "budget/v2_raf_detail.html", {
        "budget": budget, "sections": sections, "ar": ar, "ap": annee_prev(), "vue": vue,
        "dep": dep, "k": _consolide(reel), "etapes": ETAPES, "etape": _etape(budget),
        "journal": Journal.objects.filter(budget__delegation=budget.delegation).select_related("user", "budget")[:12],
    })


@login_required
def raf_suivi(request):
    """Réalisé de l'année en cours, toutes délégations : budget / engagé / facturé / reste."""
    if not est_raf(request.user):
        return redirect("accueil")
    from .models import Delegation
    ar = annee_reelle()
    lignes = []
    for d in Delegation.objects.all():
        reel = _budget(d, ar, statut=Budget.APPROUVE)
        k = _consolide(reel)
        k["delegation"], k["prev"] = d, Budget.objects.filter(delegation=d, annee=annee_prev()).first()
        lignes.append(k)
    t = {c: sum((x[c] for x in lignes), Decimal(0)) for c in ("budget_vote", "engage", "facture", "reste")}
    t["pct"] = round(float((t["engage"] + t["facture"]) / t["budget_vote"] * 100)) if t["budget_vote"] else 0
    derniers = (Mouvement.objects.filter(ligne__budget__annee=ar)
                .select_related("ligne__poste", "ligne__budget__delegation").order_by("-cree_le", "-id")[:10])
    return render(request, "budget/v2_raf_suivi.html", {"ar": ar, "lignes": lignes, "t": t, "derniers": derniers})


@login_required
def raf_historique(request):
    if not est_raf(request.user):
        return redirect("accueil")
    journal = Journal.objects.select_related("user", "budget__delegation")[:600]
    return render(request, "budget/v2_historique.html", {"journal": journal, "tout": True})
