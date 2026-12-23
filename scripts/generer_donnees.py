"""Génère les CSV de référence, de façon reproductible."""

from __future__ import annotations

import argparse
import calendar
import csv
import random
from datetime import date
from pathlib import Path
from typing import Any, Sequence

RACINE_DEPOT = Path(__file__).resolve().parents[1]
SORTIE_PAR_DEFAUT = RACINE_DEPOT / "data" / "reference"
GRAINE_PAR_DEFAUT = 20250314
MOIS_DE_REFERENCE = date(2025, 3, 1)

COLONNES_SITES = (
    "site_id",
    "nom",
    "ville",
    "surface_m2",
    "objectif_mensuel_kwh",
)
COLONNES_COMPTEURS = ("compteur_id", "site_id", "usage", "date_pose")
COLONNES_RELEVES = ("compteur_id", "date", "kwh", "kwh_heures_creuses")

# Les facteurs d'objectif servent uniquement à fabriquer un jeu de données
# parlant : certains sites dépassent leur objectif, d'autres non.
SITES = (
    {
        "site_id": "LYO",
        "nom": "Siège Part-Dieu",
        "ville": "Lyon",
        "surface_m2": 850,
        "facteur_objectif": 0.92,
    },
    {
        "site_id": "NAN",
        "nom": "Agence Erdre",
        "ville": "Nantes",
        "surface_m2": 620,
        "facteur_objectif": 1.10,
    },
    {
        "site_id": "LIL",
        "nom": "Centre Wazemmes",
        "ville": "Lille",
        "surface_m2": 540,
        "facteur_objectif": 0.95,
    },
    {
        "site_id": "BRE",
        "nom": "Agence Iroise",
        "ville": "Brest",
        "surface_m2": 480,
        "facteur_objectif": 1.12,
    },
    {
        "site_id": "MPL",
        "nom": "Antenne Antigone",
        "ville": "Montpellier",
        "surface_m2": 590,
        "facteur_objectif": 0.93,
    },
)

COMPTEURS = (
    {
        "compteur_id": "CH-01",
        "site_id": "LYO",
        "usage": "chauffage",
        "date_pose": "2019-03-01",
        "base_kwh_jour": 68.0,
        "part_heures_creuses": 0.38,
    },
    {
        "compteur_id": "EC-01",
        "site_id": "LYO",
        "usage": "eclairage",
        "date_pose": "2019-03-01",
        "base_kwh_jour": 25.0,
        "part_heures_creuses": 0.45,
    },
    {
        "compteur_id": "IT-01",
        "site_id": "LYO",
        "usage": "informatique",
        "date_pose": "2021-09-15",
        "base_kwh_jour": 34.0,
        "part_heures_creuses": 0.55,
    },
    {
        "compteur_id": "CH-02",
        "site_id": "NAN",
        "usage": "chauffage",
        "date_pose": "2018-11-20",
        "base_kwh_jour": 38.0,
        "part_heures_creuses": 0.40,
    },
    {
        "compteur_id": "IT-02",
        "site_id": "NAN",
        "usage": "informatique",
        "date_pose": "2020-02-03",
        "base_kwh_jour": 26.0,
        "part_heures_creuses": 0.52,
    },
    {
        "compteur_id": "CH-03",
        "site_id": "LIL",
        "usage": "chauffage",
        "date_pose": "2017-10-02",
        "base_kwh_jour": 43.0,
        "part_heures_creuses": 0.42,
    },
    {
        "compteur_id": "EC-03",
        "site_id": "LIL",
        "usage": "eclairage",
        "date_pose": "2017-10-02",
        "base_kwh_jour": 16.0,
        "part_heures_creuses": 0.48,
    },
    {
        "compteur_id": "AU-03",
        "site_id": "LIL",
        "usage": "autre",
        "date_pose": "2022-06-01",
        "base_kwh_jour": 14.0,
        "part_heures_creuses": 0.30,
    },
    {
        "compteur_id": "CH-04",
        "site_id": "BRE",
        "usage": "chauffage",
        "date_pose": "2019-09-16",
        "base_kwh_jour": 30.0,
        "part_heures_creuses": 0.36,
    },
    {
        "compteur_id": "EC-04",
        "site_id": "BRE",
        "usage": "eclairage",
        "date_pose": "2019-09-16",
        "base_kwh_jour": 13.0,
        "part_heures_creuses": 0.47,
    },
    {
        "compteur_id": "CL-05",
        "site_id": "MPL",
        "usage": "climatisation",
        "date_pose": "2021-04-12",
        "base_kwh_jour": 35.0,
        "part_heures_creuses": 0.33,
    },
    {
        "compteur_id": "IT-05",
        "site_id": "MPL",
        "usage": "informatique",
        "date_pose": "2020-01-06",
        "base_kwh_jour": 21.0,
        "part_heures_creuses": 0.50,
    },
)

_FACTEURS_WEEK_END = {
    "chauffage": 1.08,
    "eclairage": 0.68,
    "informatique": 0.52,
    "climatisation": 0.88,
    "autre": 0.75,
}


def _graine_du_mois(graine: int, annee: int, mois: int) -> int:
    """Décale la graine par mois, sans changer celle de mars 2025."""
    decalage = (
        annee * 12 + mois - (MOIS_DE_REFERENCE.year * 12 + MOIS_DE_REFERENCE.month)
    )
    return graine + decalage


def generer_releves_mois(
    annee: int, mois: int, graine: int = GRAINE_PAR_DEFAUT
) -> list[dict[str, Any]]:
    """Retourne les relevés journaliers d'un mois pour tous les compteurs."""
    if not 1 <= mois <= 12:
        raise ValueError("le mois doit être compris entre 1 et 12")
    hasard = random.Random(_graine_du_mois(graine, annee, mois))
    nombre_de_jours = calendar.monthrange(annee, mois)[1]
    jours = [date(annee, mois, jour) for jour in range(1, nombre_de_jours + 1)]
    releves: list[dict[str, Any]] = []
    for jour in jours:
        for compteur in COMPTEURS:
            facteur = 1.0
            if jour.weekday() >= 5:
                facteur = _FACTEURS_WEEK_END[compteur["usage"]]
            kwh = round(
                compteur["base_kwh_jour"] * facteur * hasard.uniform(0.84, 1.16),
                1,
            )
            heures_creuses = round(
                kwh
                * compteur["part_heures_creuses"]
                * hasard.uniform(0.92, 1.08),
                1,
            )
            heures_creuses = min(heures_creuses, kwh)
            releves.append(
                {
                    "compteur_id": compteur["compteur_id"],
                    "date": jour.isoformat(),
                    "kwh": kwh,
                    "kwh_heures_creuses": heures_creuses,
                }
            )
    return releves


def _sites_depuis_releves(
    releves: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Calcule les objectifs mensuels à partir des relevés d'un mois de référence."""

    site_du_compteur = {
        compteur["compteur_id"]: compteur["site_id"] for compteur in COMPTEURS
    }
    totaux_par_site = {site["site_id"]: 0.0 for site in SITES}
    for releve in releves:
        totaux_par_site[site_du_compteur[releve["compteur_id"]]] += releve["kwh"]

    sites: list[dict[str, Any]] = []
    for site in SITES:
        objectif = max(
            50,
            round(
                totaux_par_site[site["site_id"]]
                * site["facteur_objectif"]
                / 50
            )
            * 50,
        )
        sites.append(
            {
                "site_id": site["site_id"],
                "nom": site["nom"],
                "ville": site["ville"],
                "surface_m2": site["surface_m2"],
                "objectif_mensuel_kwh": objectif,
            }
        )
    return sites


def _compteurs_reference() -> list[dict[str, Any]]:
    return [
        {colonne: compteur[colonne] for colonne in COLONNES_COMPTEURS}
        for compteur in COMPTEURS
    ]


def generer_lignes(graine: int = GRAINE_PAR_DEFAUT) -> dict[str, list[dict[str, Any]]]:
    """Retourne les lignes des trois tables pour mars 2025."""
    releves = generer_releves_mois(2025, 3, graine)
    sites = _sites_depuis_releves(releves)
    return {
        "sites": sites,
        "compteurs": _compteurs_reference(),
        "releves": releves,
    }


def generer_lignes_annee(
    annee: int, graine: int = GRAINE_PAR_DEFAUT
) -> dict[str, Any]:
    """Retourne les lignes des douze mois d'une année."""
    if not 1 <= annee <= 9999:
        raise ValueError("l'année doit être comprise entre 1 et 9999")
    releves_par_mois = {
        f"{annee:04d}-{mois:02d}": generer_releves_mois(annee, mois, graine)
        for mois in range(1, 13)
    }
    return {
        "sites": _sites_depuis_releves(releves_par_mois[f"{annee:04d}-03"]),
        "compteurs": _compteurs_reference(),
        "releves_par_mois": releves_par_mois,
    }


def ecrire_csv(
    chemin: Path, colonnes: Sequence[str], lignes: Sequence[dict[str, Any]]
) -> None:
    """Écrit un CSV UTF-8 avec des fins de ligne Unix."""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with chemin.open("w", encoding="utf-8", newline="") as flux:
        ecrivain = csv.DictWriter(
            flux,
            fieldnames=colonnes,
            lineterminator="\n",
            extrasaction="ignore",
        )
        ecrivain.writeheader()
        ecrivain.writerows(lignes)


def generer_donnees(
    dossier: Path = SORTIE_PAR_DEFAUT,
    graine: int = GRAINE_PAR_DEFAUT,
) -> dict[str, Path]:
    """Écrit les trois CSV et retourne leurs chemins."""
    sortie = Path(dossier)
    tables = generer_lignes(graine)
    chemins = {
        "sites": sortie / "sites.csv",
        "compteurs": sortie / "compteurs.csv",
        "releves": sortie / "releves-2025-03.csv",
    }
    ecrire_csv(chemins["sites"], COLONNES_SITES, tables["sites"])
    ecrire_csv(chemins["compteurs"], COLONNES_COMPTEURS, tables["compteurs"])
    ecrire_csv(chemins["releves"], COLONNES_RELEVES, tables["releves"])
    return chemins


def generer_annee(
    dossier: Path = SORTIE_PAR_DEFAUT,
    annee: int = 2025,
    graine: int = GRAINE_PAR_DEFAUT,
) -> dict[str, Any]:
    """Écrit les référentiels et un fichier de relevés pour chacun des 12 mois."""
    sortie = Path(dossier)
    tables = generer_lignes_annee(annee, graine)
    chemins: dict[str, Any] = {
        "sites": sortie / "sites.csv",
        "compteurs": sortie / "compteurs.csv",
        "releves": {},
    }
    ecrire_csv(chemins["sites"], COLONNES_SITES, tables["sites"])
    ecrire_csv(chemins["compteurs"], COLONNES_COMPTEURS, tables["compteurs"])
    for mois, lignes in tables["releves_par_mois"].items():
        chemin = sortie / f"releves-{mois}.csv"
        ecrire_csv(chemin, COLONNES_RELEVES, lignes)
        chemins["releves"][mois] = chemin
    return chemins


def main(argv: Sequence[str] | None = None) -> int:
    analyseur = argparse.ArgumentParser(
        description=(
            "Générer les CSV de référence de mars 2025, ou les douze mois "
            "d'une année avec --annee."
        )
    )
    analyseur.add_argument(
        "--sortie",
        type=Path,
        default=SORTIE_PAR_DEFAUT,
        help="dossier de destination (par défaut : data/reference)",
    )
    analyseur.add_argument(
        "--graine",
        type=int,
        default=GRAINE_PAR_DEFAUT,
        help=f"graine du générateur (par défaut : {GRAINE_PAR_DEFAUT})",
    )
    analyseur.add_argument(
        "--annee",
        type=int,
        default=None,
        help="générer les douze mois de cette année (par exemple 2025)",
    )
    arguments = analyseur.parse_args(argv)
    if arguments.annee is None:
        chemins = generer_donnees(arguments.sortie, arguments.graine)
        for nom, chemin in chemins.items():
            print(f"{nom} : {chemin}")
    else:
        try:
            chemins = generer_annee(
                arguments.sortie, arguments.annee, arguments.graine
            )
        except ValueError as exc:
            analyseur.error(str(exc))
        print(f"sites : {chemins['sites']}")
        print(f"compteurs : {chemins['compteurs']}")
        for mois, chemin in chemins["releves"].items():
            print(f"releves {mois} : {chemin}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
