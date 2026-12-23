"""Deuxième chaîne de déploiement : CodeBuild, dans AWS.

Elle lance exactement le même script que GitHub Actions, ``infra/ci.sh``, par
``infra/buildspec.yml``. La page peut donc créer et supprimer la démo avec
l'une ou l'autre, et on compare les deux sur le même travail.

Différence essentielle : GitHub Actions reçoit un accès temporaire par OIDC,
alors que CodeBuild tourne déjà dans le compte AWS avec un rôle de service.
En échange, sa lecture du dépôt passe par une connexion GitHub qu'il faut
autoriser une fois dans la console AWS.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from deploiement import CREER, SUPPRIMER, Execution

NOM = "suivi-energie-demo"
REGION = "eu-west-3"
CONFIRMATION = "SUPPRIMER"
# Ce que la page montre, et ce que ci.sh attend.
ACTIONS = {CREER: "creer", SUPPRIMER: "supprimer"}
# AWS met quelques secondes à montrer une exécution qu'on vient de demander.
ATTENTE_MAXIMALE = 120
EXECUTIONS_LUES = 10

PHASES_CACHEES = {"SUBMITTED", "QUEUED", "COMPLETED"}
LIEN_CONNEXIONS = (
    f"https://{REGION}.console.aws.amazon.com/codesuite/settings/connections"
    f"?region={REGION}"
)


class ErreurCodeBuild(Exception):
    """Message lisible à afficher dans la page."""


class ProjetAbsent(ErreurCodeBuild):
    """Le projet n'est pas encore dans le socle.

    Ce n'est pas une panne : c'est l'état normal avant la première création.
    Lire les exécutions répond alors « aucune », et la page reste utilisable —
    sans quoi le bouton qui créerait le projet serait lui-même bloqué.
    """


def _console(build: dict[str, Any]) -> str:
    """Adresse des journaux, ou à défaut celle du projet."""
    lien = (build.get("logs") or {}).get("deepLink")
    return lien or (
        f"https://{REGION}.console.aws.amazon.com/codesuite/codebuild/"
        f"projects/{NOM}/history?region={REGION}"
    )


@dataclass
class ChaineCodeBuild:
    """Même surface que la chaîne GitHub, pour que la page ignore laquelle agit."""

    client: Callable[[], Any]
    horloge: Callable[[], float] = time.monotonic
    # De quoi lire l'état de la connexion GitHub. Absent : on ne contrôle pas.
    connexions: Callable[[], Any] | None = None
    besoin_role_github: bool = False
    nom = "CodeBuild"
    _demande: tuple[str, float] | None = field(default=None, init=False)

    def _appeler(self, methode: str, **parametres: Any) -> Any:
        try:
            return getattr(self.client(), methode)(**parametres)
        except ClientError as erreur:
            code = erreur.response["Error"]["Code"]
            if code == "ResourceNotFoundException":
                raise ProjetAbsent(
                    "Le projet CodeBuild n'existe pas encore. Clique sur "
                    "Créer : il sera ajouté au socle."
                ) from None
            raise ErreurCodeBuild(f"AWS a refusé la demande : {erreur}") from None
        except BotoCoreError as erreur:
            raise ErreurCodeBuild(f"AWS ne répond pas : {erreur}") from None

    def _builds(self) -> list[dict[str, Any]]:
        try:
            identifiants = self._appeler(
                "list_builds_for_project", projectName=NOM, sortOrder="DESCENDING"
            )["ids"][:EXECUTIONS_LUES]
        except ProjetAbsent:
            return []  # pas encore de projet, donc aucune exécution
        if not identifiants:
            return []
        return self._appeler("batch_get_builds", ids=identifiants)["builds"]

    @staticmethod
    def _action(build: dict[str, Any]) -> str | None:
        """Le bouton à l'origine de cette exécution, d'après sa variable ACTION."""
        variables = (build.get("environment") or {}).get(
            "environmentVariables"
        ) or []
        valeurs = {v["name"]: v["value"] for v in variables}
        for fichier, action in ACTIONS.items():
            if valeurs.get("ACTION") == action:
                return fichier
        return None

    def _execution(self, build: dict[str, Any]) -> Execution | None:
        fichier = self._action(build)
        if fichier is None:
            return None  # un simple passage de tests, pas un bouton
        statut = build.get("buildStatus", "IN_PROGRESS")
        debut = build.get("startTime") or datetime.now(timezone.utc)
        return Execution(
            numero=int(build.get("buildNumber", 0)),
            fichier=fichier,
            terminee=statut != "IN_PROGRESS",
            reussie=statut == "SUCCEEDED",
            debut=debut,
            fin=build.get("endTime") or debut,
            url=_console(build),
        )

    def derniere(self) -> Execution | None:
        executions = [
            execution
            for build in self._builds()
            if (execution := self._execution(build)) is not None
        ]
        derniere = max(
            executions, key=lambda e: (not e.terminee, e.numero), default=None
        )
        if self._demande and derniere and not derniere.terminee:
            self._demande = None
        return derniere

    def en_attente(self) -> str | None:
        """Le bouton demandé, tant qu'AWS ne montre pas l'exécution."""
        if self._demande and self.horloge() - self._demande[1] > ATTENTE_MAXIMALE:
            self._demande = None
        return self._demande[0] if self._demande else None

    def lancer(self, fichier: str, confirmation: str = "") -> None:
        if fichier == SUPPRIMER and confirmation != CONFIRMATION:
            raise ErreurCodeBuild(
                f"Écris {CONFIRMATION} en majuscules. Rien n'a été supprimé."
            )
        derniere = self.derniere()
        if self.en_attente() or (derniere and not derniere.terminee):
            raise ErreurCodeBuild("Une exécution est déjà en cours. Attends sa fin.")
        if self.connexion_a_autoriser():
            raise ErreurCodeBuild(
                "La connexion de CodeBuild à GitHub attend ton accord : sans "
                "lui, il ne peut pas lire le dépôt. Dans la console AWS : "
                f"CodePipeline → Paramètres → Connexions → {NOM} → « Mettre à "
                "jour la connexion en attente », puis reviens ici.\n\n"
                f"{LIEN_CONNEXIONS}"
            )
        self._appeler(
            "start_build",
            projectName=NOM,
            environmentVariablesOverride=[
                {"name": "ACTION", "value": ACTIONS[fichier], "type": "PLAINTEXT"},
                {
                    "name": "CONFIRMATION",
                    "value": confirmation or "non",
                    "type": "PLAINTEXT",
                },
            ],
        )
        self._demande = (fichier, self.horloge())

    def etapes(self, numero: int) -> list[tuple[str, str]]:
        """Les phases utiles de l'exécution : (état, nom)."""
        for build in self._builds():
            if int(build.get("buildNumber", 0)) != numero:
                continue
            resultat = []
            for phase in build.get("phases", []):
                nom = phase["phaseType"]
                if nom in PHASES_CACHEES:
                    continue
                statut = phase.get("phaseStatus")
                if statut is None:
                    etat = "en_cours"
                elif statut == "SUCCEEDED":
                    etat = "ok"
                else:
                    etat = "echec"
                resultat.append((etat, nom.replace("_", " ").capitalize()))
            return resultat
        return []

    def variables(self) -> set[str]:
        """CodeBuild n'a besoin d'aucune variable : son rôle suffit."""
        return set()

    def gh(self, arguments: list[str]) -> str:  # pragma: no cover - jamais appelé
        raise ErreurCodeBuild("Cette chaîne ne parle pas à GitHub.")

    def connexion_a_autoriser(self) -> bool:
        """Vrai si la connexion GitHub attend encore l'accord, en console.

        Terraform crée cette connexion « en attente » : seul le propriétaire du
        compte GitHub peut l'autoriser, et cela ne s'automatise pas. Tant que
        c'est le cas, CodeBuild ne peut pas lire le dépôt.
        """
        if self.connexions is None:
            return False
        try:
            connexions = self.connexions().list_connections(
                ProviderTypeFilter="GitHub"
            )["Connections"]
        except (ClientError, BotoCoreError):
            return False  # on ne bloque pas sur un contrôle impossible
        return any(
            connexion.get("ConnectionName") == NOM
            and connexion.get("ConnectionStatus") != "AVAILABLE"
            for connexion in connexions
        )
