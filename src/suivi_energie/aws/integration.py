"""Intégration d'un CSV déposé dans S3.

La lecture, les contrôles et les calculs sont les mêmes qu'en local. Seuls
changent l'endroit où l'on lit et celui où l'on écrit.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import tempfile
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from botocore.exceptions import ClientError

from ..adaptateurs.entree_csv import preparer_entree_depuis_csv
from ..coeur import calculer_bilans
from ..mois import mois_du_nom_de_fichier
from .config import (
    CLE_COMPTEURS,
    CLE_SITES,
    PREFIXE_DEPOT,
    PREFIXE_REJETS,
    PREFIXE_TRAITES,
    ConfigurationAWS,
    cle_bilans,
    cle_releves,
)

journal = logging.getLogger(__name__)

COLONNES_RELEVES = ("compteur_id", "date", "kwh", "kwh_heures_creuses")
COLONNES_BILANS = (
    "site_id",
    "mois",
    "conso_totale_kwh",
    "compteur_max_conso",
    "compteur_max_heures_creuses",
    "libelle",
    "date_ingestion",
)
CODES_ABSENT = {"NoSuchKey", "404", "NotFound"}
CODES_REMPLACE = {"PreconditionFailed", "412"}


def _horloge_utc() -> datetime:
    return datetime.now(timezone.utc)


def _code(erreur: ClientError) -> str:
    return str(erreur.response.get("Error", {}).get("Code", ""))


def _ecrire_csv(
    colonnes: Sequence[str], lignes: Sequence[Mapping[str, Any]]
) -> bytes:
    flux = io.StringIO(newline="")
    redacteur = csv.DictWriter(flux, colonnes, lineterminator="\n")
    redacteur.writeheader()
    redacteur.writerows(lignes)
    return flux.getvalue().encode("utf-8")


class IntegrationS3:
    def __init__(
        self,
        client: Any,
        configuration: ConfigurationAWS,
        horloge: Callable[[], datetime] = _horloge_utc,
    ):
        self.client = client
        self.bucket = configuration.bucket
        self.horloge = horloge

    def _lire_reference(self, cle: str) -> list[dict[str, str]]:
        contenu = self.client.get_object(Bucket=self.bucket, Key=cle)["Body"]
        texte = contenu.read().decode("utf-8-sig")
        return [
            {nom: (valeur or "").strip() for nom, valeur in ligne.items()}
            for ligne in csv.DictReader(io.StringIO(texte, newline=""))
        ]

    def _lire_sites(self) -> list[dict[str, Any]]:
        sites = [
            {
                **ligne,
                "surface_m2": int(ligne["surface_m2"]),
                "objectif_mensuel_kwh": int(ligne["objectif_mensuel_kwh"]),
            }
            for ligne in self._lire_reference(CLE_SITES)
        ]
        return sorted(sites, key=lambda site: site["site_id"])

    def _ecrire(self, cle: str, contenu: bytes, type_contenu: str) -> None:
        self.client.put_object(
            Bucket=self.bucket,
            Key=cle,
            Body=contenu,
            ContentType=type_contenu,
        )

    def _deplacer(self, source: str, destination: str, etag: str) -> None:
        """Range exactement la version lue, jamais un dépôt plus récent.

        Si le fichier a été redéposé ou déjà rangé entre-temps, on n'y touche
        pas : la notification du nouveau dépôt le traitera.
        """
        try:
            self.client.copy_object(
                Bucket=self.bucket,
                Key=destination,
                CopySource={"Bucket": self.bucket, "Key": source},
                CopySourceIfMatch=etag,
            )
            self.client.delete_object(
                Bucket=self.bucket, Key=source, IfMatch=etag
            )
        except ClientError as erreur:
            if _code(erreur) not in CODES_ABSENT | CODES_REMPLACE:
                raise
            journal.warning("%s a changé pendant son traitement", source)

    def integrer(self, cle: str) -> dict[str, Any]:
        nom = cle.removeprefix(PREFIXE_DEPOT)
        mois = mois_du_nom_de_fichier(nom)
        if not cle.startswith(PREFIXE_DEPOT) or mois is None:
            journal.warning("Fichier ignoré, nom non reconnu : %s", cle)
            return {"fichier": nom, "statut": "ignore"}

        try:
            objet = self.client.get_object(Bucket=self.bucket, Key=cle)
        except ClientError as erreur:
            if _code(erreur) not in CODES_ABSENT:
                raise
            # S3 peut envoyer deux fois la même notification.
            journal.info("Fichier déjà rangé : %s", cle)
            return {"fichier": nom, "statut": "deja_traite"}
        etag = objet["ETag"]

        with tempfile.TemporaryDirectory() as dossier:
            chemin = Path(dossier) / nom
            chemin.write_bytes(objet["Body"].read())
            entree, releves, erreurs, sites_par_ville = (
                preparer_entree_depuis_csv(
                    chemin,
                    mois,
                    self._lire_sites(),
                    self._lire_reference(CLE_COMPTEURS),
                )
            )

        instant = self.horloge()
        calcul = calculer_bilans(entree, instant) if entree else None
        code = "donnees_invalides" if erreurs else None
        details = list(erreurs)
        if calcul and calcul["erreur"]:
            # Comme en local : les libellés ne comptent que si les données
            # du fichier sont valides.
            if not erreurs or calcul["erreur"] == "donnees_invalides":
                code = code or calcul["erreur"]
                details.extend(calcul["details"])

        resultat = {
            "fichier": nom,
            "mois": mois,
            "date_traitement": instant.isoformat(),
        }
        if code is not None:
            rapport = {
                **resultat,
                "statut": "rejete",
                "erreur": code,
                "details": list(dict.fromkeys(details)),
            }
            self._ecrire(
                f"{PREFIXE_REJETS}{Path(nom).stem}.erreurs.json",
                (
                    json.dumps(rapport, ensure_ascii=False, indent=2) + "\n"
                ).encode("utf-8"),
                "application/json",
            )
            self._deplacer(cle, PREFIXE_REJETS + nom, etag)
            journal.warning("Fichier rejeté : %s (%s)", nom, code)
            return rapport

        assert calcul is not None
        date_ingestion = (
            instant.astimezone(timezone.utc)
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z")
        )
        bilans = [
            {
                "site_id": sites_par_ville[ligne["site"]],
                "mois": mois,
                "conso_totale_kwh": ligne["consoTotaleKwh"],
                "compteur_max_conso": ligne["compteurMaxConso"]["compteur"],
                "compteur_max_heures_creuses": ligne[
                    "compteurMaxHeuresCreuses"
                ]["compteur"],
                "libelle": ligne["libelle"],
                "date_ingestion": date_ingestion,
            }
            for ligne in calcul["lignes_ecrites"]
        ]
        # Un objet par mois, au nom fixe : rejouer remplace, sans doublon. Les
        # bilans viennent en dernier, car ce sont eux qui signalent le mois.
        self._ecrire(
            cle_releves(mois), _ecrire_csv(COLONNES_RELEVES, releves), "text/csv"
        )
        self._ecrire(
            cle_bilans(mois), _ecrire_csv(COLONNES_BILANS, bilans), "text/csv"
        )
        self._deplacer(cle, PREFIXE_TRAITES + nom, etag)
        journal.info("Fichier intégré : %s (%s bilans)", nom, len(bilans))
        return {
            **resultat,
            "statut": "integre",
            "erreur": None,
            "details": [],
            "nb_bilans": len(bilans),
            "nb_releves": len(releves),
        }
