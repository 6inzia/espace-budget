"""L'enregistrement automatique : chaque frappe est envoyée ici, sans bouton.

Une délégation ne peut modifier que ses propres lignes, et seulement si son budget n'est pas verrouillé.
"""
import datetime as dt
import json
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Max
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_POST

from .calculs import SaisieRefusee, annee_reelle, delegation_de, en_euros, lire_montant, recalculer, tracer
from .context import aujourdhui
from .models import DetailPrevision, LigneBudget, Mouvement


def _json(request):
    """Les données envoyées par la page, toujours sous forme de textes."""
    try:
        data = json.loads(request.body or "{}")
    except ValueError:
        return {}
    return {cle: "" if v is None else str(v) for cle, v in data.items()} if isinstance(data, dict) else {}


def _refus(texte, code=403):
    return JsonResponse({"ok": False, "erreur": texte}, status=code)


def _heure():
    return timezone.localtime().strftime("%H:%M:%S")


def enregistrement(vue):
    """Connexion et POST obligatoires ; une saisie incorrecte donne un message, jamais une page d'erreur."""
    @login_required
    @require_POST
    @wraps(vue)
    def protegee(request, *args, **kwargs):
        try:
            return vue(request, *args, **kwargs)
        except SaisieRefusee as e:
            return _refus(str(e), 400)
    return protegee


def _numero(texte):
    if not (texte or "").isdecimal():
        raise SaisieRefusee("Ligne inconnue.")
    return int(texte)


def _detail_ou_ligne(request, data):
    d = delegation_de(request.user)
    if data.get("id"):
        det = get_object_or_404(DetailPrevision.objects.select_related("ligne__budget", "ligne__poste"),
                                pk=_numero(data["id"]), ligne__budget__delegation=d)
        return det.ligne, det
    ligne = get_object_or_404(LigneBudget.objects.select_related("budget", "poste"),
                              pk=_numero(data.get("ligne")), budget__delegation=d)
    return ligne, None


@enregistrement
def api_detail(request):
    data = _json(request)
    ligne, det = _detail_ou_ligne(request, data)
    if not ligne.budget.modifiable:
        return _refus("Budget verrouillé (soumis ou approuvé).")
    montant = lire_montant(data.get("montant"))
    cible = f"{ligne.poste.compte} {ligne.poste.libelle}"
    if det is None:
        ordre = (ligne.details.aggregate(m=Max("ordre"))["m"] or 0) + 1
        det = DetailPrevision.objects.create(ligne=ligne, ordre=ordre, libelle=data.get("libelle", "")[:120],
                                             montant=montant)
        tracer(request.user, ligne.budget, "Détail ajouté", cible, "", det.libelle or "(nouvelle ligne)")
    else:
        champs = []  # on n'enregistre QUE le champ modifié (deux envois simultanés ne s'écrasent pas)
        if "libelle" in data and data["libelle"] != det.libelle:
            avant, det.libelle = det.libelle, data["libelle"][:120]
            tracer(request.user, ligne.budget, "Libellé modifié", cible, avant or "vide", det.libelle or "vide",
                   objet=f"d{det.id}l")
            champs.append("libelle")
        if "montant" in data and montant != det.montant:
            avant, det.montant = det.montant, montant
            tracer(request.user, ligne.budget, "Montant modifié",
                   f"{cible} › {det.libelle or 'détail'}", en_euros(avant), en_euros(montant), objet=f"d{det.id}m")
            champs.append("montant")
        if champs:
            det.save(update_fields=champs)
    total = recalculer(ligne)
    return JsonResponse({"ok": True, "id": det.id, "prevision": str(total) if total is not None else None,
                         "heure": _heure()})


@enregistrement
def api_detail_supprimer(request, pk):
    det = get_object_or_404(DetailPrevision.objects.select_related("ligne__budget", "ligne__poste"),
                            pk=pk, ligne__budget__delegation=delegation_de(request.user))
    ligne = det.ligne
    if not ligne.budget.modifiable:
        return _refus("Budget verrouillé (soumis ou approuvé).")
    tracer(request.user, ligne.budget, "Détail supprimé", f"{ligne.poste.compte} {ligne.poste.libelle}",
           f"{det.libelle or 'détail'} · {en_euros(det.montant)}", "")
    det.delete()
    total = recalculer(ligne)
    return JsonResponse({"ok": True, "prevision": str(total) if total is not None else None, "heure": _heure()})


@enregistrement
def api_commentaire(request, pk):
    ligne = get_object_or_404(LigneBudget.objects.select_related("budget", "poste"),
                              pk=pk, budget__delegation=delegation_de(request.user))
    if not ligne.budget.modifiable:
        return _refus("Budget verrouillé (soumis ou approuvé).")
    texte = _json(request).get("texte", "").strip()
    if texte != ligne.commentaire:
        tracer(request.user, ligne.budget, "Justification modifiée", f"{ligne.poste.compte} {ligne.poste.libelle}",
               ligne.commentaire or "vide", texte or "vide", objet=f"c{ligne.id}")
        ligne.commentaire = texte
        ligne.save(update_fields=["commentaire"])
    return JsonResponse({"ok": True, "heure": _heure()})


@enregistrement
def api_mouvement(request):
    data = _json(request)
    ligne = get_object_or_404(LigneBudget.objects.select_related("budget", "poste"), pk=_numero(data.get("ligne")),
                              budget__delegation=delegation_de(request.user), budget__annee=annee_reelle())
    montant = lire_montant(data.get("montant"))
    libelle = (data.get("libelle") or "").strip()
    if not libelle or not montant or montant <= 0:
        return _refus("Indiquez au moins un libellé et un montant positif.", 400)
    try:
        date = dt.date.fromisoformat(data.get("date") or "")
    except ValueError:
        date = aujourdhui()
    nature = data.get("nature") if data.get("nature") in (Mouvement.ENGAGE, Mouvement.FACTURE) else Mouvement.FACTURE
    m = Mouvement.objects.create(ligne=ligne, nature=nature, date=date, libelle=libelle[:120], montant=montant,
                                 fournisseur=(data.get("fournisseur") or "").strip()[:80], cree_par=request.user)
    quoi = "Facture ajoutée" if nature == Mouvement.FACTURE else "Engagement ajouté"
    tracer(request.user, ligne.budget, quoi, f"{ligne.poste.compte} {ligne.poste.libelle}", "",
           f"{m.libelle}{' · ' + m.fournisseur if m.fournisseur else ''} · {en_euros(m.montant)}")
    messages.success(request, f"{quoi} : {m.libelle}, {en_euros(m.montant)} sur {ligne.poste.libelle}.")
    return JsonResponse({"ok": True, "id": m.id})


def _mon_mouvement(request, pk):
    return get_object_or_404(Mouvement.objects.select_related("ligne__budget", "ligne__poste"), pk=pk,
                             ligne__budget__delegation=delegation_de(request.user))


@enregistrement
def api_mouvement_facturer(request, pk):
    m = _mon_mouvement(request, pk)
    if m.nature == Mouvement.ENGAGE:
        m.nature = Mouvement.FACTURE
        m.save(update_fields=["nature"])
        tracer(request.user, m.ligne.budget, "Engagement passé en facturé",
               f"{m.ligne.poste.compte} {m.ligne.poste.libelle}", f"Engagé · {m.libelle} · {en_euros(m.montant)}",
               f"Facturé · {m.libelle} · {en_euros(m.montant)}")
        messages.success(request, f"« {m.libelle} » est passé en facturé.")
    return JsonResponse({"ok": True})


@enregistrement
def api_mouvement_supprimer(request, pk):
    m = _mon_mouvement(request, pk)
    quoi = "Engagement supprimé" if m.nature == Mouvement.ENGAGE else "Facture supprimée"
    tracer(request.user, m.ligne.budget, quoi,
           f"{m.ligne.poste.compte} {m.ligne.poste.libelle}", f"{m.libelle} · {en_euros(m.montant)}", "")
    m.delete()
    messages.success(request, "Ligne supprimée (gardée dans l'historique).")
    return JsonResponse({"ok": True})
