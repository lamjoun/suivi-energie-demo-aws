"""Les onze questions types, résolues en SQL.

Ce module ne connaît pas le moteur qui exécute le SQL : il reçoit un stockage
et n'utilise que sa méthode ``lire_lignes``. Ici, c'est Athena.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from copy import deepcopy
from datetime import date
from typing import Any

from ..mois import bornes_mois, valider_mois
from .stockage import StockageSQL


class ErreurQuestion(Exception):
    """Erreur fonctionnelle destinée à être traduite en réponse HTTP."""

    status_code = 400


class QuestionIntrouvable(ErreurQuestion):
    status_code = 404


class ParametreInvalide(ErreurQuestion):
    status_code = 422


class AucuneDonnee(ErreurQuestion):
    status_code = 404


def _parametre(
    nom: str,
    obligatoire: bool,
    exemple: str,
    description: str,
) -> dict[str, Any]:
    return {
        "nom": nom,
        "obligatoire": obligatoire,
        "exemple": exemple,
        "description": description,
    }


QUESTIONS: dict[int, dict[str, Any]] = {
    1: {
        "numero": 1,
        "titre": "Consommation totale d'un site sur un mois",
        "parametres": [
            _parametre("site", True, "LYO", "Identifiant du site"),
            _parametre("mois", True, "2025-03", "Mois au format AAAA-MM"),
        ],
        "exemple": "/questions/1?site=LYO&mois=2025-03",
    },
    2: {
        "numero": 2,
        "titre": "Compteur qui consomme le plus sur un site",
        "parametres": [
            _parametre("site", True, "LYO", "Identifiant du site"),
            _parametre("mois", True, "2025-03", "Mois au format AAAA-MM"),
        ],
        "exemple": "/questions/2?site=LYO&mois=2025-03",
    },
    3: {
        "numero": 3,
        "titre": "Compteur qui consomme le plus en heures creuses",
        "parametres": [
            _parametre("site", True, "LYO", "Identifiant du site"),
            _parametre("mois", True, "2025-03", "Mois au format AAAA-MM"),
        ],
        "exemple": "/questions/3?site=LYO&mois=2025-03",
    },
    4: {
        "numero": 4,
        "titre": "Consommation moyenne par jour d'un compteur",
        "parametres": [
            _parametre(
                "compteur", True, "CH-01", "Identifiant du compteur"
            ),
            _parametre("mois", True, "2025-03", "Mois au format AAAA-MM"),
        ],
        "exemple": "/questions/4?compteur=CH-01&mois=2025-03",
    },
    5: {
        "numero": 5,
        "titre": "Sites qui ont dépassé leur objectif mensuel",
        "parametres": [
            _parametre("mois", True, "2025-03", "Mois au format AAAA-MM"),
        ],
        "exemple": "/questions/5?mois=2025-03",
    },
    6: {
        "numero": 6,
        "titre": "Classement des sites sur l'année",
        "parametres": [
            _parametre("annee", True, "2025", "Année au format AAAA"),
        ],
        "exemple": "/questions/6?annee=2025",
    },
    7: {
        "numero": 7,
        "titre": "Consommation au m² de chaque site",
        "parametres": [
            _parametre("mois", True, "2025-03", "Mois au format AAAA-MM"),
        ],
        "exemple": "/questions/7?mois=2025-03",
    },
    8: {
        "numero": 8,
        "titre": "Part des heures creuses par site",
        "parametres": [
            _parametre("mois", True, "2025-03", "Mois au format AAAA-MM"),
        ],
        "exemple": "/questions/8?mois=2025-03",
    },
    9: {
        "numero": 9,
        "titre": "Évolution d'un site, mois par mois",
        "parametres": [
            _parametre("site", True, "LYO", "Identifiant du site"),
            _parametre(
                "annee", False, "2025", "Année facultative au format AAAA"
            ),
        ],
        "exemple": "/questions/9?site=LYO&annee=2025",
    },
    10: {
        "numero": 10,
        "titre": "Répartition par usage",
        "parametres": [
            _parametre("mois", True, "2025-03", "Mois au format AAAA-MM"),
            _parametre(
                "site",
                False,
                "LYO",
                "Site facultatif ; sans lui, tous les sites sont regroupés",
            ),
        ],
        "exemple": "/questions/10?mois=2025-03&site=LYO",
    },
    11: {
        "numero": 11,
        "titre": "Les 5 jours de plus forte consommation",
        "parametres": [
            _parametre(
                "annee",
                False,
                "2025",
                "Année facultative au format AAAA ; sans mois, porte sur toute l'année",
            ),
            _parametre(
                "mois",
                False,
                "2025-03",
                "Mois facultatif au format AAAA-MM ; prioritaire sur l'année",
            ),
            _parametre(
                "site",
                False,
                "LYO",
                "Site facultatif ; sans lui, tous les sites sont additionnés",
            ),
        ],
        "exemple": "/questions/11?annee=2025",
    },
}


def lister_questions() -> list[dict[str, Any]]:
    return deepcopy([QUESTIONS[numero] for numero in sorted(QUESTIONS)])


def _arrondi(valeur: Any) -> float:
    return round(float(valeur), 2)


class QuestionsService:
    def __init__(self, stockage: StockageSQL):
        self.stockage = stockage

    def repondre(
        self, numero: int, fournis: Mapping[str, str] | None = None
    ) -> dict[str, Any]:
        if numero not in QUESTIONS:
            raise QuestionIntrouvable(f"question inconnue : {numero}")
        parametres = self._preparer_parametres(numero, fournis or {})
        resultat = self._calculer(numero, parametres)
        return {
            "question": numero,
            "titre": QUESTIONS[numero]["titre"],
            "parametres": parametres,
            "resultat": resultat,
        }

    def _preparer_parametres(
        self, numero: int, fournis: Mapping[str, str]
    ) -> dict[str, str]:
        definitions = {
            definition["nom"]: definition
            for definition in QUESTIONS[numero]["parametres"]
        }
        inconnus = sorted(set(fournis) - set(definitions))
        if inconnus:
            raise ParametreInvalide(
                "paramètre(s) inconnu(s) : " + ", ".join(inconnus)
            )
        parametres: dict[str, str] = {}
        for nom, definition in definitions.items():
            valeur_brute = fournis.get(nom)
            valeur = valeur_brute.strip() if isinstance(valeur_brute, str) else ""
            if not valeur:
                if definition["obligatoire"]:
                    raise ParametreInvalide(
                        f"paramètre obligatoire manquant : {nom}"
                    )
                continue
            parametres[nom] = valeur
        return parametres

    def _mois_valide(self, mois: str) -> str:
        try:
            return valider_mois(mois)
        except ValueError as exc:
            raise ParametreInvalide(str(exc)) from exc

    def _annee_valide(self, annee: str) -> str:
        if (
            re.fullmatch(r"[0-9]{4}", annee) is None
            or not 1 <= int(annee) <= 9998
        ):
            raise ParametreInvalide(
                "l'année doit être au format AAAA et comprise entre 0001 et 9998"
            )
        return f"{int(annee):04d}"

    def _lignes(self, sql: str, parametres: list[Any]) -> list[tuple[Any, ...]]:
        return self.stockage.lire_lignes(sql, parametres)

    def _exiger_mois_present(self, mois: str) -> None:
        lignes = self._lignes(
            "SELECT 1 FROM bilans_mensuels WHERE mois = ? LIMIT 1", [mois]
        )
        if not lignes:
            raise AucuneDonnee(f"aucune donnée pour le mois {mois}")

    def _calculer(self, numero: int, p: Mapping[str, str]) -> Any:
        if numero == 1:
            return self._question_1(p["site"], self._mois_valide(p["mois"]))
        if numero == 2:
            return self._question_2(p["site"], self._mois_valide(p["mois"]))
        if numero == 3:
            return self._question_3(p["site"], self._mois_valide(p["mois"]))
        if numero == 4:
            return self._question_4(
                p["compteur"], self._mois_valide(p["mois"])
            )
        if numero == 5:
            return self._question_5(self._mois_valide(p["mois"]))
        if numero == 6:
            return self._question_6(self._annee_valide(p["annee"]))
        if numero == 7:
            return self._question_7(self._mois_valide(p["mois"]))
        if numero == 8:
            return self._question_8(self._mois_valide(p["mois"]))
        if numero == 9:
            annee = (
                self._annee_valide(p["annee"]) if "annee" in p else None
            )
            return self._question_9(p["site"], annee)
        if numero == 10:
            return self._question_10(
                self._mois_valide(p["mois"]), p.get("site")
            )
        if numero == 11:
            mois = self._mois_valide(p["mois"]) if "mois" in p else None
            annee = self._annee_valide(p["annee"]) if "annee" in p else None
            if mois is None and annee is None:
                raise ParametreInvalide(
                    "renseigner au moins le paramètre mois ou annee"
                )
            if (
                mois is not None
                and annee is not None
                and not mois.startswith(f"{annee}-")
            ):
                raise ParametreInvalide(
                    "le mois et l'année ne correspondent pas"
                )
            return self._question_11(mois, annee, p.get("site"))
        raise QuestionIntrouvable(f"question inconnue : {numero}")

    def _question_1(self, site: str, mois: str) -> dict[str, Any]:
        lignes = self._lignes(
            """
            SELECT b.site_id, s.ville, b.libelle, b.conso_totale_kwh
            FROM bilans_mensuels b
            JOIN sites s ON s.site_id = b.site_id
            WHERE b.site_id = ? AND b.mois = ?
            """,
            [site, mois],
        )
        if not lignes:
            raise AucuneDonnee(
                f"aucune donnée pour le site {site} au mois {mois}"
            )
        site_id, ville, libelle, conso = lignes[0]
        return {
            "site_id": site_id,
            "ville": ville,
            "libelle": libelle,
            "mois": mois,
            "conso_totale_kwh": _arrondi(conso),
        }

    def _question_2(self, site: str, mois: str) -> dict[str, Any]:
        debut, fin = bornes_mois(mois)
        lignes = self._lignes(
            """
            SELECT b.site_id, c.compteur_id, c.usage,
                   COALESCE(SUM(r.kwh), 0)
            FROM bilans_mensuels b
            JOIN compteurs c ON c.compteur_id = b.compteur_max_conso
            LEFT JOIN releves r
              ON r.compteur_id = c.compteur_id
             AND r.date >= ? AND r.date < ?
            WHERE b.site_id = ? AND b.mois = ?
            GROUP BY b.site_id, c.compteur_id, c.usage
            """,
            [debut, fin, site, mois],
        )
        if not lignes:
            raise AucuneDonnee(
                f"aucune donnée pour le site {site} au mois {mois}"
            )
        site_id, compteur_id, usage, kwh = lignes[0]
        return {
            "site_id": site_id,
            "mois": mois,
            "compteur_id": compteur_id,
            "usage": usage,
            "kwh": _arrondi(kwh),
        }

    def _question_3(self, site: str, mois: str) -> dict[str, Any]:
        debut, fin = bornes_mois(mois)
        lignes = self._lignes(
            """
            SELECT b.site_id, c.compteur_id, c.usage,
                   COALESCE(SUM(r.kwh_heures_creuses), 0)
            FROM bilans_mensuels b
            JOIN compteurs c
              ON c.compteur_id = b.compteur_max_heures_creuses
            LEFT JOIN releves r
              ON r.compteur_id = c.compteur_id
             AND r.date >= ? AND r.date < ?
            WHERE b.site_id = ? AND b.mois = ?
            GROUP BY b.site_id, c.compteur_id, c.usage
            """,
            [debut, fin, site, mois],
        )
        if not lignes:
            raise AucuneDonnee(
                f"aucune donnée pour le site {site} au mois {mois}"
            )
        site_id, compteur_id, usage, heures_creuses = lignes[0]
        return {
            "site_id": site_id,
            "mois": mois,
            "compteur_id": compteur_id,
            "usage": usage,
            "kwh_heures_creuses": _arrondi(heures_creuses),
        }

    def _question_4(self, compteur: str, mois: str) -> dict[str, Any]:
        debut, fin = bornes_mois(mois)
        lignes = self._lignes(
            """
            SELECT c.compteur_id, c.usage, COUNT(DISTINCT r.date),
                   SUM(r.kwh)
            FROM releves r
            JOIN compteurs c ON c.compteur_id = r.compteur_id
            WHERE c.compteur_id = ? AND r.date >= ? AND r.date < ?
            GROUP BY c.compteur_id, c.usage
            """,
            [compteur, debut, fin],
        )
        if not lignes:
            raise AucuneDonnee(
                f"aucune donnée pour le compteur {compteur} au mois {mois}"
            )
        compteur_id, usage, jours, total = lignes[0]
        jours_entiers = int(jours)
        return {
            "compteur_id": compteur_id,
            "usage": usage,
            "mois": mois,
            "jours_releves": jours_entiers,
            "conso_totale_kwh": _arrondi(total),
            "moyenne_kwh_par_jour": _arrondi(
                float(total) / jours_entiers
            ),
        }

    def _question_5(self, mois: str) -> list[dict[str, Any]]:
        self._exiger_mois_present(mois)
        lignes = self._lignes(
            """
            SELECT b.site_id, s.ville, b.libelle, b.conso_totale_kwh,
                   s.objectif_mensuel_kwh,
                   b.conso_totale_kwh - s.objectif_mensuel_kwh AS depassement
            FROM bilans_mensuels b
            JOIN sites s ON s.site_id = b.site_id
            WHERE b.mois = ? AND b.conso_totale_kwh > s.objectif_mensuel_kwh
            ORDER BY depassement DESC, b.site_id
            """,
            [mois],
        )
        return [
            {
                "site_id": site_id,
                "ville": ville,
                "libelle": libelle,
                "conso_totale_kwh": _arrondi(conso),
                "objectif_mensuel_kwh": int(objectif),
                "depassement_kwh": _arrondi(depassement),
            }
            for site_id, ville, libelle, conso, objectif, depassement in lignes
        ]

    def _question_6(self, annee: str) -> list[dict[str, Any]]:
        lignes = self._lignes(
            """
            SELECT s.site_id, s.ville, SUM(b.conso_totale_kwh),
                   COUNT(DISTINCT b.mois)
            FROM bilans_mensuels b
            JOIN sites s ON s.site_id = b.site_id
            WHERE b.mois LIKE ?
            GROUP BY s.site_id, s.ville
            ORDER BY SUM(b.conso_totale_kwh) DESC, s.site_id
            """,
            [f"{annee}-%"],
        )
        if not lignes:
            raise AucuneDonnee(f"aucune donnée pour l'année {annee}")
        return [
            {
                "rang": rang,
                "site_id": site_id,
                "ville": ville,
                "conso_totale_kwh": _arrondi(total),
                "nb_mois": int(nb_mois),
            }
            for rang, (site_id, ville, total, nb_mois) in enumerate(
                lignes, start=1
            )
        ]

    def _question_7(self, mois: str) -> list[dict[str, Any]]:
        self._exiger_mois_present(mois)
        lignes = self._lignes(
            """
            SELECT b.site_id, s.ville, s.surface_m2, b.conso_totale_kwh
            FROM bilans_mensuels b
            JOIN sites s ON s.site_id = b.site_id
            WHERE b.mois = ?
            ORDER BY b.site_id
            """,
            [mois],
        )
        resultat = []
        for site_id, ville, surface, conso in lignes:
            surface_entier = int(surface)
            par_m2 = (
                _arrondi(float(conso) / surface_entier)
                if surface_entier
                else None
            )
            resultat.append(
                {
                    "site_id": site_id,
                    "ville": ville,
                    "surface_m2": surface_entier,
                    "conso_totale_kwh": _arrondi(conso),
                    "kwh_par_m2": par_m2,
                }
            )
        return resultat

    def _question_8(self, mois: str) -> list[dict[str, Any]]:
        debut, fin = bornes_mois(mois)
        self._exiger_mois_present(mois)
        lignes = self._lignes(
            """
            SELECT c.site_id, s.ville, SUM(r.kwh),
                   SUM(r.kwh_heures_creuses)
            FROM releves r
            JOIN compteurs c ON c.compteur_id = r.compteur_id
            JOIN sites s ON s.site_id = c.site_id
            WHERE r.date >= ? AND r.date < ?
            GROUP BY c.site_id, s.ville
            ORDER BY c.site_id
            """,
            [debut, fin],
        )
        resultat = []
        for site_id, ville, total, heures_creuses in lignes:
            total_nombre = float(total)
            part = (
                100.0 * float(heures_creuses) / total_nombre
                if total_nombre > 0
                else 0.0
            )
            resultat.append(
                {
                    "site_id": site_id,
                    "ville": ville,
                    "conso_totale_kwh": _arrondi(total),
                    "conso_heures_creuses_kwh": _arrondi(heures_creuses),
                    "part_heures_creuses_pct": _arrondi(part),
                }
            )
        return resultat

    def _question_9(
        self, site: str, annee: str | None
    ) -> list[dict[str, Any]]:
        sql = """
            SELECT mois, conso_totale_kwh
            FROM bilans_mensuels
            WHERE site_id = ?
        """
        parametres: list[Any] = [site]
        if annee is not None:
            sql += " AND mois LIKE ?"
            parametres.append(f"{annee}-%")
        sql += " ORDER BY mois"
        lignes = self._lignes(sql, parametres)
        if not lignes:
            periode = f" pour l'année {annee}" if annee else ""
            raise AucuneDonnee(f"aucune donnée pour le site {site}{periode}")
        return [
            {"mois": mois, "conso_totale_kwh": _arrondi(conso)}
            for mois, conso in lignes
        ]

    def _question_10(
        self, mois: str, site: str | None
    ) -> list[dict[str, Any]]:
        self._exiger_mois_present(mois)
        debut, fin = bornes_mois(mois)
        sql = """
            SELECT c.usage, SUM(r.kwh)
            FROM releves r
            JOIN compteurs c ON c.compteur_id = r.compteur_id
            WHERE r.date >= ? AND r.date < ?
        """
        parametres: list[Any] = [debut, fin]
        if site is not None:
            sql += " AND c.site_id = ?"
            parametres.append(site)
        sql += " GROUP BY c.usage ORDER BY SUM(r.kwh) DESC, c.usage"
        lignes = self._lignes(sql, parametres)
        if not lignes:
            raise AucuneDonnee(
                f"aucune donnée pour le mois {mois}"
                + (f" et le site {site}" if site else "")
            )
        total = sum(float(conso) for _, conso in lignes)
        resultat = []
        for usage, conso in lignes:
            part = 100.0 * float(conso) / total if total > 0 else 0.0
            resultat.append(
                {
                    "usage": usage,
                    "conso_kwh": _arrondi(conso),
                    "part_pct": _arrondi(part),
                }
            )
        return resultat

    def _question_11(
        self,
        mois: str | None,
        annee: str | None,
        site: str | None,
    ) -> list[dict[str, Any]]:
        if mois is not None:
            self._exiger_mois_present(mois)
            debut, fin = bornes_mois(mois)
            periode = f"le mois {mois}"
        else:
            assert annee is not None
            debut = date(int(annee), 1, 1)
            fin = date(int(annee) + 1, 1, 1)
            periode = f"l'année {annee}"
        sql = """
            SELECT r.date, SUM(r.kwh)
            FROM releves r
            JOIN compteurs c ON c.compteur_id = r.compteur_id
            WHERE r.date >= ? AND r.date < ?
        """
        parametres: list[Any] = [debut, fin]
        if site is not None:
            sql += " AND c.site_id = ?"
            parametres.append(site)
        sql += (
            " GROUP BY r.date"
            " ORDER BY SUM(r.kwh) DESC, r.date ASC LIMIT 5"
        )
        lignes = self._lignes(sql, parametres)
        if not lignes:
            raise AucuneDonnee(
                f"aucune donnée pour {periode}"
                + (f" et le site {site}" if site else "")
            )
        return [
            {"date": jour.isoformat(), "conso_totale_kwh": _arrondi(conso)}
            for jour, conso in lignes
        ]
