"""Tests de l'espace budget :  python manage.py test"""
import json
import os
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from .calculs import SaisieRefusee, annee_prev, annee_reelle, consolider, lire_montant
from .models import Budget, DetailPrevision, Journal, Mouvement, SaisieHeures


class LireMontant(SimpleTestCase):
    def test_ecritures_acceptees(self):
        for texte, attendu in [("1 234,50 €", "1234.50"), ("1\u202f234", "1234"), ("12,", "12"), ("-5", "-5"), ("0,005", "0")]:
            self.assertEqual(lire_montant(texte), Decimal(attendu), texte)
        for vide in ("", "  ", None):
            self.assertIsNone(lire_montant(vide))

    def test_ecritures_refusees(self):
        for texte in ("abc", "1,2,3", "-", "NaN", "Infinity", "1e30", "99999999999999"):
            with self.assertRaises(SaisieRefusee, msg=texte):
                lire_montant(texte)


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        with open(os.devnull, "w") as rien:
            call_command("seed_demo", verbosity=0, stdout=rien)
        cls.raf = User.objects.get(username="raf")
        # La démonstration contient une délégation dans chaque situation.
        cls.en_saisie, cls.soumise, cls.renvoyee = (
            User.objects.get(profil__delegation__budget__annee=annee_prev(), profil__delegation__budget__statut=statut)
            for statut in (Budget.BROUILLON, Budget.SOUMIS, Budget.RENVOYE))

    def budget(self, user, annee=None):
        return Budget.objects.get(delegation=user.profil.delegation, annee=annee or annee_prev())

    def envoyer(self, user, nom, *args, **data):
        self.client.force_login(user)
        return self.client.post(reverse(nom, args=args), json.dumps(data), content_type="application/json")

    def decider(self, budget, **data):
        self.client.force_login(self.raf)
        self.client.post(reverse("raf_detail", args=[budget.pk]), data)
        budget.refresh_from_db()
        return budget.statut


class Saisie(Base):
    def setUp(self):
        self.detail = DetailPrevision.objects.filter(ligne__budget=self.budget(self.en_saisie), montant__isnull=False).first()

    def test_le_total_du_poste_suit_ses_details(self):
        r = self.envoyer(self.en_saisie, "api_detail", id=self.detail.pk, montant="1 000,50")
        ligne = self.detail.ligne
        ligne.refresh_from_db()
        self.assertEqual(ligne.prevision, sum(d.montant or 0 for d in ligne.details.all()))
        self.assertEqual(Decimal(r.json()["prevision"]), ligne.prevision)

    def test_montant_refuse_sans_rien_abimer(self):
        for montant in ("abc", "NaN", "Infinity", "1e30", "99999999999999"):
            r = self.envoyer(self.en_saisie, "api_detail", id=self.detail.pk, montant=montant)
            self.assertEqual((r.status_code, r.json()["ok"]), (400, False), montant)
        avant = self.detail.montant
        self.detail.refresh_from_db()
        self.assertEqual(self.detail.montant, avant)
        self.assertEqual(self.client.get(reverse("prevision")).status_code, 200)

    def test_ajout_refuse_ne_cree_pas_de_ligne(self):
        nombre = DetailPrevision.objects.count()
        self.assertEqual(self.envoyer(self.en_saisie, "api_detail", ligne=self.detail.ligne_id, montant="NaN").status_code, 400)
        self.assertEqual(DetailPrevision.objects.count(), nombre)

    def test_envois_mal_formes(self):
        for data in ({}, {"ligne": "abc"}, {"id": "abc"}, {"ligne": None}):
            self.assertEqual(self.envoyer(self.en_saisie, "api_detail", **data).status_code, 400, data)
        for corps in ("[]", "12", "pas du json"):
            r = self.client.post(reverse("api_detail"), corps, content_type="application/json")
            self.assertEqual(r.status_code, 400, corps)

    def test_historique_avant_apres(self):
        self.envoyer(self.en_saisie, "api_detail", id=self.detail.pk, montant="1111")
        self.envoyer(self.en_saisie, "api_detail", id=self.detail.pk, montant="2222")      # frappes rapprochées : une seule trace
        traces = Journal.objects.filter(objet=f"d{self.detail.pk}m")
        self.assertEqual(traces.count(), 1)
        self.assertEqual(traces[0].apres, "2\u202f222\u00a0€")

    def test_budget_soumis_verrouille(self):
        detail = DetailPrevision.objects.filter(ligne__budget=self.budget(self.soumise)).first()
        self.assertEqual(self.envoyer(self.soumise, "api_detail", id=detail.pk, montant="1").status_code, 403)
        self.assertEqual(self.envoyer(self.soumise, "api_detail_supprimer", detail.pk).status_code, 403)
        self.assertEqual(self.envoyer(self.soumise, "api_commentaire", detail.ligne_id, texte="x").status_code, 403)


class Circuit(Base):
    def test_soumettre_demande_tous_les_postes(self):
        for user, attendu in ((self.en_saisie, Budget.BROUILLON), (self.renvoyee, Budget.SOUMIS)):
            self.client.force_login(user)
            self.client.post(reverse("prevision"), {"action": "soumettre"})
            self.assertEqual(self.budget(user).statut, attendu)

    def test_approuver_puis_plus_rien(self):
        budget = self.budget(self.soumise)
        self.assertEqual(self.decider(budget, action="approuver"), Budget.APPROUVE)
        self.assertEqual(self.decider(budget, action="renvoyer", motif="Trop tard"), Budget.APPROUVE)

    def test_renvoyer_demande_un_motif(self):
        budget = self.budget(self.soumise)
        self.assertEqual(self.decider(budget, action="renvoyer", motif="  "), Budget.SOUMIS)
        self.assertEqual(self.decider(budget, action="renvoyer", motif="Préciser les loyers"), Budget.RENVOYE)
        self.assertTrue(budget.modifiable)

    def test_un_budget_non_soumis_ne_peut_pas_etre_approuve(self):
        for user in (self.en_saisie, self.renvoyee):
            avant = self.budget(user).statut
            self.assertEqual(self.decider(self.budget(user), action="approuver"), avant)


class Factures(Base):
    def test_un_engagement_devient_une_facture(self):
        ligne = self.budget(self.en_saisie, annee_reelle()).lignes.filter(poste__sens="D").first()
        avant = consolider(ligne.budget)
        r = self.envoyer(self.en_saisie, "api_mouvement", ligne=ligne.pk, nature="E", libelle="Commande", montant="100")
        engage = consolider(ligne.budget)
        self.assertEqual((engage["engage"] - avant["engage"], avant["reste"] - engage["reste"]), (100, 100))
        self.envoyer(self.en_saisie, "api_mouvement_facturer", r.json()["id"])
        facture = consolider(ligne.budget)
        self.assertEqual((facture["engage"], facture["facture"], facture["reste"]),
                         (avant["engage"], avant["facture"] + 100, engage["reste"]))

    def test_facture_incomplete_refusee(self):
        ligne = self.budget(self.en_saisie, annee_reelle()).lignes.first()
        for data in ({"libelle": "", "montant": "10"}, {"libelle": "x", "montant": "-10"}, {"libelle": "x", "montant": "NaN"}):
            self.assertEqual(self.envoyer(self.en_saisie, "api_mouvement", ligne=ligne.pk, **data).status_code, 400, data)

    def test_suppression_gardee_dans_l_historique(self):
        m = Mouvement.objects.filter(ligne__budget=self.budget(self.en_saisie, annee_reelle())).first()
        self.envoyer(self.en_saisie, "api_mouvement_supprimer", m.pk)
        self.assertFalse(Mouvement.objects.filter(pk=m.pk).exists())
        self.assertTrue(Journal.objects.filter(action__endswith="supprimée", avant__startswith=m.libelle).exists()
                        or Journal.objects.filter(action__endswith="supprimé", avant__startswith=m.libelle).exists())


class Cloisonnement(Base):
    def test_une_delegation_ne_touche_pas_aux_autres(self):
        prevu, reel = self.budget(self.renvoyee), self.budget(self.renvoyee, annee_reelle())
        detail = DetailPrevision.objects.filter(ligne__budget=prevu).first()
        facture = Mouvement.objects.filter(ligne__budget=reel).first()
        for nom, args, data in [("api_detail", [], {"id": detail.pk, "montant": "1"}), ("api_detail", [], {"ligne": detail.ligne_id}),
                                ("api_detail_supprimer", [detail.pk], {}), ("api_commentaire", [detail.ligne_id], {"texte": "x"}),
                                ("api_mouvement", [], {"ligne": facture.ligne_id, "libelle": "x", "montant": "1"}),
                                ("api_mouvement_facturer", [facture.pk], {}), ("api_mouvement_supprimer", [facture.pk], {})]:
            self.assertEqual(self.envoyer(self.en_saisie, nom, *args, **data).status_code, 404, nom)

    def test_pages_du_raf_reservees(self):
        budget = self.budget(self.soumise)
        for user in (None, self.en_saisie):
            self.client.logout()
            if user:
                self.client.force_login(user)
            for nom, args in [("raf_liste", []), ("raf_suivi", []), ("raf_historique", []), ("raf_consolidation", []),
                              ("raf_export", []), ("raf_detail", [budget.pk])]:
                self.assertRedirects(self.client.get(reverse(nom, args=args)), reverse("accueil"), fetch_redirect_response=False)
            self.client.post(reverse("raf_detail", args=[budget.pk]), {"action": "approuver"})
        self.assertEqual(self.budget(self.soumise).statut, Budget.SOUMIS)

    def test_enregistrer_demande_une_connexion_et_un_envoi(self):
        self.assertEqual(self.client.post(reverse("api_detail")).status_code, 302)
        self.client.force_login(self.en_saisie)
        self.assertEqual(self.client.get(reverse("api_detail")).status_code, 405)


class Pages(Base):
    def test_toutes_les_pages(self):
        communes = ["visite", "mes_heures"]
        for user, noms in ((self.en_saisie, ["prevision", "realise", "factures", "historique"]),
                           (self.raf, ["raf_liste", "raf_suivi", "raf_historique", "raf_consolidation", "raf_export"])):
            self.client.force_login(user)
            for nom in communes + noms:
                self.assertEqual(self.client.get(reverse(nom)).status_code, 200, nom)
        for vue in ("prevision", "realise"):
            self.assertEqual(self.client.get(reverse("raf_detail", args=[self.budget(self.soumise).pk]), {"vue": vue}).status_code, 200)

    def test_heures(self):
        self.client.force_login(self.en_saisie)
        saisie = SaisieHeures.objects.filter(user=self.en_saisie).first()
        url, champ = f"{reverse('mes_heures')}?mois={saisie.mois:%Y-%m}", f"h_{saisie.produit_id}"
        for texte, attendu in (("12,5", Decimal("12.5")), ("-3", Decimal("12.5")), ("NaN", Decimal("12.5")), ("5000", Decimal("12.5"))):
            self.client.post(url, {champ: texte})
            saisie.refresh_from_db()
            self.assertEqual(saisie.heures, attendu, texte)

    def test_date_de_demonstration(self):
        with override_settings(BUDGET_DATE="2026-12-30"):
            self.assertEqual((annee_reelle(), annee_prev()), (2026, 2027))
