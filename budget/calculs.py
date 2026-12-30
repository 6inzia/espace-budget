"""Les règles et les calculs du budget, partagés par toutes les pages."""
import datetime as dt
from decimal import Decimal, InvalidOperation

from django.db.models import Q, Sum
from django.utils import timezone

from .context import aujourdhui
from .models import Budget, Journal, LigneBudget, Mouvement, Poste

FUSION = dt.timedelta(seconds=90)  # frappes rapprochées sur un même champ = une seule ligne d'historique
MONTANT_MAX = Decimal("99999999.99")
ETAPES = [("brouillon", "Saisie"), ("soumis", "Soumis au RAF"), ("approuve", "Approuvé")]


class SaisieRefusee(ValueError):
    """Une saisie incorrecte, avec le message à montrer à la personne."""


def annee_reelle():
    """Année en cours = celle du « Réalisé ». Elle avance toute seule au 1er janvier."""
    return aujourdhui().year


def annee_prev():
    """Année suivante = celle du « Prévisionnel »."""
    return annee_reelle() + 1


def mois_choix():
    return [dt.date(annee_reelle(), m, 1) for m in range(1, 13)]


def est_raf(user):
    return user.is_authenticated and user.groups.filter(name="RAF").exists()


def delegation_de(user):
    profil = getattr(user, "profil", None)
    return profil.delegation if profil else None


def lire_montant(texte, maximum=MONTANT_MAX):
    """« 1 234,50 € » -> 1234.50. Champ vide -> None. SaisieRefusee si ce n'est pas un montant acceptable."""
    texte = "".join(str("" if texte is None else texte).split()).replace(",", ".").replace("€", "")
    if not texte:
        return None
    try:
        valeur = Decimal(texte)
    except InvalidOperation:
        raise SaisieRefusee("Montant non reconnu : écrivez un nombre.") from None
    if not valeur.is_finite():
        raise SaisieRefusee("Montant non reconnu : écrivez un nombre.")
    if abs(valeur) > maximum:
        raise SaisieRefusee("Montant trop grand.")
    return valeur.quantize(Decimal("0.01"))


def en_euros(v):
    """Montant lisible pour l'historique."""
    if v in (None, ""):
        return "vide"
    texte = f"{Decimal(v):,.2f}".replace(",", "\u202f").replace(".", ",")
    if texte.endswith(",00"):
        texte = texte[:-3]
    return texte + "\u00a0€"


def etape(budget):
    return {"brouillon": 0, "renvoye": 0, "soumis": 1, "approuve": 2}[budget.statut]


def avancement(budget):
    lignes = list(budget.lignes.all())
    faites = sum(1 for l in lignes if l.prevision is not None)
    return round(100 * faites / len(lignes)) if lignes else 0


def budget_de(delegation, annee, **defaults):
    """Le budget de l'année ; créé (avec tous les postes) s'il n'existe pas encore : c'est ce qui fait
    avancer les onglets tout seuls au changement d'année."""
    budget, _ = Budget.objects.get_or_create(delegation=delegation, annee=annee, defaults=defaults)
    deja = set(budget.lignes.values_list("poste_id", flat=True))
    for poste in Poste.objects.exclude(id__in=deja):
        LigneBudget.objects.create(budget=budget, poste=poste)
    return budget


def recalculer(ligne):
    montants = [d.montant for d in ligne.details.all() if d.montant is not None]
    ligne.prevision = sum(montants, Decimal(0)) if montants else None
    ligne.save(update_fields=["prevision"])
    ligne.budget.save(update_fields=["mis_a_jour"])
    return ligne.prevision


def consommation(budget):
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


def consolider(budget):
    """Totaux dépenses du réalisé : budget, engagé, facturé, reste, pourcentage consommé."""
    dep = [l for l in consommation(budget) if l.poste.sens == Poste.DEPENSE]
    k = {c: sum((getattr(l, c) for l in dep), Decimal(0)) for c in ("budget_vote", "engage", "facture", "reste")}
    k["pct"] = round(float((k["engage"] + k["facture"]) / k["budget_vote"] * 100)) if k["budget_vote"] else 0
    return k


def par_sens(lignes):
    """Les lignes en deux blocs, recettes puis dépenses."""
    return [("Recettes", "R", [l for l in lignes if l.poste.sens == Poste.RECETTE]),
            ("Dépenses", "D", [l for l in lignes if l.poste.sens == Poste.DEPENSE])]


def mouvements_par_ligne(budget):
    mouvements = {}
    for m in Mouvement.objects.filter(ligne__budget=budget).select_related("cree_par"):
        mouvements.setdefault(m.ligne_id, []).append(m)
    return mouvements


def tracer(user, budget, action, cible="", avant="", apres="", objet=""):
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
