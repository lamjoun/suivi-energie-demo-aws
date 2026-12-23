"""Appel direct de la Lambda API, sans URL ni signature à gérer."""

from __future__ import annotations

import json
from typing import Any


class ErreurAppel(Exception):
    """Message lisible à afficher dans la page."""


class ClientLambda:
    def __init__(self, client: Any, fonction: str):
        self.client = client
        self.fonction = fonction

    def lire(self, chemin: str, **parametres: str) -> dict[str, Any]:
        reponse = self.client.invoke(
            FunctionName=self.fonction,
            InvocationType="RequestResponse",
            Payload=json.dumps(
                {"rawPath": chemin, "queryStringParameters": parametres}
            ).encode("utf-8"),
        )
        contenu = json.loads(reponse["Payload"].read())
        if "FunctionError" in reponse:
            raise ErreurAppel("La fonction Lambda a échoué ; voir ses journaux.")
        corps = json.loads(contenu["body"])
        if contenu["statusCode"] != 200:
            raise ErreurAppel(corps.get("detail", "erreur inconnue"))
        return corps
