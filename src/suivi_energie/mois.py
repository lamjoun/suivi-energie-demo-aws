"""Outils communs pour les mois au format AAAA-MM."""

from __future__ import annotations

import re
from datetime import date

MOTIF_NOM_RELEVES = re.compile(
    r"^releves-(?P<annee>[0-9]{4})-(?P<mois>[0-9]{2})\.csv$"
)
MOTIF_MOIS = re.compile(r"^(?P<annee>[0-9]{4})-(?P<mois>[0-9]{2})$")


def mois_du_nom_de_fichier(nom: str) -> str | None:
    """Retourne AAAA-MM si le nom est celui d'un relevé mensuel valide."""
    correspondance = MOTIF_NOM_RELEVES.fullmatch(nom)
    if correspondance is None:
        return None
    annee = int(correspondance.group("annee"))
    mois = int(correspondance.group("mois"))
    if not 1 <= annee <= 9999 or not 1 <= mois <= 12:
        return None
    return f"{annee:04d}-{mois:02d}"


def valider_mois(mois: str) -> str:
    """Valide une chaîne AAAA-MM et la retourne sous forme canonique."""
    correspondance = MOTIF_MOIS.fullmatch(mois)
    if correspondance is None:
        raise ValueError("le mois doit être au format AAAA-MM")
    annee = int(correspondance.group("annee"))
    numero_mois = int(correspondance.group("mois"))
    if not 1 <= annee <= 9999 or not 1 <= numero_mois <= 12:
        raise ValueError("le mois doit être au format AAAA-MM")
    return f"{annee:04d}-{numero_mois:02d}"


def bornes_mois(mois: str) -> tuple[date, date]:
    """Retourne le premier jour du mois et le premier jour du mois suivant."""
    mois_valide = valider_mois(mois)
    annee, numero_mois = (int(partie) for partie in mois_valide.split("-"))
    debut = date(annee, numero_mois, 1)
    if numero_mois == 12:
        fin = date(annee + 1, 1, 1)
    else:
        fin = date(annee, numero_mois + 1, 1)
    return debut, fin
