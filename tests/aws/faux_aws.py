"""S3 et Athena simulés en mémoire, sans compte AWS.

Chaque appel est contrôlé avec la description officielle des services fournie
par botocore : un paramètre mal nommé ou mal typé fait échouer le test.
"""

from __future__ import annotations

import hashlib
import io
import json
from datetime import date
from pathlib import Path
from typing import Any

import botocore.session
import duckdb
from botocore.exceptions import ClientError
from botocore.validate import validate_parameters

RACINE = Path(__file__).resolve().parents[2]
TABLES = json.loads(
    (RACINE / "infra" / "demo" / "tables.json").read_text(encoding="utf-8")
)
TYPES_ATHENA = {"BIGINT": "bigint", "INTEGER": "integer", "HUGEINT": "bigint",
                "DOUBLE": "double", "DATE": "date", "VARCHAR": "varchar"}


class _FauxClient:
    service: str

    def __init__(self) -> None:
        self._modele = botocore.session.Session().get_service_model(self.service)
        self.appels: list[str] = []

    def _controler(self, operation: str, parametres: dict[str, Any]) -> None:
        self.appels.append(operation)
        validate_parameters(
            parametres, self._modele.operation_model(operation).input_shape
        )


def _erreur(code: str, operation: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": code}}, operation)


class FauxS3(_FauxClient):
    service = "s3"

    def __init__(self) -> None:
        super().__init__()
        self.objets: dict[str, bytes] = {}

    def _etag(self, cle: str) -> str:
        return f'"{hashlib.md5(self.objets[cle]).hexdigest()}"'

    def get_object(self, **p: Any) -> dict[str, Any]:
        self._controler("GetObject", p)
        if p["Key"] not in self.objets:
            raise _erreur("NoSuchKey", "GetObject")
        return {
            "Body": io.BytesIO(self.objets[p["Key"]]),
            "ETag": self._etag(p["Key"]),
        }

    def put_object(self, **p: Any) -> dict[str, Any]:
        self._controler("PutObject", p)
        self.objets[p["Key"]] = p["Body"]
        return {}

    def copy_object(self, **p: Any) -> dict[str, Any]:
        source = p["CopySource"]["Key"]
        self._controler(
            "CopyObject",
            {**p, "CopySource": f"{p['CopySource']['Bucket']}/{source}"},
        )
        if source not in self.objets:
            raise _erreur("NoSuchKey", "CopyObject")
        if p["CopySourceIfMatch"] != self._etag(source):
            raise _erreur("PreconditionFailed", "CopyObject")
        self.objets[p["Key"]] = self.objets[source]
        return {}

    def delete_object(self, **p: Any) -> dict[str, Any]:
        self._controler("DeleteObject", p)
        if p["Key"] in self.objets and p["IfMatch"] != self._etag(p["Key"]):
            raise _erreur("PreconditionFailed", "DeleteObject")
        self.objets.pop(p["Key"], None)
        return {}


class FauxAthena(_FauxClient):
    """Exécute le SQL reçu avec DuckDB, sur les CSV présents dans le faux S3."""

    service = "athena"

    def __init__(self, s3: FauxS3, dossier: Path, page: int = 3) -> None:
        super().__init__()
        self.s3 = s3
        self.dossier = dossier
        self.page = page
        self.requetes: list[str] = []
        self.resultats: dict[str, tuple[list[Any], list[Any]]] = {}

    def start_query_execution(self, **p: Any) -> dict[str, Any]:
        self._controler("StartQueryExecution", p)
        self.requetes.append(p["QueryString"])
        with duckdb.connect() as base:
            for table, definition in TABLES.items():
                self._creer_table(base, table, definition["colonnes"])
            curseur = base.execute(p["QueryString"])
            colonnes = [(c[0], str(c[1])) for c in curseur.description]
            lignes = curseur.fetchall()
        identifiant = f"requete-{len(self.requetes)}"
        self.resultats[identifiant] = (colonnes, lignes)
        return {"QueryExecutionId": identifiant}

    def _creer_table(self, base: Any, table: str, colonnes: list[Any]) -> None:
        # Comme Glue : colonnes prises dans l'ordre, en-tête ignoré.
        schema = ", ".join(f'"{nom}" {type_}' for nom, type_ in colonnes)
        base.execute(f'CREATE TABLE "{table}" ({schema})')
        for cle, contenu in self.s3.objets.items():
            if cle.startswith(f"tables/{table}/"):
                chemin = self.dossier / Path(cle).name
                chemin.write_bytes(contenu)
                base.execute(
                    f"COPY \"{table}\" FROM '{chemin.as_posix()}' (HEADER)"
                )

    def get_query_execution(self, **p: Any) -> dict[str, Any]:
        self._controler("GetQueryExecution", p)
        return {"QueryExecution": {"Status": {"State": "SUCCEEDED"}}}

    def get_query_results(self, **p: Any) -> dict[str, Any]:
        self._controler("GetQueryResults", p)
        colonnes, lignes = self.resultats[p["QueryExecutionId"]]
        textes = [[nom for nom, _ in colonnes]] + [
            [
                valeur.isoformat() if isinstance(valeur, date)
                else None if valeur is None
                else str(valeur)
                for valeur in ligne
            ]
            for ligne in lignes
        ]
        debut = int(p.get("NextToken", 0))
        fin = debut + self.page
        reponse: dict[str, Any] = {
            "ResultSet": {
                "ResultSetMetadata": {
                    "ColumnInfo": [
                        {"Name": nom, "Type": TYPES_ATHENA[type_]}
                        for nom, type_ in colonnes
                    ]
                },
                "Rows": [
                    {
                        "Data": [
                            {} if t is None else {"VarCharValue": t}
                            for t in ligne
                        ]
                    }
                    for ligne in textes[debut:fin]
                ],
            }
        }
        if fin < len(textes):
            reponse["NextToken"] = str(fin)
        return reponse
