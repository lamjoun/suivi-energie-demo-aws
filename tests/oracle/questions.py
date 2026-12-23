"""Réponses de référence aux 11 questions, calculées directement depuis les CSV.

Ce module est volontairement indépendant de l'application, du SQL et d'AWS. Il
relit les CSV de référence (sites, compteurs et tous les fichiers mensuels
présents) avec la seule bibliothèque standard, et sert de point de comparaison
aux réponses rendues par Athena : une erreur de SQL apparaît, au lieu d'être
recopiée des deux côtés.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path
from typing import Any

MOIS_REFERENCE = "2025-03"
ANNEE_REFERENCE = "2025"
SITE_REFERENCE = "LYO"
COMPTEUR_REFERENCE = "CH-01"


def _arrondi(valeur: float) -> float:
    return round(float(valeur), 2)


def _lire_csv(chemin: Path) -> list[dict[str, str]]:
    with chemin.open(encoding="utf-8-sig", newline="") as flux:
        return list(csv.DictReader(flux))


class ReponsesAttenduesCSV:
    """Calcule les réponses attendues à partir des seuls fichiers CSV."""

    def __init__(self, dossier_reference: Path | str):
        dossier = Path(dossier_reference)
        self.sites = {
            ligne["site_id"]: {
                "site_id": ligne["site_id"],
                "nom": ligne["nom"],
                "ville": ligne["ville"],
                "surface_m2": int(ligne["surface_m2"]),
                "objectif_mensuel_kwh": int(
                    ligne["objectif_mensuel_kwh"]
                ),
            }
            for ligne in _lire_csv(dossier / "sites.csv")
        }
        self.compteurs = {
            ligne["compteur_id"]: {
                "compteur_id": ligne["compteur_id"],
                "site_id": ligne["site_id"],
                "usage": ligne["usage"],
            }
            for ligne in _lire_csv(dossier / "compteurs.csv")
        }
        fichiers_releves = sorted(dossier.glob("releves-*.csv"))
        if not fichiers_releves:
            raise FileNotFoundError(
                f"aucun fichier releves-AAAA-MM.csv dans {dossier}"
            )
        self.releves: list[dict[str, Any]] = []
        for fichier in fichiers_releves:
            self.releves.extend(
                {
                    "compteur_id": ligne["compteur_id"],
                    "date": ligne["date"],
                    "kwh": float(ligne["kwh"]),
                    "kwh_heures_creuses": float(ligne["kwh_heures_creuses"]),
                }
                for ligne in _lire_csv(fichier)
            )
        self._premieres_apparitions: dict[str, int] = {}
        for indice, releve in enumerate(self.releves):
            self._premieres_apparitions.setdefault(
                releve["compteur_id"], indice
            )

    def _site_du_releve(self, releve: dict[str, Any]) -> str:
        return self.compteurs[releve["compteur_id"]]["site_id"]

    def _releves_du_mois(
        self, mois: str, site: str | None = None
    ) -> list[dict[str, Any]]:
        return [
            releve
            for releve in self.releves
            if releve["date"].startswith(f"{mois}-")
            and (
                site is None or self._site_du_releve(releve) == site
            )
        ]

    def _total_site_mois(self, site_id: str, mois: str) -> float:
        return sum(
            releve["kwh"]
            for releve in self._releves_du_mois(mois, site_id)
        )

    def _compteurs_du_site(self, site_id: str) -> list[str]:
        return sorted(
            (
                compteur_id
                for compteur_id, compteur in self.compteurs.items()
                if compteur["site_id"] == site_id
            ),
            key=lambda compteur_id: self._premieres_apparitions.get(
                compteur_id, len(self.releves)
            ),
        )

    def question_1(self, site: str, mois: str) -> dict[str, Any]:
        infos = self.sites[site]
        return {
            "site_id": site,
            "ville": infos["ville"],
            "libelle": infos["nom"],
            "mois": mois,
            "conso_totale_kwh": _arrondi(self._total_site_mois(site, mois)),
        }

    def _meilleur_compteur(
        self, site: str, mois: str, champ: str
    ) -> tuple[str, float]:
        totaux: dict[str, float] = defaultdict(float)
        for releve in self._releves_du_mois(mois, site):
            totaux[releve["compteur_id"]] += releve[champ]
        meilleur = self._compteurs_du_site(site)[0]
        for compteur_id in self._compteurs_du_site(site)[1:]:
            # Strictement supérieur : le premier compteur rencontré gagne.
            if totaux[compteur_id] > totaux[meilleur]:
                meilleur = compteur_id
        return meilleur, totaux[meilleur]

    def question_2(self, site: str, mois: str) -> dict[str, Any]:
        compteur_id, total = self._meilleur_compteur(site, mois, "kwh")
        return {
            "site_id": site,
            "mois": mois,
            "compteur_id": compteur_id,
            "usage": self.compteurs[compteur_id]["usage"],
            "kwh": _arrondi(total),
        }

    def question_3(self, site: str, mois: str) -> dict[str, Any]:
        compteur_id, total = self._meilleur_compteur(
            site, mois, "kwh_heures_creuses"
        )
        return {
            "site_id": site,
            "mois": mois,
            "compteur_id": compteur_id,
            "usage": self.compteurs[compteur_id]["usage"],
            "kwh_heures_creuses": _arrondi(total),
        }

    def question_4(self, compteur: str, mois: str) -> dict[str, Any]:
        lignes = [
            releve
            for releve in self.releves
            if releve["compteur_id"] == compteur
            and releve["date"].startswith(f"{mois}-")
        ]
        jours = {releve["date"] for releve in lignes}
        total = sum(releve["kwh"] for releve in lignes)
        return {
            "compteur_id": compteur,
            "usage": self.compteurs[compteur]["usage"],
            "mois": mois,
            "jours_releves": len(jours),
            "conso_totale_kwh": _arrondi(total),
            "moyenne_kwh_par_jour": _arrondi(total / len(jours)),
        }

    def question_5(self, mois: str) -> list[dict[str, Any]]:
        depassements = []
        for site_id in sorted(self.sites):
            infos = self.sites[site_id]
            conso = self._total_site_mois(site_id, mois)
            objectif = infos["objectif_mensuel_kwh"]
            if conso > objectif:
                depassements.append((conso - objectif, site_id, conso, infos))
        depassements.sort(key=lambda element: (-element[0], element[1]))
        return [
            {
                "site_id": site_id,
                "ville": infos["ville"],
                "libelle": infos["nom"],
                "conso_totale_kwh": _arrondi(conso),
                "objectif_mensuel_kwh": infos["objectif_mensuel_kwh"],
                "depassement_kwh": _arrondi(ecart),
            }
            for ecart, site_id, conso, infos in depassements
        ]

    def question_6(self, annee: str) -> list[dict[str, Any]]:
        totaux = []
        for site_id in sorted(self.sites):
            lignes = [
                releve
                for releve in self.releves
                if self._site_du_releve(releve) == site_id
                and releve["date"].startswith(f"{annee}-")
            ]
            if lignes:
                totaux.append(
                    (
                        sum(releve["kwh"] for releve in lignes),
                        site_id,
                        len({releve["date"][:7] for releve in lignes}),
                    )
                )
        totaux.sort(key=lambda element: (-element[0], element[1]))
        return [
            {
                "rang": rang,
                "site_id": site_id,
                "ville": self.sites[site_id]["ville"],
                "conso_totale_kwh": _arrondi(total),
                "nb_mois": nb_mois,
            }
            for rang, (total, site_id, nb_mois) in enumerate(totaux, start=1)
        ]

    def question_7(self, mois: str) -> list[dict[str, Any]]:
        resultat = []
        for site_id in sorted(self.sites):
            infos = self.sites[site_id]
            conso = self._total_site_mois(site_id, mois)
            surface = infos["surface_m2"]
            resultat.append(
                {
                    "site_id": site_id,
                    "ville": infos["ville"],
                    "surface_m2": surface,
                    "conso_totale_kwh": _arrondi(conso),
                    "kwh_par_m2": _arrondi(conso / surface)
                    if surface
                    else None,
                }
            )
        return resultat

    def question_8(self, mois: str) -> list[dict[str, Any]]:
        resultat = []
        for site_id in sorted(self.sites):
            lignes = self._releves_du_mois(mois, site_id)
            total = sum(ligne["kwh"] for ligne in lignes)
            heures_creuses = sum(
                ligne["kwh_heures_creuses"] for ligne in lignes
            )
            resultat.append(
                {
                    "site_id": site_id,
                    "ville": self.sites[site_id]["ville"],
                    "conso_totale_kwh": _arrondi(total),
                    "conso_heures_creuses_kwh": _arrondi(heures_creuses),
                    "part_heures_creuses_pct": _arrondi(
                        100.0 * heures_creuses / total
                    ),
                }
            )
        return resultat

    def question_9(
        self, site: str, annee: str | None = None
    ) -> list[dict[str, Any]]:
        par_mois: dict[str, float] = defaultdict(float)
        for releve in self.releves:
            if self._site_du_releve(releve) != site:
                continue
            mois = releve["date"][:7]
            if annee is not None and not mois.startswith(f"{annee}-"):
                continue
            par_mois[mois] += releve["kwh"]
        return [
            {"mois": mois, "conso_totale_kwh": _arrondi(par_mois[mois])}
            for mois in sorted(par_mois)
        ]

    def question_10(
        self, mois: str, site: str | None = None
    ) -> list[dict[str, Any]]:
        par_usage: dict[str, float] = defaultdict(float)
        for releve in self._releves_du_mois(mois, site):
            usage = self.compteurs[releve["compteur_id"]]["usage"]
            par_usage[usage] += releve["kwh"]
        total = sum(par_usage.values())
        return [
            {
                "usage": usage,
                "conso_kwh": _arrondi(conso),
                "part_pct": _arrondi(100.0 * conso / total)
                if total > 0
                else 0.0,
            }
            for usage, conso in sorted(
                par_usage.items(), key=lambda element: (-element[1], element[0])
            )
        ]

    def question_11(
        self,
        mois: str | None = None,
        annee: str | None = None,
        site: str | None = None,
    ) -> list[dict[str, Any]]:
        par_jour: dict[str, float] = defaultdict(float)
        if mois is not None:
            lignes = self._releves_du_mois(mois, site)
        elif annee is not None:
            lignes = [
                releve
                for releve in self.releves
                if releve["date"].startswith(f"{annee}-")
                and (
                    site is None or self._site_du_releve(releve) == site
                )
            ]
        else:
            raise ValueError("mois ou annee est obligatoire")
        for releve in lignes:
            par_jour[releve["date"]] += releve["kwh"]
        meilleurs = sorted(par_jour.items(), key=lambda element: (-element[1], element[0]))
        return [
            {"date": date, "conso_totale_kwh": _arrondi(conso)}
            for date, conso in meilleurs[:5]
        ]

    def repondre(
        self, numero: int, parametres: dict[str, str]
    ) -> Any:
        if numero == 1:
            return self.question_1(parametres["site"], parametres["mois"])
        if numero == 2:
            return self.question_2(parametres["site"], parametres["mois"])
        if numero == 3:
            return self.question_3(parametres["site"], parametres["mois"])
        if numero == 4:
            return self.question_4(
                parametres["compteur"], parametres["mois"]
            )
        if numero == 5:
            return self.question_5(parametres["mois"])
        if numero == 6:
            return self.question_6(parametres["annee"])
        if numero == 7:
            return self.question_7(parametres["mois"])
        if numero == 8:
            return self.question_8(parametres["mois"])
        if numero == 9:
            return self.question_9(
                parametres["site"], parametres.get("annee")
            )
        if numero == 10:
            return self.question_10(
                parametres["mois"], parametres.get("site")
            )
        if numero == 11:
            return self.question_11(
                mois=parametres.get("mois"),
                annee=parametres.get("annee"),
                site=parametres.get("site"),
            )
        raise ValueError(f"question inconnue : {numero}")


CAS_REFERENCE: list[dict[str, Any]] = [
    {
        "numero": 1,
        "parametres": {"site": SITE_REFERENCE, "mois": MOIS_REFERENCE},
    },
    {
        "numero": 2,
        "parametres": {"site": SITE_REFERENCE, "mois": MOIS_REFERENCE},
    },
    {
        "numero": 3,
        "parametres": {"site": SITE_REFERENCE, "mois": MOIS_REFERENCE},
    },
    {
        "numero": 4,
        "parametres": {"compteur": COMPTEUR_REFERENCE, "mois": MOIS_REFERENCE},
    },
    {"numero": 5, "parametres": {"mois": MOIS_REFERENCE}},
    {"numero": 6, "parametres": {"annee": ANNEE_REFERENCE}},
    {"numero": 7, "parametres": {"mois": MOIS_REFERENCE}},
    {"numero": 8, "parametres": {"mois": MOIS_REFERENCE}},
    {"numero": 9, "parametres": {"site": SITE_REFERENCE}},
    {"numero": 10, "parametres": {"mois": MOIS_REFERENCE}},
    {"numero": 11, "parametres": {"mois": MOIS_REFERENCE}},
]

CAS_VARIANTES: list[dict[str, Any]] = [
    {
        "numero": 4,
        "parametres": {"compteur": "IT-01", "mois": MOIS_REFERENCE},
    },
    {
        "numero": 9,
        "parametres": {"site": "NAN", "annee": ANNEE_REFERENCE},
    },
    {
        "numero": 10,
        "parametres": {"mois": MOIS_REFERENCE, "site": SITE_REFERENCE},
    },
    {
        "numero": 11,
        "parametres": {"mois": MOIS_REFERENCE, "site": SITE_REFERENCE},
    },
    {
        "numero": 11,
        "parametres": {"annee": ANNEE_REFERENCE},
    },
    {
        "numero": 11,
        "parametres": {"annee": ANNEE_REFERENCE, "site": SITE_REFERENCE},
    },
]
