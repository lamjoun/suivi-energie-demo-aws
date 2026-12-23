"""Points d'entrée des deux fonctions Lambda.

- ``integration`` : notification S3, ou essai à blanc d'un cas de test ;
- ``api`` : consultation, par l'URL signée (Postman) ou par appel direct
  (Streamlit). Les deux utilisent le même format d'événement.
"""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from typing import Any
from urllib.parse import unquote_plus

import boto3

from ..adaptateurs.questions import (
    ErreurQuestion,
    QuestionsService,
    lister_questions,
)
from ..coeur import calculer_bilans
from ..mois import valider_mois
from .athena import ErreurAthena, StockageAthena
from .config import ConfigurationAWS
from .integration import IntegrationS3, _horloge_utc

logging.getLogger("suivi_energie").setLevel(logging.INFO)
journal = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _service_integration() -> IntegrationS3:
    return IntegrationS3(
        boto3.client("s3"), ConfigurationAWS.depuis_environnement()
    )


@lru_cache(maxsize=1)
def _stockage() -> StockageAthena:
    configuration = ConfigurationAWS.depuis_environnement()
    return StockageAthena(
        boto3.client("athena"),
        configuration.base_glue,
        configuration.groupe_athena,
    )


def integration(evenement: dict[str, Any], _contexte: Any) -> dict[str, Any]:
    if evenement.get("mode") == "essai":
        # Rien n'est lu ni écrit : on renvoie seulement le résultat du cœur.
        return calculer_bilans(evenement["entree"], _horloge_utc())
    # Une exception fait échouer l'appel : Lambda le rejoue alors tout seul.
    return {
        "resultats": [
            _service_integration().integrer(
                unquote_plus(enregistrement["s3"]["object"]["key"])
            )
            for enregistrement in evenement.get("Records", [])
        ]
    }


def _reponse(statut: int, corps: Any) -> dict[str, Any]:
    return {
        "statusCode": statut,
        "headers": {"content-type": "application/json; charset=utf-8"},
        "body": json.dumps(corps, ensure_ascii=False),
    }


def _router(chemin: str, parametres: dict[str, str]) -> dict[str, Any]:
    if chemin == "/sante":
        return _reponse(200, {"statut": "ok"})
    if chemin == "/mois":
        return _reponse(200, {"mois": _stockage().lire_mois_disponibles()})
    if chemin == "/bilans":
        try:
            mois = valider_mois(parametres.get("mois", ""))
        except ValueError as erreur:
            return _reponse(422, {"detail": str(erreur)})
        return _reponse(
            200, {"mois": mois, "bilans": _stockage().lire_bilans(mois)}
        )
    if chemin == "/questions":
        return _reponse(200, {"questions": lister_questions()})
    numero = chemin.removeprefix("/questions/")
    if numero != chemin and numero.isascii() and numero.isdigit():
        try:
            return _reponse(
                200,
                QuestionsService(_stockage()).repondre(  # type: ignore[arg-type]
                    int(numero), parametres
                ),
            )
        except ErreurQuestion as erreur:
            return _reponse(erreur.status_code, {"detail": str(erreur)})
    return _reponse(404, {"detail": "adresse inconnue"})


def api(evenement: dict[str, Any], _contexte: Any) -> dict[str, Any]:
    methode = (
        evenement.get("requestContext", {})
        .get("http", {})
        .get("method", "GET")
    )
    if methode != "GET":
        return _reponse(405, {"detail": "seules les lectures sont permises"})
    chemin = evenement.get("rawPath", "/").rstrip("/") or "/"
    try:
        return _router(chemin, evenement.get("queryStringParameters") or {})
    except ErreurAthena:
        journal.exception("Échec d'Athena sur %s", chemin)
        return _reponse(
            503, {"detail": "données indisponibles ; consulter les journaux"}
        )
