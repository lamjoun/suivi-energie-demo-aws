"""Contrôles et calculs des bilans mensuels."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

ERREUR_DONNEES_INVALIDES = "donnees_invalides"
ERREUR_LIBELLE_ABSENT = "libelle_absent"


def _nom_site_pour_message(site: Mapping[str, Any], indice: int) -> str:
    nom = site.get("site")
    if isinstance(nom, str) and nom.strip():
        return nom
    return f"ligne {indice}"


def _controler_donnees(
    fichier: Sequence[Mapping[str, Any]],
) -> list[str]:
    """Relève toutes les erreurs de données, dans l'ordre du fichier."""
    erreurs: list[str] = []
    for indice_site, site in enumerate(fichier, start=1):
        nom_site = site.get("site")
        if not isinstance(nom_site, str) or not nom_site.strip():
            erreurs.append(f"ligne {indice_site} : nom de site vide")

        compteurs = site.get("compteurs") or []
        if not compteurs:
            erreurs.append(
                f"{_nom_site_pour_message(site, indice_site)} : aucun compteur"
            )
            continue

        for compteur in compteurs:
            identification = (
                f"{_nom_site_pour_message(site, indice_site)} / "
                f"{compteur.get('compteur', '')}"
            )
            kwh = compteur.get("kwh", 0)
            heures_creuses = compteur.get("kwhHeuresCreuses", 0)
            if kwh < 0:
                erreurs.append(f"{identification} : kWh négatif")
            elif heures_creuses > kwh:
                # Un total déjà négatif est signalé une seule fois : la
                # comparaison des heures creuses n'a de sens qu'au-delà de zéro.
                erreurs.append(
                    f"{identification} : heures creuses supérieures au total"
                )
    return erreurs


def _controler_libelles(
    fichier: Sequence[Mapping[str, Any]],
    libelles: Mapping[str, Any],
) -> list[str]:
    """Nomme tous les sites dont le libellé est absent ou vide."""
    erreurs: list[str] = []
    for site in fichier:
        nom_site = site["site"]
        libelle = libelles.get(nom_site)
        if not isinstance(libelle, str) or not libelle.strip():
            erreurs.append(f"{nom_site} : aucun libellé fourni")
    return erreurs


def _ligne_bilan(
    site: Mapping[str, Any],
    libelle: str,
    date_ingestion: datetime,
) -> dict[str, Any]:
    compteurs = site["compteurs"]
    premier = compteurs[0]
    max_conso = premier
    max_heures_creuses = premier

    for compteur in compteurs[1:]:
        # Strictement supérieur : à égalité, le premier du fichier reste choisi.
        if compteur["kwh"] > max_conso["kwh"]:
            max_conso = compteur
        if (
            compteur["kwhHeuresCreuses"]
            > max_heures_creuses["kwhHeuresCreuses"]
        ):
            max_heures_creuses = compteur

    return {
        "site": site["site"],
        "objectifMensuelKwh": site["objectifMensuelKwh"],
        "consoTotaleKwh": sum(
            compteur["kwh"] for compteur in compteurs
        ),
        "libelle": libelle,
        "compteurMaxConso": {
            "compteur": max_conso["compteur"],
            "usage": max_conso["usage"],
            "kwh": max_conso["kwh"],
            "joursReleves": max_conso["joursReleves"],
        },
        "compteurMaxHeuresCreuses": {
            "compteur": max_heures_creuses["compteur"],
            "usage": max_heures_creuses["usage"],
            "kwhHeuresCreuses": max_heures_creuses["kwhHeuresCreuses"],
            "joursReleves": max_heures_creuses["joursReleves"],
        },
        "dateIngestion": date_ingestion.isoformat(),
    }


def calculer_bilans(
    entree: Mapping[str, Any],
    date_ingestion: datetime,
) -> dict[str, Any]:
    """Contrôle une entrée agrégée puis calcule un bilan par site.

    La fonction est pure : elle ne lit aucun fichier, n'utilise pas l'horloge
    système et ne modifie pas l'entrée. Le résultat contient soit les lignes
    des bilans, soit un code d'erreur et la liste complète des messages.
    """
    fichier = entree.get("fichier", [])
    libelles = entree.get("libelles", {})

    erreurs = _controler_donnees(fichier)
    if erreurs:
        return {
            "erreur": ERREUR_DONNEES_INVALIDES,
            "details": erreurs,
            "lignes_ecrites": [],
        }

    erreurs = _controler_libelles(fichier, libelles)
    if erreurs:
        return {
            "erreur": ERREUR_LIBELLE_ABSENT,
            "details": erreurs,
            "lignes_ecrites": [],
        }

    lignes = [
        _ligne_bilan(site, libelles[site["site"]], date_ingestion)
        for site in fichier
    ]
    return {
        "erreur": None,
        "details": [],
        "lignes_ecrites": lignes,
    }
