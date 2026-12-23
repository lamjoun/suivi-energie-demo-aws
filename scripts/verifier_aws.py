"""Teste la démo déployée sur AWS et compare ses réponses à l'oracle.

python -m scripts.verifier_aws

L'oracle (``tests/oracle/questions.py``) recalcule les réponses attendues
directement depuis les CSV, avec la seule bibliothèque standard : il ne partage
ni SQL, ni Athena, ni aucun code applicatif avec ce qui est vérifié. Un écart
signale donc une vraie erreur, pas une erreur recopiée des deux côtés.

Le CSV de mars 2025 est déposé dans S3 : la page Streamlit a ensuite des
données à afficher.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import boto3
from botocore.exceptions import ClientError

from tests.oracle.questions import (
    CAS_REFERENCE,
    CAS_VARIANTES,
    ReponsesAttenduesCSV,
)

from .lancer_cas import RACINE_DEPOT, charger_cas, comparer_resultat

NOM = "suivi-energie-demo"
REGION = "eu-west-3"
MOIS = "2025-03"
FICHIER = f"releves-{MOIS}.csv"
REFERENCE = RACINE_DEPOT / "data" / "reference"


class EchecVerification(Exception):
    """Un résultat d'AWS n'est pas celui attendu."""


class Demo:
    """Accès à la démo déployée."""

    def __init__(
        self,
        s3: Any,
        fonctions: Any,
        bucket: str,
        attendre: Callable[[float], None] = time.sleep,
    ):
        self.s3 = s3
        self.fonctions = fonctions
        self.bucket = bucket
        self.attendre = attendre

    def appeler(self, fonction: str, evenement: dict[str, Any]) -> Any:
        reponse = self.fonctions.invoke(
            FunctionName=f"{NOM}-{fonction}",
            Payload=json.dumps(evenement).encode("utf-8"),
        )
        contenu = json.loads(reponse["Payload"].read())
        if "FunctionError" in reponse:
            raise EchecVerification(f"{fonction} a échoué : {contenu}")
        return contenu

    def lire(self, chemin: str, **parametres: str) -> dict[str, Any]:
        # Juste après une création, les droits mettent quelques secondes à agir.
        for essai in range(6):
            reponse = self.appeler(
                "api", {"rawPath": chemin, "queryStringParameters": parametres}
            )
            if reponse["statusCode"] == 200:
                return json.loads(reponse["body"])
            if reponse["statusCode"] != 503:
                break
            self.attendre(10)
        raise EchecVerification(f"{chemin} {parametres} : {reponse}")

    def deposer(self, chemin: Path, minutes: int = 10) -> None:
        cle = f"depot/{chemin.name}"
        # Sur un bucket neuf, S3 met environ cinq minutes avant de prévenir la
        # fonction, et un fichier déposé trop tôt n'est jamais signalé. On le
        # redépose donc chaque minute : un double traitement ne crée rien de plus.
        for minute in range(minutes):
            if minute:
                print(f"    {FICHIER} attend encore : nouveau dépôt", flush=True)
            self.s3.put_object(
                Bucket=self.bucket, Key=cle, Body=chemin.read_bytes()
            )
            for _ in range(12):
                try:
                    self.s3.get_object(Bucket=self.bucket, Key=cle)
                except ClientError as erreur:
                    if erreur.response["Error"]["Code"] != "NoSuchKey":
                        raise
                    return
                self.attendre(5)
        raise EchecVerification(f"{cle} n'a pas été traité en {minutes} minutes")


def cas_de_reference(demo: Demo) -> int:
    cas_liste = charger_cas()
    for cas in cas_liste:
        ecarts = comparer_resultat(
            cas,
            demo.appeler("integration", {"mode": "essai", "entree": cas["entree"]}),
        )
        if ecarts:
            raise EchecVerification(f"cas {cas['id']} : {ecarts}")
    return len(cas_liste)


def preparer_oracle(dossier: Path) -> ReponsesAttenduesCSV:
    """Donne à l'oracle exactement les CSV que la démo AWS a reçus.

    Le dépôt versionne douze mois ; un seul est déposé dans S3. L'oracle ne
    doit voir que celui-là, sinon les questions annuelles compareraient douze
    mois à un seul.
    """
    for nom in ("sites.csv", "compteurs.csv", FICHIER):
        shutil.copyfile(REFERENCE / nom, dossier / nom)
    return ReponsesAttenduesCSV(dossier)


def comparer_les_bilans(
    demo: Demo, attendus: ReponsesAttenduesCSV, debut: datetime
) -> int:
    """Compare les bilans d'Athena aux totaux recalculés depuis les CSV."""
    bilans = demo.lire("/bilans", mois=MOIS)["bilans"]
    if len(bilans) != len(attendus.sites):
        raise EchecVerification(
            f"{len(bilans)} bilans au lieu de {len(attendus.sites)}"
        )
    depasses = {
        ligne["site_id"] for ligne in attendus.question_5(MOIS)
    }
    for bilan in bilans:
        site = bilan["site_id"]
        if site not in attendus.sites:
            raise EchecVerification(f"site inconnu dans les bilans : {site}")
        infos = attendus.sites[site]
        total = attendus.question_1(site, MOIS)["conso_totale_kwh"]
        objectif = infos["objectif_mensuel_kwh"]
        obtenu = {
            "ville": bilan["ville"],
            "libelle": bilan["libelle"],
            "surface_m2": bilan["surface_m2"],
            "objectif_mensuel_kwh": bilan["objectif_mensuel_kwh"],
            "conso_totale_kwh": bilan["conso_totale_kwh"],
            "depassement_kwh": bilan["depassement_kwh"],
            "objectif_depasse": bilan["objectif_depasse"],
            "compteur_max_conso": bilan["compteur_max_conso"],
            "compteur_max_heures_creuses": bilan["compteur_max_heures_creuses"],
        }
        attendu = {
            "ville": infos["ville"],
            "libelle": infos["nom"],
            "surface_m2": infos["surface_m2"],
            "objectif_mensuel_kwh": objectif,
            "conso_totale_kwh": total,
            "depassement_kwh": round(total - objectif, 2),
            "objectif_depasse": site in depasses,
            "compteur_max_conso": attendus.question_2(site, MOIS)["compteur_id"],
            "compteur_max_heures_creuses": attendus.question_3(site, MOIS)[
                "compteur_id"
            ],
        }
        if obtenu != attendu:
            raise EchecVerification(
                f"bilan de {site} : attendu {attendu}, obtenu {obtenu}"
            )
        if datetime.fromisoformat(bilan["date_ingestion"]) < debut:
            raise EchecVerification(
                f"le bilan de {site} date d'un dépôt antérieur à ce test"
            )
    return len(bilans)


def comparer_les_questions(demo: Demo, attendus: ReponsesAttenduesCSV) -> int:
    """Compare les 11 questions, et leurs variantes, à l'oracle."""
    cas = CAS_REFERENCE + CAS_VARIANTES
    for element in cas:
        numero, parametres = element["numero"], element["parametres"]
        attendu = json.loads(
            json.dumps(attendus.repondre(numero, parametres), default=str)
        )
        obtenu = demo.lire(f"/questions/{numero}", **parametres)["resultat"]
        if obtenu != attendu:
            raise EchecVerification(
                f"question {numero} {parametres} : "
                f"attendu {attendu}, obtenu {obtenu}"
            )
    return len(cas)


def refuser_un_appel_non_signe(url: str) -> None:
    try:
        with urllib.request.urlopen(f"{url}mois", timeout=70) as reponse:
            statut = reponse.status
    except urllib.error.HTTPError as erreur:
        statut = erreur.code
    if statut != 403:
        raise EchecVerification(f"appel non signé : {statut} au lieu de 403")


def main() -> int:
    session = boto3.Session(region_name=REGION)
    compte = session.client("sts").get_caller_identity()["Account"]
    fonctions = session.client("lambda")
    demo = Demo(session.client("s3"), fonctions, f"{NOM}-donnees-{compte}")
    try:
        print(f"OK  {cas_de_reference(demo)} cas de référence, sans rien écrire")
        debut = datetime.now(timezone.utc).replace(microsecond=0)
        demo.deposer(REFERENCE / FICHIER)
        print(f"OK  {FICHIER} déposé et traité")
        with tempfile.TemporaryDirectory() as dossier:
            attendus = preparer_oracle(Path(dossier))
            bilans = comparer_les_bilans(demo, attendus, debut)
            questions = comparer_les_questions(demo, attendus)
        print(f"OK  {bilans} bilans conformes à l'oracle")
        print(f"OK  {questions} réponses conformes à l'oracle")
        refuser_un_appel_non_signe(
            fonctions.get_function_url_config(FunctionName=f"{NOM}-api")[
                "FunctionUrl"
            ]
        )
        print("OK  appel non signé refusé (403)")
    except EchecVerification as erreur:
        print(f"ECHEC  {erreur}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
