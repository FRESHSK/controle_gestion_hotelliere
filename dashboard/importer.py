"""
Moteur d'import : lit le fichier Excel à 3 feuilles (Reservations,
Reservation_Chambres, Chambres), valide les données, les éclate en nuitées et
calcule tous les KPIs affichés dans le dashboard.

Aucune donnée n'est persistée en base : ce module transforme un fichier Excel
en un dictionnaire Python sérialisable (stocké en session/cache le temps de la
navigation entre onglets). Voir le cahier des charges du projet pour le détail
des règles métier.
"""

from __future__ import annotations

import datetime as dt

import pandas as pd

# Statuts qui bloquent la chambre dans le planning occupation (tout sauf une
# annulation libère la chambre).
STATUTS_OCCUPANTS = {"Confirmee", "Confirmée", "Sejournee", "Séjournée", "En attente"}
# Statuts qui comptent réellement dans le chiffre d'affaires.
STATUTS_CA = {"Confirmee", "Confirmée", "Sejournee", "Séjournée"}
STATUTS_ANNULEE = {"Annulee", "Annulée"}


def _norm_statut(s):
    return str(s).strip()


class ImportError_(Exception):
    """Erreur bloquante : le fichier ne peut pas être traité du tout."""


def parse_and_compute(file_obj, today: dt.date | None = None) -> dict:
    """Point d'entrée principal. `file_obj` est un fichier Excel (chemin ou
    objet file-like). Retourne un dict prêt à être stocké en session et
    consommé par les vues/templates."""

    today = today or dt.date.today()

    try:
        sheets = pd.read_excel(file_obj, sheet_name=None)
    except Exception as exc:  # fichier illisible / mauvais format
        raise ImportError_(f"Impossible de lire le fichier Excel : {exc}") from exc

    for required in ("Reservations", "Reservation_Chambres", "Chambres"):
        if required not in sheets:
            raise ImportError_(f"Feuille manquante dans le fichier : « {required} ».")

    reservations = sheets["Reservations"].dropna(how="all").copy()
    resa_chambres = sheets["Reservation_Chambres"].dropna(how="all").copy()
    chambres = sheets["Chambres"].dropna(how="all").copy()

    # --- normalisation des types ---
    reservations["Reservation"] = reservations["Reservation"].astype("Int64")
    reservations["Statut"] = reservations["Statut"].map(_norm_statut)
    reservations["DateReservation"] = pd.to_datetime(reservations["DateReservation"]).dt.date

    resa_chambres["Reservation"] = resa_chambres["Reservation"].astype("Int64")
    resa_chambres["Chambre"] = resa_chambres["Chambre"].astype("Int64")
    resa_chambres["Arrivee"] = pd.to_datetime(resa_chambres["Arrivee"]).dt.date
    resa_chambres["Depart"] = pd.to_datetime(resa_chambres["Depart"]).dt.date

    chambres["Chambre"] = chambres["Chambre"].astype("Int64")
    chambres_par_numero = {int(r.Chambre): r for r in chambres.itertuples()}
    chambres_connues = set(chambres_par_numero.keys())

    reservations_par_numero = {int(r.Reservation): r for r in reservations.itertuples()}

    anomalies = []
    lignes_valides = []
    lignes_ignorees = 0

    # --- validation ligne par ligne ---
    for row in resa_chambres.itertuples():
        chambre_num = int(row.Chambre)
        resa_num = int(row.Reservation)

        if chambre_num not in chambres_connues:
            anomalies.append(
                f"Chambre « {chambre_num} » référencée (réservation {resa_num}) "
                f"mais absente de la feuille Chambres : ligne ignorée."
            )
            lignes_ignorees += 1
            continue

        if resa_num not in reservations_par_numero:
            anomalies.append(
                f"Réservation « {resa_num} » absente de la feuille Reservations : ligne ignorée."
            )
            lignes_ignorees += 1
            continue

        capacite = int(chambres_par_numero[chambre_num].Capacite)
        occupants = int(row.Adultes) + int(row.Enfants)
        if occupants > capacite:
            anomalies.append(
                f"Chambre {chambre_num} (capacité {capacite}) réservée pour {occupants} "
                f"personnes (réservation {resa_num}) — capacité dépassée."
            )
            # avertissement seulement : la ligne reste valide

        lignes_valides.append(row)

    # --- détection des chevauchements (même chambre, périodes qui se
    # recoupent, réservations non annulées) : on garde la réservation la plus
    # récente (DateReservation la plus tardive) et on écarte l'autre.
    par_chambre: dict[int, list] = {}
    for row in lignes_valides:
        statut = reservations_par_numero[int(row.Reservation)].Statut
        if statut in STATUTS_ANNULEE:
            continue
        par_chambre.setdefault(int(row.Chambre), []).append(row)

    exclues_chevauchement = set()
    for chambre_num, rows in par_chambre.items():
        rows_sorted = sorted(rows, key=lambda r: r.Arrivee)
        for i in range(len(rows_sorted)):
            for j in range(i + 1, len(rows_sorted)):
                a, b = rows_sorted[i], rows_sorted[j]
                if a.Arrivee < b.Depart and b.Arrivee < a.Depart:
                    date_a = reservations_par_numero[int(a.Reservation)].DateReservation
                    date_b = reservations_par_numero[int(b.Reservation)].DateReservation
                    perdant = a if date_a < date_b else b
                    gagnant = b if perdant is a else a
                    key = (chambre_num, int(perdant.Reservation), perdant.Index)
                    if key not in exclues_chevauchement:
                        exclues_chevauchement.add(key)
                        anomalies.append(
                            f"Chevauchement détecté : chambre {chambre_num} réservée à la fois "
                            f"par la réservation {perdant.Reservation} et {gagnant.Reservation} — "
                            f"la réservation la plus récente ({gagnant.Reservation}) a été retenue."
                        )

    lignes_finales = [
        r for r in lignes_valides if (int(r.Chambre), int(r.Reservation), r.Index) not in exclues_chevauchement
    ]
    lignes_ignorees += len(exclues_chevauchement)

    # --- éclatement en nuitées ---
    nuitees = []  # dicts: date, chambre, prix, reservation, statut, canal, client
    for row in lignes_finales:
        resa = reservations_par_numero[int(row.Reservation)]
        nb_nuits = (row.Depart - row.Arrivee).days
        d = row.Arrivee
        for _ in range(nb_nuits):
            nuitees.append(
                {
                    "date": d,
                    "chambre": int(row.Chambre),
                    "type_chambre": row.TypeChambre,
                    "prix": float(row.PrixNuit),
                    "reservation": int(row.Reservation),
                    "statut": resa.Statut,
                    "canal": resa.Canal,
                    "client": resa.Client,
                }
            )
            d += dt.timedelta(days=1)

    if not lignes_finales:
        raise ImportError_("Aucune ligne exploitable dans le fichier après validation.")

    date_min = min(r.Arrivee for r in lignes_finales)
    date_max = max(r.Depart for r in lignes_finales)  # borne exclusive (jour de départ)
    jours_periode = [date_min + dt.timedelta(days=i) for i in range((date_max - date_min).days + 1)]

    nuitees_occ = [n for n in nuitees if n["statut"] not in STATUTS_ANNULEE]
    nuitees_ca = [n for n in nuitees if n["statut"] in STATUTS_CA]

    # --- construction du planning chambre (pour le Gantt Occupation) ---
    occ_par_chambre_date = {(n["chambre"], n["date"]) for n in nuitees_occ}
    chambres_list = sorted(chambres.itertuples(), key=lambda r: (str(r.Etage), int(r.Chambre)))
    planning_chambres = []
    for c in chambres_list:
        c_num = int(c.Chambre)
        etats = []
        for d in jours_periode:
            etats.append("sejour" if (c_num, d) in occ_par_chambre_date else "libre")
        planning_chambres.append(
            {
                "numero": c_num,
                "type_chambre": c.TypeChambre,
                "etage": c.Etage,
                "capacite": int(c.Capacite),
                "etats": etats,
            }
        )

    total_chambres = len(chambres_list)

    # --- KPIs occupation (jour de référence = aujourd'hui, si dans la période) ---
    occupees_today = len({n["chambre"] for n in nuitees_occ if n["date"] == today})
    arrivees_today = sum(1 for r in lignes_finales if r.Arrivee == today and reservations_par_numero[int(r.Reservation)].Statut not in STATUTS_ANNULEE)
    departs_today = sum(1 for r in lignes_finales if r.Depart == today and reservations_par_numero[int(r.Reservation)].Statut not in STATUTS_ANNULEE)
    taux_occupation_today = round(100 * occupees_today / total_chambres) if total_chambres else 0

    # --- KPIs CA ---
    def somme_ca(nuits):
        return round(sum(n["prix"] for n in nuits), 2)

    ca_jour = somme_ca([n for n in nuitees_ca if n["date"] == today])
    ca_periode = somme_ca(nuitees_ca)
    ca_par_jour = [somme_ca([n for n in nuitees_ca if n["date"] == d]) for d in jours_periode]
    # Détail par jour (chambre/client/canal/prix) pour l'info-bulle du graphique CA :
    # permet d'afficher, au clic sur une barre, la liste des nuitées qui la composent.
    ca_detail_par_jour = [
        [
            {
                "reservation": n["reservation"],
                "chambre": n["chambre"],
                "client": n["client"],
                "canal": n["canal"],
                "prix": n["prix"],
            }
            for n in nuitees_ca
            if n["date"] == d
        ]
        for d in jours_periode
    ]

    # --- KPIs revenue management ---
    nuitees_vendues = len(nuitees_ca)
    chambres_vendues = len({n["chambre"] for n in nuitees_ca})
    nb_jours = len(jours_periode)
    room_nights_dispo = total_chambres * nb_jours
    adr = round(ca_periode / nuitees_vendues, 2) if nuitees_vendues else 0
    occupation_periode = round(100 * nuitees_vendues / room_nights_dispo) if room_nights_dispo else 0
    revpar = round(ca_periode / room_nights_dispo, 2) if room_nights_dispo else 0
    ca_moyen_chambre = round(ca_periode / chambres_vendues, 2) if chambres_vendues else 0
    occ_par_jour = []
    for d in jours_periode:
        vendues = len({n["chambre"] for n in nuitees_ca if n["date"] == d})
        occ_par_jour.append(round(100 * vendues / total_chambres) if total_chambres else 0)

    # top listes (par CA, sur les nuitées comptant dans le CA)
    def top_par(cle, n=20):
        totaux: dict = {}
        for n_ in nuitees_ca:
            totaux[n_[cle]] = totaux.get(n_[cle], 0) + n_["prix"]
        return sorted(({"label": k, "ca": round(v, 2)} for k, v in totaux.items()), key=lambda x: -x["ca"])[:n]

    top_reservations = top_par("reservation")
    top_clients = top_par("client")
    top_canaux = top_par("canal")
    ca_total_pour_pct = sum(t["ca"] for t in top_canaux) or 1
    for t in top_canaux:
        t["pct"] = round(100 * t["ca"] / ca_total_pour_pct)

    # --- table des réservations (pour l'onglet Réservations, tableau + gantt) ---
    resa_par_id: dict[int, dict] = {}
    for row in lignes_finales:
        rid = int(row.Reservation)
        resa = reservations_par_numero[rid]
        entry = resa_par_id.setdefault(
            rid,
            {
                "reservation": rid,
                "client": resa.Client,
                "canal": resa.Canal,
                "statut": resa.Statut,
                "arrivee": row.Arrivee,
                "depart": row.Depart,
                "chambres": [],
                "ca": 0.0,
            },
        )
        entry["arrivee"] = min(entry["arrivee"], row.Arrivee)
        entry["depart"] = max(entry["depart"], row.Depart)
        entry["chambres"].append(int(row.Chambre))
        if resa.Statut in STATUTS_CA:
            entry["ca"] += float(row.PrixNuit) * (row.Depart - row.Arrivee).days

    for entry in resa_par_id.values():
        entry["nuits"] = (entry["depart"] - entry["arrivee"]).days
        entry["ca"] = round(entry["ca"], 2)
        entry["ca_compte"] = entry["statut"] in STATUTS_CA

    liste_reservations = sorted(resa_par_id.values(), key=lambda e: e["arrivee"])

    return {
        "aujourdhui": today,
        "date_min": date_min,
        "date_max": jours_periode[-1],
        "jours_periode": jours_periode,
        "anomalies": anomalies,
        "reservations_detectees": int(reservations["Reservation"].nunique()),
        "reservations_valides": len(resa_par_id),
        "lignes_ignorees": lignes_ignorees,
        "chambres_referencees": total_chambres,
        "nuitees_valorisees": nuitees_vendues,
        "planning_chambres": planning_chambres,
        "kpi_occupation": {
            "taux": taux_occupation_today,
            "arrivees": arrivees_today,
            "departs": departs_today,
            "libres": total_chambres - occupees_today,
        },
        "kpi_ca": {
            "jour": ca_jour,
            "periode": ca_periode,
            "par_jour": ca_par_jour,
            "detail_par_jour": ca_detail_par_jour,
        },
        "kpi_revenue": {
            "adr": adr,
            "revpar": revpar,
            "occupation": occupation_periode,
            "nuitees_vendues": nuitees_vendues,
            "chambres_vendues": chambres_vendues,
            "ca_moyen_chambre": ca_moyen_chambre,
            "occ_par_jour": occ_par_jour,
            "top_reservations": top_reservations,
            "top_clients": top_clients,
            "top_canaux": top_canaux,
        },
        "liste_reservations": liste_reservations,
    }
