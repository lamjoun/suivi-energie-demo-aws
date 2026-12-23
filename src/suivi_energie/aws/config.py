"""Configuration des fonctions Lambda, lue dans l'environnement."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

PREFIXE_DEPOT = "depot/"
PREFIXE_TRAITES = "traites/"
PREFIXE_REJETS = "rejets/"
CLE_SITES = "tables/sites/sites.csv"
CLE_COMPTEURS = "tables/compteurs/compteurs.csv"


def cle_releves(mois: str) -> str:
    return f"tables/releves/releves-{mois}.csv"


def cle_bilans(mois: str) -> str:
    return f"tables/bilans_mensuels/bilans-{mois}.csv"


@dataclass(frozen=True)
class ConfigurationAWS:
    bucket: str
    base_glue: str
    groupe_athena: str

    @classmethod
    def depuis_environnement(
        cls, environ: Mapping[str, str] | None = None
    ) -> ConfigurationAWS:
        valeurs = os.environ if environ is None else environ
        return cls(
            bucket=valeurs["BUCKET_DONNEES"],
            base_glue=valeurs["BASE_GLUE"],
            groupe_athena=valeurs["GROUPE_ATHENA"],
        )
