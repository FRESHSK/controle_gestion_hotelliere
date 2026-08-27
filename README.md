# PMS · Contrôle de gestion — Phase 1 (Import + Dashboard)

Application Django interne pour piloter l'occupation, le CA et le revenue
management d'un hôtel à partir d'un export Excel. **Aucune donnée n'est
stockée** : chaque import est recalculé entièrement en mémoire et vit le
temps de la session de navigation (rien en base, rien sur disque).

## Installation

```bash
python3 -m venv venv
source venv/bin/activate          # Windows : venv\Scripts\activate
pip install -r requirements.txt
python3 manage.py runserver
```

Ouvrir http://127.0.0.1:8000/ — l'écran d'import s'affiche directement (pas
de compte, pas de connexion : outil mono-utilisateur).

Trois fichiers d'exemple sont fournis :
- `export_reservations_fevrier.xlsx` (période fixe février 2025, inclut un
  cas de chambre re-réservée plus tard dans la période par une autre
  réservation — chambre 101).
- `export_reservations_2026.xlsx` (période 20/08 → 29/08/2026, glissante
  autour de la date du jour réelle : pratique pour voir tout de suite des
  valeurs non nulles sur les KPIs « aujourd'hui » — CA du jour, occupation
  du jour — sans avoir à changer la date système).
- `export_reservations_periode_complete.xlsx` (période 01/01/2025 →
  aujourd'hui, environ 810 réservations, occupation moyenne ~57%) : jeu de
  données large pour tester le sélecteur de période sur une plage de
  plusieurs mois plutôt que sur quelques jours. Environ 10% des réservations
  (~80) regroupent plusieurs chambres (2 à 5) sous un même numéro — le cas
  réaliste d'une agence qui réserve un bloc de chambres pour un groupe de
  voyageurs (séminaire, groupe scolaire, association, congrès...), très
  majoritairement via le canal Agence. Inclut aussi un exemple explicite à
  dates fixes (n° 87000001, Société ABC, chambres 101/102/103, arrivée
  01/07/2025 → départ 05/07/2025) pour vérifier l'agrégation automatique du
  CA et des nuitées sur un même numéro de réservation.

## Utilisation

1. **Import** : glisser un export Excel (3 feuilles obligatoires :
   `Reservations`, `Reservation_Chambres`, `Chambres`). Le fichier est
   analysé, les anomalies éventuelles (chambre inconnue, chevauchement,
   capacité dépassée) sont listées, puis le tableau de bord s'ouvre.
2. **Occupation** : planning Gantt par chambre/étage sur la période
   sélectionnée (2 états : Libre / En séjour).
3. **Réservations** : liste des réservations avec bascule Tableau / Gantt,
   filtres par canal, statut et recherche client, sur la période
   sélectionnée. Une réservation qui regroupe plusieurs chambres (même
   numéro de réservation) apparaît comme une seule ligne : le CA, les
   nuitées et les dates d'arrivée/départ affichés sont agrégés
   automatiquement sur l'ensemble des chambres de la réservation (colonne
   « Chambres » listant tous les numéros). La vue Tableau est pensée pour
   les gros volumes :
   - scroll horizontal et vertical dans le tableau (en-têtes fixes en haut,
     toutes les lignes affichées d'un coup, pas de pagination) ;
   - tri au clic sur un en-tête (croissant/décroissant, avec indicateur de
     sens), adapté au type de colonne (numérique, date ou texte) ;
   - une ligne de filtres par colonne juste sous les en-têtes (liste
     déroulante pour Canal/Statut, champ texte pour les autres), combinables
     entre eux et avec le tri ;
   - colonnes redimensionnables (glisser le bord droit d'un en-tête) ;
   - gel des colonnes clés (Réservation, Arrivée, Chambres, CA) via la case
     à cocher « ❄ Geler les colonnes clés », pour garder ces informations
     visibles en défilant horizontalement.
4. **CA** : CA du jour (toujours relatif à la date du jour réelle, affiche
   « Non disponible » si cette date ne fait pas partie du fichier importé)
   et CA sur la période sélectionnée. Cliquer sur une barre du graphique
   journalier affiche le détail des nuitées facturées ce jour-là (numéro de
   réservation, chambre, client, canal, prix). Le graphique défile
   horizontalement lorsque la période sélectionnée couvre beaucoup de jours.
5. **Revenue Management** : ADR, RevPAR, taux d'occupation, heatmaps CA et
   occupation, courbes, tops réservations/clients/canaux — tous recalculés
   sur la période sélectionnée. Les heatmaps défilent horizontalement sur
   les périodes longues plutôt que de comprimer les cellules.
6. **Période** : un sélecteur de dates (en haut de chaque onglet) permet de
   restreindre l'analyse à une sous-période libre à l'intérieur de la
   période totale importée. Le choix est mémorisé en session et s'applique
   aux onglets Occupation, Réservations, CA et Revenue Management ; le lien
   « Période complète » réinitialise sur la période totale du fichier
   importé.
7. **Nouvel import** : vide la session en cours (y compris la période
   sélectionnée) et revient à l'écran d'import — aucune trace du fichier
   précédent n'est conservée.

## Règles métier appliquées

- **Nuitée** : une réservation chambre du 01/02 au 05/02 génère 4 nuitées
  (01, 02, 03, 04/02), au prix par nuit renseigné dans l'import.
- **CA** : compté uniquement sur les statuts *Confirmée* et *Séjournée*.
  Les réservations *En attente* et *Annulée* sont exclues du CA.
- **Occupation** : une chambre est considérée occupée pour les statuts
  *Confirmée*, *Séjournée* et *En attente* (elle bloque la chambre même si
  elle ne génère pas encore de CA). Seule *Annulée* libère la chambre.
- **Chevauchement** : si une même chambre est référencée par deux
  réservations non annulées sur des dates qui se recoupent, la réservation
  la plus récente (date de réservation la plus tardive) est retenue, l'autre
  est écartée et signalée en anomalie.
- **Clé** : le numéro de réservation identifie une réservation de façon
  unique dans le fichier importé.
- **Réservation multi-chambres** : plusieurs lignes `Reservation_Chambres`
  partageant le même numéro de réservation forment une seule réservation.
  Ses dates d'arrivée/départ affichées sont respectivement la plus ancienne
  arrivée et le plus tardif départ parmi ses chambres, et son CA/ses nuitées
  sont la somme sur toutes les chambres concernées.

## Architecture

```
pms_gestion/        Configuration Django (settings, urls)
dashboard/
  importer.py        Lecture Excel, validation, calcul des KPIs (aucun accès DB)
  session_store.py    Sérialisation JSON-safe des données calculées + période sélectionnée en session/cache
  views.py             7 vues : import, reset, période, occupation, réservations, CA, revenue management
  templates/dashboard/ Gabarits HTML (un par onglet)
  static/dashboard/    Feuille de style unique (design system PMS)
```

- **Pas de base de données** (`DATABASES = {}`) : rien à migrer, rien à
  sauvegarder.
- **Sessions en cache mémoire** (`SESSION_ENGINE = "django.contrib.sessions.backends.cache"`,
  `LocMemCache`) : les données importées survivent le temps de naviguer
  entre les onglets, mais disparaissent au redémarrage du serveur — cohérent
  avec l'exigence « rien n'est stocké après cette session ».
- **Établissement en champ libre** : le nom de l'hôtel n'est pas un modèle,
  il est purement informatif à l'écran d'import (traitement un fichier /
  un hôtel à la fois).

## Point d'attention

Le taux d'occupation et le RevPAR se calculent sur la totalité des chambres
présentes dans la feuille `Chambres` de l'import (pas de notion de chambre
« hors service » dans ce modèle de données). Si un import contient des
chambres à exclure du calcul de disponibilité, il faut les retirer de la
feuille `Chambres` avant import.

Les templates `revenue_management.html` utilisent `{% load l10n %}` et le
filtre `|unlocalize` sur les valeurs numériques injectées dans du CSS
(`rgba(...)`) ou du SVG (`cx`, `cy`) : la locale `fr-fr` du projet affiche
normalement les décimales avec une virgule (`0,13`), ce qui casse la syntaxe
CSS/SVG (qui attend un point). Ne pas retirer `|unlocalize` sur ces valeurs
précises ; les autres montants affichés à l'utilisateur doivent au contraire
garder le formatage local (virgule).

## Limites de la Phase 1 (assumées)

- Pas de saisie de réservation dans l'application (l'import Excel reste la
  seule source de données).
- Pas de vue consolidée multi-établissements (un import = un hôtel).
- Pas d'historique : chaque nouvel import remplace entièrement le
  précédent dans la session.
- Devise non gérée explicitement (les montants du fichier importé sont
  affichés tels quels, suffixés « € »).

## Déploiement (au-delà d'un usage local)

Les réglages de `pms_gestion/settings.py` (`DEBUG = True`, `SECRET_KEY` en
clair, `ALLOWED_HOSTS = ["*"]`) conviennent à un usage local ou sur réseau
interne de confiance. Pour toute exposition plus large, régénérer une
`SECRET_KEY`, passer `DEBUG = False`, restreindre `ALLOWED_HOSTS` et servir
les fichiers statiques via un serveur dédié (ou `whitenoise`).
