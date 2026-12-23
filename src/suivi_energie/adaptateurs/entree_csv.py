"""Lecture d'un CSV de relevés et préparation de l'entrée agrégée du cœur."""

from __future__ import annotations

import csv
import math
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from ..mois import bornes_mois, valider_mois

COLONNES_RELEVES = (
    "compteur_id",
    "date",
    "kwh",
    "kwh_heures_creuses",
)


def preparer_entree_depuis_csv(
    chemin: Path,
    mois: str,
    sites: Sequence[Mapping[str, Any]],
    compteurs: Sequence[Mapping[str, Any]],
) -> tuple[
    dict[str, Any] | None,
    list[dict[str, Any]],
    list[str],
    dict[str, str],
]:
    """Lit un CSV de relevés et construit l'entrée agrégée du cœur.

    Retourne aussi les lignes journalières valides à enregistrer, les erreurs
    propres au fichier et la correspondance ville -> site_id.
    """
    mois_valide = valider_mois(mois)
    debut, fin = bornes_mois(mois_valide)
    sites_par_id = {site["site_id"]: site for site in sites}
    compteurs_par_id = {
        compteur["compteur_id"]: compteur for compteur in compteurs
    }
    correspondance_site = {
        site["ville"]: site["site_id"] for site in sites
    }
    libelles = {site["ville"]: site["nom"] for site in sites}

    erreurs: list[str] = []
    lignes_valides: list[dict[str, Any]] = []
    groupes_sites: dict[str, dict[str, Any]] = {}
    deja_vus: set[tuple[str, date]] = set()

    try:
        with chemin.open(encoding="utf-8-sig", newline="") as flux:
            lecteur = csv.DictReader(flux)
            champs = lecteur.fieldnames
            if champs is None:
                return (
                    None,
                    [],
                    ["en-tête CSV absent"],
                    correspondance_site,
                )
            manquantes = [
                colonne for colonne in COLONNES_RELEVES if colonne not in champs
            ]
            if manquantes:
                return (
                    None,
                    [],
                    [
                        "en-tête invalide : colonnes manquantes : "
                        + ", ".join(manquantes)
                    ],
                    correspondance_site,
                )
            lignes = list(lecteur)
    except (OSError, UnicodeError, csv.Error) as exc:
        return (
            None,
            [],
            [f"lecture impossible du CSV : {exc}"],
            correspondance_site,
        )

    for numero, ligne in enumerate(lignes, start=2):
        erreurs_avant = len(erreurs)
        compteur_id = (ligne.get("compteur_id") or "").strip()
        compteur = compteurs_par_id.get(compteur_id)
        site_ref = (
            sites_par_id.get(compteur["site_id"]) if compteur else None
        )
        if None in ligne:
            erreurs.append(f"ligne {numero} : nombre de colonnes incorrect")

        if not compteur_id:
            erreurs.append(f"ligne {numero} : compteur_id manquant")
            prefixe = f"ligne {numero}"
        elif compteur is None:
            erreurs.append(
                f"ligne {numero} : compteur inconnu « {compteur_id} »"
            )
            prefixe = f"ligne {numero}"
        elif site_ref is None:
            erreurs.append(
                f"ligne {numero} : site inconnu pour « {compteur_id} »"
            )
            prefixe = f"ligne {numero}"
        else:
            prefixe = f"ligne {numero} — {site_ref['ville']} / {compteur_id}"

        date_texte = (ligne.get("date") or "").strip()
        date_lue: date | None = None
        try:
            date_lue = date.fromisoformat(date_texte)
        except ValueError:
            erreurs.append(f"{prefixe} : date invalide « {date_texte} »")
        if date_lue is not None and not (debut <= date_lue < fin):
            erreurs.append(
                f"{prefixe} : date {date_texte} hors du mois {mois_valide}"
            )
            date_lue = None

        kwh_texte = (ligne.get("kwh") or "").strip()
        heures_creuses_texte = (
            ligne.get("kwh_heures_creuses") or ""
        ).strip()
        try:
            kwh: float | None = float(kwh_texte)
            if not math.isfinite(kwh):
                raise ValueError
        except ValueError:
            kwh = None
            erreurs.append(f"{prefixe} : kWh non numérique « {kwh_texte} »")
        try:
            heures_creuses: float | None = float(heures_creuses_texte)
            if not math.isfinite(heures_creuses):
                raise ValueError
        except ValueError:
            heures_creuses = None
            erreurs.append(
                f"{prefixe} : heures creuses non numériques "
                f"« {heures_creuses_texte} »"
            )

        if kwh is not None and kwh < 0:
            erreurs.append(f"{prefixe} : kWh négatif")
        if heures_creuses is not None and heures_creuses < 0:
            erreurs.append(f"{prefixe} : heures creuses négatives")
        if (
            kwh is not None
            and heures_creuses is not None
            and kwh >= 0
            and heures_creuses > kwh
        ):
            erreurs.append(
                f"{prefixe} : heures creuses supérieures au total"
            )

        if compteur is not None and date_lue is not None:
            cle = (compteur_id, date_lue)
            if cle in deja_vus:
                erreurs.append(
                    f"{prefixe} : relevé en double pour le {date_texte}"
                )
            else:
                deja_vus.add(cle)

        if compteur is None or site_ref is None:
            continue

        site_id = site_ref["site_id"]
        groupe = groupes_sites.get(site_id)
        if groupe is None:
            groupe = {
                "site_id": site_id,
                "site": site_ref["ville"],
                "objectifMensuelKwh": site_ref["objectif_mensuel_kwh"],
                "compteurs": {},
            }
            groupes_sites[site_id] = groupe
        accumulateur = groupe["compteurs"].get(compteur_id)
        if accumulateur is None:
            accumulateur = {
                "compteur": compteur_id,
                "usage": compteur["usage"],
                "kwh": 0.0,
                "kwhHeuresCreuses": 0.0,
                "dates": set(),
            }
            groupe["compteurs"][compteur_id] = accumulateur

        # Une ligne en erreur ne contribue pas aux agrégats transmis au cœur :
        # sinon une ligne négative ou hors mois pourrait fabriquer une seconde
        # erreur agrégée (« heures creuses supérieures au total ») qui masque
        # la véritable cause. Le groupe et son compteur restent présents pour
        # que le contrôle « site sans compteur » reste exact.
        if len(erreurs) != erreurs_avant:
            continue
        assert date_lue is not None
        assert kwh is not None and heures_creuses is not None
        accumulateur["kwh"] += kwh
        accumulateur["kwhHeuresCreuses"] += heures_creuses
        accumulateur["dates"].add(date_lue)
        lignes_valides.append(
            {
                "compteur_id": compteur_id,
                "date": date_lue,
                "kwh": kwh,
                "kwh_heures_creuses": heures_creuses,
            }
        )

    fichier: list[dict[str, Any]] = []
    for groupe in groupes_sites.values():
        compteurs_groupe: list[dict[str, Any]] = []
        for accumulateur in groupe["compteurs"].values():
            compteurs_groupe.append(
                {
                    "compteur": accumulateur["compteur"],
                    "usage": accumulateur["usage"],
                    "kwh": round(accumulateur["kwh"], 3),
                    "kwhHeuresCreuses": round(
                        accumulateur["kwhHeuresCreuses"], 3
                    ),
                    "joursReleves": len(accumulateur["dates"]),
                }
            )
        fichier.append(
            {
                "site": groupe["site"],
                "objectifMensuelKwh": groupe["objectifMensuelKwh"],
                "compteurs": compteurs_groupe,
            }
        )

    # Un site du référentiel sans aucun relevé est transmis au cœur avec une
    # liste vide : il déclenchera « aucun compteur » et le rejet du fichier.
    for site in sites:
        if site["site_id"] not in groupes_sites:
            fichier.append(
                {
                    "site": site["ville"],
                    "objectifMensuelKwh": site["objectif_mensuel_kwh"],
                    "compteurs": [],
                }
            )

    return (
        {"fichier": fichier, "libelles": libelles},
        lignes_valides,
        erreurs,
        correspondance_site,
    )
