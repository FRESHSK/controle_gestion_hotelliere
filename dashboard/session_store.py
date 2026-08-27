"""
Sérialisation du résultat d'import pour le stockage en session (backend
cache, voir settings.py). Aucune donnée métier n'est écrite en base — ce
module ne fait que rendre le dict produit par `importer.parse_and_compute`
compatible avec le sérialiseur JSON des sessions Django, puis le reconstruit
à la lecture.
"""

from __future__ import annotations

import datetime as dt

SESSION_KEY = "dashboard_data"
PERIODE_KEY = "dashboard_periode"


def _to_safe(value):
    if isinstance(value, dt.date):
        return {"__date__": value.isoformat()}
    if isinstance(value, dict):
        return {k: _to_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_safe(v) for v in value]
    return value


def _from_safe(value):
    if isinstance(value, dict):
        if set(value.keys()) == {"__date__"}:
            return dt.date.fromisoformat(value["__date__"])
        return {k: _from_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_from_safe(v) for v in value]
    return value


def save(request, data: dict) -> None:
    request.session[SESSION_KEY] = _to_safe(data)
    request.session.modified = True


def load(request) -> dict | None:
    raw = request.session.get(SESSION_KEY)
    if raw is None:
        return None
    return _from_safe(raw)


def clear(request) -> None:
    request.session.pop(SESSION_KEY, None)
    clear_periode(request)


def save_periode(request, debut: dt.date, fin: dt.date) -> None:
    """Mémorise la sous-période choisie par l'utilisateur pour naviguer dans
    les données importées (Occupation/Réservations/CA/Revenue Management
    n'affichent alors que cette fenêtre). Reste en session uniquement, comme
    le reste : rien n'est persisté au-delà de la session de travail."""
    request.session[PERIODE_KEY] = {"debut": debut.isoformat(), "fin": fin.isoformat()}
    request.session.modified = True


def load_periode(request) -> tuple[dt.date, dt.date] | None:
    raw = request.session.get(PERIODE_KEY)
    if not raw:
        return None
    return dt.date.fromisoformat(raw["debut"]), dt.date.fromisoformat(raw["fin"])


def clear_periode(request) -> None:
    request.session.pop(PERIODE_KEY, None)
