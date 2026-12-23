"""Lecture des tables par Athena.

Ce module remplit le contrat ``StockageSQL`` : ``QuestionsService`` n'utilise
que ``lire_lignes(sql, parametres)`` et ignore tout d'Athena. Les onze
questions restent donc du SQL ordinaire, lisible et testable à part.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from datetime import date
from typing import Any

from ..mois import valider_mois

ETATS_FINAUX = {"SUCCEEDED", "FAILED", "CANCELLED"}


class ErreurAthena(RuntimeError):
    """La requête a échoué ou n'a pas répondu à temps."""


def _litteral(valeur: Any) -> str:
    if isinstance(valeur, date):
        return f"DATE '{valeur.isoformat()}'"
    if isinstance(valeur, str):
        # Seule l'apostrophe est spéciale dans une chaîne SQL d'Athena.
        return "'" + valeur.replace("'", "''") + "'"
    raise TypeError(f"type de paramètre non pris en charge : {type(valeur)}")


def lier_parametres(sql: str, parametres: Sequence[Any]) -> str:
    """Remplace chaque « ? » par un littéral typé et échappé.

    Les requêtes du projet ne contiennent aucun « ? » dans une chaîne.
    """
    morceaux = sql.split("?")
    if len(morceaux) - 1 != len(parametres):
        raise ValueError("nombre de paramètres SQL incorrect")
    resultat = [morceaux[0]]
    for valeur, suite in zip(parametres, morceaux[1:], strict=True):
        resultat.extend((_litteral(valeur), suite))
    return "".join(resultat)


def _convertir(valeur: str | None, type_colonne: str) -> Any:
    if valeur is None:
        return None
    if type_colonne in {"tinyint", "smallint", "integer", "bigint"}:
        return int(valeur)
    if type_colonne in {"double", "float", "real", "decimal"}:
        return float(valeur)
    if type_colonne == "date":
        return date.fromisoformat(valeur)
    return valeur


class StockageAthena:
    def __init__(
        self,
        client: Any,
        base: str,
        groupe: str,
        *,
        delai_max_secondes: float = 45.0,
        pause_secondes: float = 0.25,
        horloge: Callable[[], float] = time.monotonic,
        dormir: Callable[[float], None] = time.sleep,
    ):
        self.client = client
        self.base = base
        self.groupe = groupe
        self.delai_max_secondes = delai_max_secondes
        self.pause_secondes = pause_secondes
        self._horloge = horloge
        self._dormir = dormir

    def lire_lignes(
        self, sql: str, parametres: Sequence[Any] | None = None
    ) -> list[tuple[Any, ...]]:
        identifiant = self.client.start_query_execution(
            QueryString=lier_parametres(sql, parametres or []),
            QueryExecutionContext={"Database": self.base},
            WorkGroup=self.groupe,
        )["QueryExecutionId"]
        self._attendre(identifiant)
        return self._resultats(identifiant)

    def _attendre(self, identifiant: str) -> None:
        limite = self._horloge() + self.delai_max_secondes
        while True:
            statut = self.client.get_query_execution(
                QueryExecutionId=identifiant
            )["QueryExecution"]["Status"]
            if statut["State"] in ETATS_FINAUX:
                break
            if self._horloge() >= limite:
                self.client.stop_query_execution(QueryExecutionId=identifiant)
                raise ErreurAthena("Athena n'a pas répondu à temps")
            self._dormir(self.pause_secondes)
        if statut["State"] != "SUCCEEDED":
            raison = statut.get("StateChangeReason", "raison inconnue")
            raise ErreurAthena(f"requête Athena {statut['State']} : {raison}")

    def _resultats(self, identifiant: str) -> list[tuple[Any, ...]]:
        lignes: list[tuple[Any, ...]] = []
        jeton: str | None = None
        premiere_page = True
        while True:
            options = {"NextToken": jeton} if jeton else {}
            page = self.client.get_query_results(
                QueryExecutionId=identifiant, **options
            )
            ensemble = page["ResultSet"]
            types = [
                colonne["Type"]
                for colonne in ensemble["ResultSetMetadata"]["ColumnInfo"]
            ]
            brutes = ensemble["Rows"]
            if premiere_page:
                brutes = brutes[1:]  # Athena répète les noms de colonnes.
                premiere_page = False
            for brute in brutes:
                lignes.append(
                    tuple(
                        _convertir(cellule.get("VarCharValue"), type_colonne)
                        for cellule, type_colonne in zip(
                            brute["Data"], types, strict=True
                        )
                    )
                )
            jeton = page.get("NextToken")
            if not jeton:
                return lignes

    def lire_mois_disponibles(self) -> list[str]:
        return [
            ligne[0]
            for ligne in self.lire_lignes(
                "SELECT DISTINCT mois FROM bilans_mensuels ORDER BY mois"
            )
        ]

    def lire_bilans(self, mois: str) -> list[dict[str, Any]]:
        lignes = self.lire_lignes(
            """
            SELECT b.site_id, s.ville, b.libelle, s.surface_m2,
                   s.objectif_mensuel_kwh, b.conso_totale_kwh,
                   b.compteur_max_conso, b.compteur_max_heures_creuses,
                   b.date_ingestion
            FROM bilans_mensuels b
            JOIN sites s ON s.site_id = b.site_id
            WHERE b.mois = ?
            ORDER BY b.site_id
            """,
            [valider_mois(mois)],
        )
        return [
            {
                "site_id": site_id,
                "ville": ville,
                "libelle": libelle,
                "surface_m2": surface,
                "objectif_mensuel_kwh": objectif,
                "conso_totale_kwh": round(conso, 2),
                "depassement_kwh": round(conso - objectif, 2),
                "objectif_depasse": conso > objectif,
                "compteur_max_conso": max_conso,
                "compteur_max_heures_creuses": max_creuses,
                "date_ingestion": date_ingestion,
            }
            for (
                site_id,
                ville,
                libelle,
                surface,
                objectif,
                conso,
                max_conso,
                max_creuses,
                date_ingestion,
            ) in lignes
        ]
