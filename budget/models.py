"""Les données de la maquette budget.

Délégation -> Budget (une année) -> lignes (un poste = un compte budgétaire).
Chaque action importante est écrite dans le Journal (qui a fait quoi, quand).
Les heures par produit sont saisies par personne et par mois.
"""
from decimal import Decimal

from django.conf import settings
from django.db import models


class Delegation(models.Model):
    code = models.CharField(max_length=10, unique=True)
    nom = models.CharField(max_length=80)

    class Meta:
        ordering = ["nom"]

    def __str__(self):
        return self.nom


class Profil(models.Model):
    """Relie un compte à sa délégation. Les comptes du groupe « RAF » voient tout."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profil")
    delegation = models.ForeignKey(Delegation, null=True, blank=True, on_delete=models.SET_NULL)

    def __str__(self):
        return f"{self.user} ({self.delegation or 'RAF'})"


class Poste(models.Model):
    RECETTE, DEPENSE = "R", "D"
    SENS = [(RECETTE, "Recette"), (DEPENSE, "Dépense")]

    compte = models.CharField("compte", max_length=10)
    libelle = models.CharField("libellé", max_length=80)
    sens = models.CharField(max_length=1, choices=SENS)
    ordre = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-sens", "ordre"]

    def __str__(self):
        return f"{self.compte} {self.libelle}"


class Budget(models.Model):
    BROUILLON, SOUMIS, APPROUVE, RENVOYE = "brouillon", "soumis", "approuve", "renvoye"
    STATUTS = [
        (BROUILLON, "En cours de saisie"),
        (SOUMIS, "Soumis au RAF"),
        (APPROUVE, "Approuvé"),
        (RENVOYE, "Renvoyé pour correction"),
    ]

    delegation = models.ForeignKey(Delegation, on_delete=models.CASCADE)
    annee = models.PositiveIntegerField()
    statut = models.CharField(max_length=10, choices=STATUTS, default=BROUILLON)
    motif_renvoi = models.TextField(blank=True)
    mis_a_jour = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("delegation", "annee")]
        ordering = ["delegation__nom"]

    def __str__(self):
        return f"Budget {self.annee} – {self.delegation}"

    @property
    def modifiable(self):
        return self.statut in (self.BROUILLON, self.RENVOYE)

    def total(self, sens, champ="prevision"):
        return sum((getattr(l, champ) or Decimal(0)) for l in self.lignes.all() if l.poste.sens == sens)

    @property
    def total_recettes(self):
        return self.total(Poste.RECETTE)

    @property
    def total_depenses(self):
        return self.total(Poste.DEPENSE)

    @property
    def resultat(self):
        return self.total_recettes - self.total_depenses


class LigneBudget(models.Model):
    budget = models.ForeignKey(Budget, on_delete=models.CASCADE, related_name="lignes")
    poste = models.ForeignKey(Poste, on_delete=models.PROTECT)
    realise_n1 = models.DecimalField("réalisé N-1", max_digits=12, decimal_places=2, default=0)
    prevision = models.DecimalField("prévision", max_digits=12, decimal_places=2, null=True, blank=True)
    commentaire = models.TextField(blank=True)

    class Meta:
        unique_together = [("budget", "poste")]
        ordering = ["-poste__sens", "poste__ordre"]

    @property
    def ecart_pct(self):
        if self.prevision is None or not self.realise_n1:
            return None
        return (self.prevision - self.realise_n1) / self.realise_n1 * 100


class DetailPrevision(models.Model):
    """Une ligne de détail sous un poste (ex. « Cahiers » 103 €). La prévision du poste = somme des détails."""
    ligne = models.ForeignKey(LigneBudget, on_delete=models.CASCADE, related_name="details")
    libelle = models.CharField(max_length=120, blank=True)
    montant = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    ordre = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["ordre", "id"]


class Mouvement(models.Model):
    """Ce qui consomme le budget de l'année : un engagement (commande) ou une facture."""
    ENGAGE, FACTURE = "E", "F"
    NATURES = [(ENGAGE, "Engagé"), (FACTURE, "Facturé")]

    ligne = models.ForeignKey(LigneBudget, on_delete=models.CASCADE, related_name="mouvements")
    nature = models.CharField(max_length=1, choices=NATURES, default=FACTURE)
    date = models.DateField()
    fournisseur = models.CharField(max_length=80, blank=True)
    libelle = models.CharField(max_length=120)
    montant = models.DecimalField(max_digits=12, decimal_places=2)
    cree_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-id"]


class Journal(models.Model):
    """Piste d'audit : qui a fait quoi, sur quoi, quand, avec l'ancienne et la nouvelle valeur."""
    date = models.DateTimeField(auto_now=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    budget = models.ForeignKey(Budget, null=True, blank=True, on_delete=models.CASCADE, related_name="journal")
    action = models.CharField(max_length=200)
    cible = models.CharField(max_length=200, blank=True)
    avant = models.CharField(max_length=200, blank=True)
    apres = models.CharField(max_length=200, blank=True)
    objet = models.CharField(max_length=60, blank=True, help_text="regroupe les frappes successives sur un même champ")

    class Meta:
        ordering = ["-date"]


class Produit(models.Model):
    code = models.CharField(max_length=10, unique=True)
    libelle = models.CharField(max_length=80)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} – {self.libelle}"


class SaisieHeures(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    mois = models.DateField(help_text="premier jour du mois")
    produit = models.ForeignKey(Produit, on_delete=models.PROTECT)
    heures = models.DecimalField(max_digits=6, decimal_places=1, default=0)

    class Meta:
        unique_together = [("user", "mois", "produit")]
