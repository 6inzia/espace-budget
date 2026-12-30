# Espace budget

Maquette d'un budget en ligne : chaque délégation saisit ses prévisions, le responsable financier approuve ou renvoie, et les montants se consolident.

Projet de démonstration. **Toutes les données sont inventées.**

**Voir la démonstration : https://6inzia.github.io/espace-budget/** (un seul fichier, `index.html` : on clique partout, rien n'est enregistré)

## Ce qu'il montre

- Saisie façon tableur, avec enregistrement automatique
- Circuit de validation : soumettre, approuver, renvoyer avec un motif
- Suivi du réalisé, des engagements et des factures
- Historique : qui a modifié quoi, avec l'ancienne et la nouvelle valeur
- Une visite animée au défilement (`/visite/`), en CSS et JavaScript sans bibliothèque, dont la mise en scène s'inspire de rhodeskin.com

## Lancer

Python 3.12 et Django 5.2 :

```
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

Comptes de démonstration : `delegation_1`, `delegation_2`, `delegation_3`, `raf` (mot de passe `demo2027`).

Tests : `python manage.py test`

## Le code, dossier `budget/`

- `models.py` : les données
- `calculs.py` : les règles et les calculs
- `views.py`, `views_delegation.py`, `views_raf.py` : les pages
- `api.py` : l'enregistrement automatique
- `tests.py` : les tests
