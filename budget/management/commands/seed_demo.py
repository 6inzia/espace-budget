"""Remplit la maquette avec des données FICTIVES (aucune vraie donnée).

    python manage.py seed_demo

Efface et recrée : 3 délégations, 1 compte par délégation, 1 compte RAF,
des postes budgétaires, des produits et quelques heures saisies.
Les identifiants de démonstration sont dans README.md.
"""
import datetime as dt
import random
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand

from budget.context import aujourdhui
from budget.models import (Budget, Delegation, DetailPrevision, Journal, LigneBudget, Mouvement, Poste, Produit,
                           Profil, SaisieHeures)

MOT_DE_PASSE_DEMO = "demo2027"
AR = aujourdhui().year   # année du « Réalisé »
ANNEE = AR + 1               # année du « Prévisionnel »

POSTES = [
    ("706100", "Service A", "R"), ("706200", "Service B", "R"),
    ("706300", "Contrôles de réalisation", "R"), ("706400", "Audits", "R"),
    ("641000", "Salaires et charges", "D"), ("622600", "Honoraires des auditeurs", "D"),
    ("625100", "Déplacements", "D"), ("613200", "Loyers et charges locatives", "D"),
    ("618500", "Formation", "D"), ("626000", "Téléphone et informatique", "D"),
    ("606400", "Fournitures de bureau", "D"),
]
BASES = {"706100": 900_000, "706200": 250_000, "706300": 180_000, "706400": 220_000,
         "641000": 820_000, "622600": 210_000, "625100": 60_000, "613200": 95_000,
         "618500": 18_000, "626000": 24_000, "606400": 9_000}
PRODUITS = [("P01", "Service A : première demande"), ("P02", "Service A : renouvellement"),
            ("P03", "Service B"), ("P04", "Contrôle de réalisation"), ("P05", "Audit")]
DETAILS = {
    "706100": ["Premières demandes", "Renouvellements", "Révisions"],
    "706200": ["Demandes initiales", "Suivis annuels"],
    "706300": ["Contrôles programmés", "Contrôles sur demande"],
    "706400": ["Audits initiaux", "Audits de suivi"],
    "641000": ["Salaires bruts", "Charges sociales", "Primes"],
    "622600": ["Auditeurs externes", "Experts techniques"],
    "625100": ["Trains et avions", "Hôtels", "Indemnités kilométriques"],
    "613200": ["Loyer des bureaux", "Charges locatives"],
    "618500": ["Formations métier", "Formations bureautique"],
    "626000": ["Abonnements téléphone", "Licences logiciels"],
    "606400": ["Cahiers et carnets", "Ramettes de papier", "Petites fournitures"],
}
MENSUELS = {"706100": "Facturation service A", "706200": "Facturation service B",
            "706300": "Facturation contrôles", "706400": "Facturation audits",
            "641000": "Paie", "613200": "Loyer et charges"}
ACHATS = {
    "622600": [("Cabinet Audit Conseil (démo)", "Missions d'audit"), ("Expertise Exemple (démo)", "Expertise technique")],
    "625100": [("Voyages Express (démo)", "Billets de train"), ("Hôtel du Centre (démo)", "Nuitées audits")],
    "618500": [("Formapro (démo)", "Formation réglementation"), ("Formapro (démo)", "Formation Excel")],
    "626000": [("Télécom Exemple (démo)", "Forfaits mobiles"), ("Logiciels & Cie (démo)", "Licences bureautique")],
    "606400": [("Papeterie Martin (démo)", "Cahiers et carnets"), ("Bureau Plus (démo)", "Ramettes de papier"),
               ("Bureau Plus (démo)", "Stylos et classeurs")],
}
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre"]
DELEGATIONS = [("1", "Délégation 1 (démo)", 1.0), ("2", "Délégation 2 (démo)", 1.25),
               ("3", "Délégation 3 (démo)", 0.8)]


def cent(x):
    """Arrondi à la centaine d'euros."""
    return (Decimal(x) / 100).quantize(Decimal("1")) * 100


def details(ligne, rnd):
    """Découpe la prévision d'un poste en 2-3 lignes de détail qui s'additionnent."""
    noms = DETAILS[ligne.poste.compte]
    poids = [rnd.uniform(1, 3) for _ in noms]
    reste = ligne.prevision
    for i, (nom, w) in enumerate(zip(noms, poids)):
        m = reste if i == len(noms) - 1 else (ligne.prevision * Decimal(w / sum(poids))).quantize(Decimal("10"))
        DetailPrevision.objects.create(ligne=ligne, libelle=nom, montant=m, ordre=i + 1)
        reste -= m


def mouvements(ligne, rnd, user):
    """Réalisé de l'année en cours : 85 à 95 % facturé, quelques engagements en attente."""
    compte, budget = ligne.poste.compte, ligne.prevision
    facture = budget * Decimal(str(rnd.uniform(0.85, 0.95)))
    if compte in MENSUELS:
        for i, mois in enumerate(MOIS):
            Mouvement.objects.create(ligne=ligne, nature="F", date=dt.date(AR, i + 1, 28), libelle=f"{MENSUELS[compte]} {mois}",
                                     fournisseur="", montant=(facture / len(MOIS)).quantize(Decimal("1")), cree_par=user)
        return
    achats = ACHATS[compte]
    n = rnd.randint(4, 7)
    for i in range(n):
        f, lib = achats[i % len(achats)]
        Mouvement.objects.create(ligne=ligne, nature="F", date=dt.date(AR, 1 + (i * 10) // n, rnd.randint(2, 27)),
                                 fournisseur=f, libelle=lib, montant=(facture / n).quantize(Decimal("1")), cree_par=user)
    f, lib = achats[0]
    Mouvement.objects.create(ligne=ligne, nature="E", date=dt.date(AR, 12, rnd.randint(1, 15)), fournisseur=f,
                             libelle=f"{lib} (commande)", montant=(budget * Decimal("0.04")).quantize(Decimal("10")), cree_par=user)


class Command(BaseCommand):
    help = "Crée des données fictives pour la maquette budget."

    def handle(self, *args, **opts):
        rnd = random.Random(2027)
        for m in (SaisieHeures, Journal, Mouvement, DetailPrevision, LigneBudget, Budget, Profil, Poste, Produit, Delegation):
            m.objects.all().delete()
        User.objects.filter(username__in=["delegation_1", "delegation_2", "delegation_3", "daf", "raf", "admin"]).delete()

        Group.objects.filter(name="DAF").delete()
        daf_groupe, _ = Group.objects.get_or_create(name="RAF")
        postes = [Poste.objects.create(compte=c, libelle=l, sens=s, ordre=i) for i, (c, l, s) in enumerate(POSTES)]
        produits = [Produit.objects.create(code=c, libelle=l) for c, l in PRODUITS]

        daf = User.objects.create_user("raf", password=MOT_DE_PASSE_DEMO, first_name="Responsable administratif", last_name="et financier (démo)")
        daf.groups.add(daf_groupe)
        Profil.objects.create(user=daf)
        User.objects.create_superuser("admin", password=MOT_DE_PASSE_DEMO)

        for code, nom, poids in DELEGATIONS:
            d = Delegation.objects.create(code=code, nom=nom)
            u = User.objects.create_user(f"delegation_{code}", password=MOT_DE_PASSE_DEMO,
                                         first_name="Directeur", last_name=f"délégation {code} (démo)")
            Profil.objects.create(user=u, delegation=d)
            base26 = {}
            reel = Budget.objects.create(delegation=d, annee=AR, statut=Budget.APPROUVE)
            b = Budget.objects.create(delegation=d, annee=ANNEE)
            for p in postes:
                lr = LigneBudget.objects.create(budget=reel, poste=p,
                                                prevision=cent(BASES[p.compte] * poids * rnd.uniform(0.9, 1.1)))
                mouvements(lr, rnd, u)
                fait = sum(m.montant for m in lr.mouvements.filter(nature="F"))
                LigneBudget.objects.create(budget=b, poste=p, realise_n1=fait)
                base26[p.compte] = lr.prevision
            Journal.objects.create(user=daf, budget=reel, action="Budget approuvé", cible=f"Prévisionnel {AR}")

            lignes = list(b.lignes.select_related("poste"))
            if code == "1":  # en cours de saisie : la moitié des lignes remplies
                for l in [l for l in lignes if l.poste.sens == "R"] + [l for l in lignes if l.poste.sens == "D"][:2]:
                    l.prevision = cent(base26[l.poste.compte] * Decimal("1.03"))
                    l.save()
                    details(l, rnd)
                Journal.objects.create(user=u, budget=b, action="Détail ajouté", cible="706100 Service A",
                                       apres="Premières demandes")
            else:
                for l in lignes:
                    l.prevision = cent(base26[l.poste.compte] * Decimal(str(rnd.choice([1.0, 1.02, 1.04, 0.98]))))
                    l.save()
                sal = next(l for l in lignes if l.poste.compte == "641000")
                sal.prevision = cent(base26["641000"] * Decimal("1.08"))
                sal.commentaire = "Une personne en plus à l'instruction : +15 % de dossiers reçus en 2026."
                sal.save()
                for l in lignes:
                    details(l, rnd)
                dep = next(l for l in lignes if l.poste.compte == "625100")
                dep.commentaire = "Plus d'audits sur site prévus en 2027 (nouveaux clients)."
                dep.save()
                Journal.objects.create(user=u, budget=b, action="Budget soumis au RAF", cible=f"Prévisionnel {ANNEE}")
                b.statut = Budget.SOUMIS
                if code == "2":
                    b.statut = Budget.RENVOYE
                    b.motif_renvoi = "La hausse des salaires (+8 %) doit être détaillée : quel poste, à partir de quand ?"
                    Journal.objects.create(user=daf, budget=b, action=f"Budget renvoyé : {b.motif_renvoi}")
                b.save()

            for mois in (dt.date(AR, 11, 1), dt.date(AR, 12, 1)):
                for pr in produits:
                    SaisieHeures.objects.create(user=u, mois=mois, produit=pr,
                                                heures=Decimal(rnd.choice([0, 4, 8, 12, 16, 20, 30])))

        self.stdout.write(self.style.SUCCESS("Données fictives créées (voir README.md pour les comptes)."))
