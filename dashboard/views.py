import datetime as dt

from django.shortcuts import render, redirect

from . import session_store
from .importer import ImportError_, parse_and_compute


def import_view(request):
    error = None
    if request.method == "POST" and request.FILES.get("fichier"):
        f = request.FILES["fichier"]
        try:
            result = parse_and_compute(f)
            result["fichier_nom"] = f.name
            result["fichier_taille_ko"] = round(f.size / 1024)
            session_store.save(request, result)
            # Un nouvel import repart toujours sur la période complète : une
            # sous-période choisie sur le fichier précédent n'a plus de sens.
            session_store.clear_periode(request)
        except ImportError_ as e:
            error = str(e)

    dashboard = session_store.load(request)
    context = {"dashboard": dashboard, "error": error}
    if dashboard is not None:
        periode_debut, periode_fin = _get_periode(request, dashboard)
        context["periode_debut"] = periode_debut
        context["periode_fin"] = periode_fin
    return render(request, "dashboard/import.html", context)


def reset_view(request):
    session_store.clear(request)
    return redirect("import")


def _require_dashboard(request):
    """Renvoie les données du dashboard, ou None si aucun import n'a encore
    été fait (Phase 1 : rien n'est persisté, il faut être passé par l'import
    dans la session en cours)."""
    return session_store.load(request)


def _get_periode(request, dashboard):
    """Sous-période actuellement choisie par l'utilisateur pour naviguer dans
    les données importées (mémorisée en session, voir periode_view), bornée à
    la période réellement couverte par l'import. Par défaut : la période
    complète."""
    date_min, date_max = dashboard["date_min"], dashboard["date_max"]
    saved = session_store.load_periode(request)
    if saved:
        debut, fin = saved
        debut = max(debut, date_min)
        fin = min(fin, date_max)
        if debut <= fin:
            return debut, fin
    return date_min, date_max


def periode_view(request):
    """Enregistre la sous-période choisie (formulaire date début/fin présent
    sur chaque onglet) puis revient sur la page d'où venait la requête."""
    dashboard = _require_dashboard(request)
    if dashboard is not None:
        try:
            debut = dt.date.fromisoformat(request.GET.get("debut", ""))
            fin = dt.date.fromisoformat(request.GET.get("fin", ""))
            debut = max(debut, dashboard["date_min"])
            fin = min(fin, dashboard["date_max"])
            if debut <= fin:
                session_store.save_periode(request, debut, fin)
        except ValueError:
            pass

    next_url = request.GET.get("next") or ""
    if not next_url.startswith("/"):
        next_url = "occupation"
    return redirect(next_url)


def occupation_view(request):
    dashboard = _require_dashboard(request)
    if dashboard is None:
        return redirect("import")

    jours = dashboard["jours_periode"]
    today = dashboard["aujourdhui"]
    periode_debut, periode_fin = _get_periode(request, dashboard)

    jours_entetes = [
        {"date": d, "is_today": d == today}
        for d in jours
        if periode_debut <= d <= periode_fin
    ]
    etages = {}
    for chambre in dashboard["planning_chambres"]:
        etats_affiches = [
            etat for d, etat in zip(jours, chambre["etats"]) if periode_debut <= d <= periode_fin
        ]
        etages.setdefault(chambre["etage"], []).append({**chambre, "etats": etats_affiches})

    return render(
        request,
        "dashboard/occupation.html",
        {
            "dashboard": dashboard,
            "active_tab": "occupation",
            "jours_entetes": jours_entetes,
            "etages": sorted(etages.items(), key=lambda kv: str(kv[0])),
            "periode_debut": periode_debut,
            "periode_fin": periode_fin,
        },
    )


def _statut_class(statut):
    s = str(statut).strip().lower()
    if s.startswith("annul"):
        return "cancel"
    if s.startswith("confirm"):
        return "avenir"
    if s.startswith("sejour") or s.startswith("séjour"):
        return "sejour"
    if s.startswith("en attente") or s.startswith("attente"):
        return "wait"
    return "avenir"


def reservations_view(request):
    dashboard = _require_dashboard(request)
    if dashboard is None:
        return redirect("import")

    vue = request.GET.get("vue", "tableau")
    canal_filtre = request.GET.get("canal", "")
    statut_filtre = request.GET.get("statut", "")
    client_filtre = request.GET.get("q", "").strip().lower()
    periode_debut, periode_fin = _get_periode(request, dashboard)

    reservations = dashboard["liste_reservations"]
    canaux = sorted({r["canal"] for r in reservations})
    statuts = sorted({r["statut"] for r in reservations})

    # Ne garder que les réservations qui recoupent la période sélectionnée
    # (Depart est la borne exclusive du dernier jour occupé).
    reservations = [
        r for r in reservations if r["arrivee"] <= periode_fin and r["depart"] > periode_debut
    ]
    if canal_filtre:
        reservations = [r for r in reservations if r["canal"] == canal_filtre]
    if statut_filtre:
        reservations = [r for r in reservations if r["statut"] == statut_filtre]
    if client_filtre:
        reservations = [r for r in reservations if client_filtre in str(r["client"]).lower()]

    nb_jours = (periode_fin - periode_debut).days + 1
    jours_periode = [periode_debut + dt.timedelta(days=i) for i in range(nb_jours)]

    for r in reservations:
        r["statut_class"] = _statut_class(r["statut"])

    reservations_gantt = []
    for r in reservations:
        # Bornes affichées, réduites (clippées) à la fenêtre sélectionnée si
        # le séjour déborde d'un côté ou de l'autre.
        start_idx = max(0, (r["arrivee"] - periode_debut).days)
        end_idx = min(nb_jours, (r["depart"] - periode_debut).days)
        span_cells = max(end_idx - start_idx, 1)
        reservations_gantt.append({**r, "start_idx": start_idx, "span_cells": span_cells})

    return render(
        request,
        "dashboard/reservations.html",
        {
            "dashboard": dashboard,
            "active_tab": "reservations",
            "vue": vue,
            "reservations": reservations,
            "reservations_gantt": reservations_gantt,
            "nb_jours": nb_jours,
            "jours_periode": jours_periode,
            "canaux": canaux,
            "canal_filtre": canal_filtre,
            "statuts": statuts,
            "statut_filtre": statut_filtre,
            "client_filtre": request.GET.get("q", ""),
            "periode_debut": periode_debut,
            "periode_fin": periode_fin,
        },
    )


def ca_view(request):
    dashboard = _require_dashboard(request)
    if dashboard is None:
        return redirect("import")

    jours = dashboard["jours_periode"]
    periode_debut, periode_fin = _get_periode(request, dashboard)

    jours_affiches = [d for d in jours if periode_debut <= d <= periode_fin]
    ca_par_jour_affiche = [
        v for d, v in zip(jours, dashboard["kpi_ca"]["par_jour"]) if periode_debut <= d <= periode_fin
    ]
    detail_par_jour_affiche = [
        detail
        for d, detail in zip(jours, dashboard["kpi_ca"]["detail_par_jour"])
        if periode_debut <= d <= periode_fin
    ]

    max_val = max(ca_par_jour_affiche) if ca_par_jour_affiche else 0
    max_val = max_val or 1
    barres = [
        {
            "date": d,
            "valeur": v,
            "hauteur_pct": round(100 * v / max_val) if max_val else 0,
            "is_today": d == dashboard["aujourdhui"],
        }
        for d, v in zip(jours_affiches, ca_par_jour_affiche)
    ]
    # Version JSON-safe (dates en chaîne) consommée par le script de la page
    # pour afficher, au clic sur une barre, le détail des nuitées du jour.
    barres_json = [
        {
            "date_fr": d.strftime("%d/%m/%Y"),
            "valeur": v,
            "detail": detail,
        }
        for d, v, detail in zip(jours_affiches, ca_par_jour_affiche, detail_par_jour_affiche)
    ]
    ca_periode_affichee = round(sum(ca_par_jour_affiche), 2)

    return render(
        request,
        "dashboard/ca.html",
        {
            "dashboard": dashboard,
            "active_tab": "ca",
            "barres": barres,
            "barres_json": barres_json,
            "ca_periode_affichee": ca_periode_affichee,
            "today_in_period": dashboard["aujourdhui"] in jours,
            "periode_debut": periode_debut,
            "periode_fin": periode_fin,
        },
    )


def revenue_management_view(request):
    dashboard = _require_dashboard(request)
    if dashboard is None:
        return redirect("import")

    jours = dashboard["jours_periode"]
    periode_debut, periode_fin = _get_periode(request, dashboard)
    total_chambres = dashboard["chambres_referencees"]

    jours_affiches = [d for d in jours if periode_debut <= d <= periode_fin]
    ca_par_jour = [
        v for d, v in zip(jours, dashboard["kpi_ca"]["par_jour"]) if periode_debut <= d <= periode_fin
    ]
    occ_par_jour = [
        v
        for d, v in zip(jours, dashboard["kpi_revenue"]["occ_par_jour"])
        if periode_debut <= d <= periode_fin
    ]
    detail_par_jour = [
        detail
        for d, detail in zip(jours, dashboard["kpi_ca"]["detail_par_jour"])
        if periode_debut <= d <= periode_fin
    ]
    nuitees_affichees = [n for jour in detail_par_jour for n in jour]

    # KPIs recalculés sur la seule fenêtre sélectionnée (pas de simple
    # moyenne des % journaliers, pour éviter les écarts d'arrondi).
    ca_periode = round(sum(ca_par_jour), 2)
    nuitees_vendues = len(nuitees_affichees)
    chambres_vendues = len({n["chambre"] for n in nuitees_affichees})
    nb_jours_affiches = len(jours_affiches)
    room_nights_dispo = total_chambres * nb_jours_affiches
    adr = round(ca_periode / nuitees_vendues, 2) if nuitees_vendues else 0
    occupation_pct = round(100 * nuitees_vendues / room_nights_dispo) if room_nights_dispo else 0
    revpar = round(ca_periode / room_nights_dispo, 2) if room_nights_dispo else 0
    ca_moyen_chambre = round(ca_periode / chambres_vendues, 2) if chambres_vendues else 0

    def top_par(cle, n=20):
        totaux: dict = {}
        for entry in nuitees_affichees:
            totaux[entry[cle]] = totaux.get(entry[cle], 0) + entry["prix"]
        resultats = sorted(
            ({"label": k, "ca": round(v, 2)} for k, v in totaux.items()), key=lambda x: -x["ca"]
        )[:n]
        total_pct = sum(t["ca"] for t in resultats) or 1
        for t in resultats:
            t["pct"] = round(100 * t["ca"] / total_pct)
        return resultats

    kpi_revenue = {
        "adr": adr,
        "revpar": revpar,
        "occupation": occupation_pct,
        "nuitees_vendues": nuitees_vendues,
        "chambres_vendues": chambres_vendues,
        "ca_moyen_chambre": ca_moyen_chambre,
        "top_reservations": top_par("reservation"),
        "top_clients": top_par("client"),
        "top_canaux": top_par("canal"),
    }

    # Valeurs affichées comme repères de lecture des courbes (min / moyenne /
    # max réels de la série, avant d'éventuellement forcer max=1 ci-dessous
    # pour éviter une division par zéro dans le calcul des coordonnées).
    min_ca_affiche = min(ca_par_jour) if ca_par_jour else 0
    moyenne_ca_affichee = round(sum(ca_par_jour) / len(ca_par_jour), 2) if ca_par_jour else 0
    min_occ_affiche = min(occ_par_jour) if occ_par_jour else 0
    moyenne_occ_affichee = round(sum(occ_par_jour) / len(occ_par_jour)) if occ_par_jour else 0

    max_ca = max(ca_par_jour) if ca_par_jour else 0
    max_ca_affiche = max_ca
    max_ca = max_ca or 1
    max_occ = max(occ_par_jour) if occ_par_jour else 0
    max_occ_affiche = max_occ
    max_occ = max_occ or 1

    heatmap_ca = [
        {"date": d, "opacite": round(0.08 + 0.82 * (v / max_ca), 2)}
        for d, v in zip(jours_affiches, ca_par_jour)
    ]
    heatmap_occ = [
        {"date": d, "opacite": round(0.05 + 0.85 * (v / max_occ), 2)}
        for d, v in zip(jours_affiches, occ_par_jour)
    ]

    n = len(jours_affiches)

    # Largeur fixe par jour (au lieu d'étaler tous les points sur une largeur
    # de carte constante) : sur une période de plusieurs centaines de jours,
    # compresser chaque jour dans une largeur fixe rendait la courbe illisible
    # (points collés, zigzag dense). Un espacement fixe par jour, associé à
    # un défilement horizontal (voir .chart-scroll dans le template), garde
    # les points lisibles quelle que soit la longueur de la période — même
    # principe que les heatmaps juste au-dessus.
    PX_PAR_JOUR = 6
    MARGE = 10
    svg_width = max(420, MARGE * 2 + (n - 1) * PX_PAR_JOUR) if n > 1 else 420

    def points(series, maxv, dates):
        pts = []
        for i, v in enumerate(series):
            x = MARGE + i * PX_PAR_JOUR
            y = 100 - (v / maxv * 90) - 5 if maxv else 95
            pts.append({
                "x": round(x, 1), "y": round(y, 1),
                "date_fr": dates[i].strftime("%d/%m/%Y"), "valeur": v,
            })
        return pts

    def as_str(pts):
        return " ".join(f"{p['x']},{p['y']}" for p in pts)

    courbe_ca = points(ca_par_jour, max_ca, jours_affiches)
    courbe_occ = points(occ_par_jour, max_occ, jours_affiches)

    # Quelques repères de dates affichés sous chaque courbe (début / milieu /
    # fin), pour donner une échelle temporelle sans surcharger le graphique
    # d'une étiquette par jour. milieu_x est la position en pixels du repère
    # du milieu, dans le même repère que les points de la courbe, pour le
    # positionner en absolu (le début/la fin s'alignent simplement sur les
    # bords gauche/droit du conteneur).
    axis_dates = None
    if jours_affiches:
        milieu_idx = len(jours_affiches) // 2
        axis_dates = {
            "debut": jours_affiches[0],
            "milieu": jours_affiches[milieu_idx],
            "milieu_x": MARGE + milieu_idx * PX_PAR_JOUR,
            "fin": jours_affiches[-1],
        }

    return render(
        request,
        "dashboard/revenue_management.html",
        {
            "dashboard": dashboard,
            "active_tab": "revenue",
            "kpi_revenue": kpi_revenue,
            "heatmap_ca": heatmap_ca,
            "heatmap_occ": heatmap_occ,
            "courbe_ca_points": courbe_ca,
            "courbe_occ_points": courbe_occ,
            "courbe_ca_str": as_str(courbe_ca),
            "courbe_occ_str": as_str(courbe_occ),
            "min_ca_affiche": min_ca_affiche,
            "moyenne_ca_affichee": moyenne_ca_affichee,
            "max_ca_affiche": max_ca_affiche,
            "min_occ_affiche": min_occ_affiche,
            "moyenne_occ_affichee": moyenne_occ_affichee,
            "max_occ_affiche": max_occ_affiche,
            "axis_dates": axis_dates,
            "svg_width": svg_width,
            "periode_debut": periode_debut,
            "periode_fin": periode_fin,
        },
    )
