"""Boutons « Créer » et « Supprimer » : lance GitHub Actions et suit l'avancement.

La page utilise la connexion de l'outil gh, déjà faite sur le poste. Aucun
jeton n'est lu ni écrit ici.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from botocore.exceptions import ClientError

CONFIRMATION = "SUPPRIMER"
CREER = "creer.yml"
SUPPRIMER = "supprimer.yml"
# Noms affichés par GitHub, écrits dans les fichiers de .github/workflows.
NOMS = {
    "1. Créer et tester sur AWS": CREER,
    "2. Supprimer de AWS": SUPPRIMER,
}
# GitHub met quelques secondes à montrer une exécution qu'on vient de demander.
ATTENTE_MAXIMALE = 120

# Ce que la page sait des deux Lambda.
PRETE, INCOMPLETE, ABSENTE, INCONNUE = "prete", "incomplete", "absente", "inconnue"


class ErreurGitHub(Exception):
    """Message lisible à afficher dans la page."""


@dataclass(frozen=True)
class Execution:
    numero: int
    fichier: str
    terminee: bool
    reussie: bool
    debut: datetime
    fin: datetime
    url: str

    def duree(self, maintenant: datetime | None = None) -> str:
        fin = self.fin if self.terminee else maintenant or datetime.now(timezone.utc)
        secondes = max(0, int((fin - self.debut).total_seconds()))
        return f"{secondes // 60} min {secondes % 60:02d} s"


@dataclass(frozen=True)
class Voyant:
    couleur: str  # vert, orange, rouge, gris
    message: str
    utilisable: bool = False  # les onglets Bilans et Questions
    application: bool = True  # faux s'il n'y a plus rien à supprimer


def executer_gh(arguments: list[str]) -> str:
    try:
        resultat = subprocess.run(
            ["gh", *arguments],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=30,
            env={**os.environ, "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"},
        )
    except FileNotFoundError:
        raise ErreurGitHub(
            "L'outil gh n'est pas installé, ou cette fenêtre ne le trouve pas."
        ) from None
    except subprocess.TimeoutExpired:
        raise ErreurGitHub("GitHub ne répond pas. Réessaie dans un moment.") from None
    if resultat.returncode:
        raise ErreurGitHub(_expliquer(resultat.stderr.strip()))
    return resultat.stdout


_depot_retenu: str | None = None


def depot() -> str:
    """Le dépôt qui porte les boutons, au format proprietaire/depot.

    Rien n'est écrit en dur : on prend la variable DEPOT_GITHUB si elle existe,
    sinon le dépôt du dossier courant, tel que l'outil gh le voit. Un clone de
    ce projet fonctionne donc sans retoucher le code.
    """
    global _depot_retenu
    if _depot_retenu is None:
        choisi = os.environ.get("DEPOT_GITHUB", "").strip()
        if not choisi:
            try:
                choisi = json.loads(
                    executer_gh(["repo", "view", "--json", "nameWithOwner"])
                )["nameWithOwner"]
            except ErreurGitHub as erreur:
                # Par exemple un clone sur un partage réseau, que git refuse de
                # lire. On dit quoi faire plutôt que de recopier l'erreur brute.
                raise ErreurGitHub(
                    "Le dépôt de ce dossier n'a pas pu être déterminé. Lance "
                    "la page depuis le clone, ou indique-le toi-même avant de "
                    "la lancer :\n\n"
                    "    $env:DEPOT_GITHUB = 'proprietaire/depot'\n\n"
                    f"Détail : {erreur}"
                ) from None
        _depot_retenu = choisi
    return _depot_retenu


_identite_retenue: str | None = None
PREFIXE_SUB = "repo:"


def identite_depot() -> str:
    """L'identité du dépôt telle qu'AWS la verra dans le jeton de GitHub.

    C'est en général ``proprietaire/depot``. Mais GitHub peut émettre une
    forme « immuable », qui ajoute les numéros du propriétaire et du dépôt :
    ``proprietaire@12345/depot@67890``. Le rôle AWS n'accepte qu'une seule de
    ces deux formes, et un jeton qui porte l'autre est refusé sans explication
    utile. On demande donc à GitHub laquelle il émet, au lieu de le deviner.
    """
    global _identite_retenue
    if _identite_retenue is None:
        choisi = os.environ.get("IDENTITE_DEPOT_GITHUB", "").strip()
        if not choisi:
            choisi = depot()
            try:
                reglage = json.loads(
                    executer_gh(
                        [
                            "api",
                            f"repos/{depot()}/actions/oidc/customization/sub",
                        ]
                    )
                )
            except (ErreurGitHub, ValueError):
                reglage = {}  # réglage indisponible : la forme simple fera foi
            prefixe = str(reglage.get("sub_claim_prefix") or "")
            if reglage.get("use_immutable_subject") and prefixe.startswith(
                PREFIXE_SUB
            ):
                choisi = prefixe[len(PREFIXE_SUB) :]
        _identite_retenue = choisi
    return _identite_retenue


def _expliquer(erreur: str) -> str:
    if "gh auth login" in erreur or "HTTP 401" in erreur:
        return (
            "La connexion à GitHub a expiré. Tape `gh auth login` dans "
            "PowerShell, puis clique sur Actualiser."
        )
    if "could not find any workflows" in erreur or "HTTP 404" in erreur:
        return "GitHub ne trouve pas ce bouton. Le code est-il fusionné dans main ?"
    return f"GitHub a refusé la demande : {erreur[:300]}"


@dataclass
class Deploiement:
    """Une seule instance pour toute la page, même après un rechargement."""

    gh: Callable[[list[str]], str] = executer_gh
    horloge: Callable[[], float] = time.monotonic
    # GitHub a besoin qu'on lui donne le nom du rôle à prendre ; CodeBuild,
    # qui tourne déjà dans le compte, n'a rien à recevoir.
    besoin_role_github: bool = True
    # Demande envoyée que GitHub ne montre pas encore : fichier, dernière
    # exécution connue et heure d'envoi.
    _demande: tuple[str, int, float] | None = field(default=None, init=False)

    def derniere(self) -> Execution | None:
        lignes = json.loads(
            self.gh([
                "run", "list", "--repo", depot(), "--branch", "main",
                "--event", "workflow_dispatch", "--limit", "20", "--json",
                "databaseId,workflowName,status,conclusion,createdAt,updatedAt,url",
            ])
        )
        executions = [
            Execution(
                numero=ligne["databaseId"],
                fichier=NOMS[ligne["workflowName"]],
                terminee=ligne["status"] == "completed",
                reussie=ligne["conclusion"] == "success",
                debut=datetime.fromisoformat(ligne["createdAt"]),
                fin=datetime.fromisoformat(ligne["updatedAt"]),
                url=ligne["url"],
            )
            for ligne in lignes
            if ligne["workflowName"] in NOMS
        ]
        # Une exécution encore en cours passe avant une plus récente terminée.
        derniere = max(
            executions, key=lambda e: (not e.terminee, e.numero), default=None
        )
        if self._demande and derniere and derniere.numero > self._demande[1]:
            self._demande = None
        return derniere

    def en_attente(self) -> str | None:
        """Le bouton demandé, tant que GitHub ne montre pas l'exécution."""
        if self._demande and self.horloge() - self._demande[2] > ATTENTE_MAXIMALE:
            self._demande = None
        return self._demande[0] if self._demande else None

    def lancer(self, fichier: str, confirmation: str = "") -> None:
        if fichier == SUPPRIMER and confirmation != CONFIRMATION:
            raise ErreurGitHub(
                f"Écris {CONFIRMATION} en majuscules. Rien n'a été supprimé."
            )
        # Relu ici : une autre fenêtre a pu lancer une exécution entre-temps.
        derniere = self.derniere()
        if self.en_attente() or (derniere and not derniere.terminee):
            raise ErreurGitHub("Une exécution est déjà en cours. Attends sa fin.")
        if "ROLE_AWS" not in self.variables():
            raise ErreurGitHub(
                "GitHub n'a pas d'accès à AWS : la variable ROLE_AWS manque. "
                "Elle est posée à la création du socle, par le bouton Créer."
            )
        commande = ["workflow", "run", fichier, "--repo", depot(), "--ref", "main"]
        if fichier == SUPPRIMER:
            commande += ["--raw-field", f"confirmation={confirmation}"]
        self.gh(commande)
        self._demande = (
            fichier, derniere.numero if derniere else 0, self.horloge()
        )

    def variables(self) -> set[str]:
        return {
            v["name"]
            for v in json.loads(
                self.gh(["variable", "list", "--repo", depot(), "--json", "name"])
            )
        }

    def etapes(self, numero: int) -> list[tuple[str, str]]:
        """Les étapes utiles de l'exécution : (état, nom)."""
        taches = json.loads(
            self.gh(
                ["run", "view", str(numero), "--repo", depot(), "--json", "jobs"]
            )
        )["jobs"]
        resultat = []
        for tache in taches:
            for etape in tache.get("steps", []):
                nom = etape["name"]
                if nom.startswith(("Set up", "Post ", "Complete", "Run actions/")):
                    continue
                if etape["status"] == "completed":
                    etat = (
                        "ok" if etape["conclusion"] in ("success", "skipped")
                        else "echec"
                    )
                else:
                    etat = "en_cours" if etape["status"] == "in_progress" else "a_venir"
                resultat.append((etat, nom))
        return resultat


def etat_aws(client: Any, fonctions: list[str]) -> str:
    """Regarde si les Lambda existent et répondent aux appels."""
    etats = []
    for fonction in fonctions:
        try:
            c = client.get_function_configuration(FunctionName=fonction)
        except ClientError as erreur:
            if erreur.response["Error"]["Code"] != "ResourceNotFoundException":
                raise
            etats.append(ABSENTE)
        else:
            prete = (
                c.get("State") not in ("Pending", "Failed")
                and c.get("LastUpdateStatus", "Successful") == "Successful"
            )
            etats.append(PRETE if prete else INCOMPLETE)
    return etats[0] if len(set(etats)) == 1 else INCOMPLETE


def voyant_pendant_la_creation(aws: str) -> Voyant | None:
    """Pendant une création, l'application peut déjà répondre.

    Terraform a fini d'appliquer longtemps avant la fin de la vérification :
    mesuré sur un vrai compte, l'application répondait au bout de 3 min 30
    pour 9 min au total, le reste étant l'attente d'Athena et de la fonction
    d'intégration. Garder les onglets fermés pendant ces minutes-là revient
    à cacher une démo qui marche déjà. On distingue donc deux états : **en
    ligne**, et **vérifiée**. Le signal est l'état d'AWS lui-même, jamais
    les étapes d'une chaîne : les deux se comportent ainsi à l'identique.
    """
    if aws != PRETE:
        return None
    return Voyant(
        "bleu",
        "Application en ligne : les bilans et les questions sont déjà "
        "consultables. La vérification se poursuit — tant qu'elle n'a pas "
        "rendu son verdict, rien ne garantit encore que les chiffres "
        "affichés soient exacts.",
        utilisable=True,
    )


def choisir_voyant(derniere: Execution | None, aws: str) -> Voyant:
    """Le voyant quand aucune exécution n'est en cours."""
    en_place = aws == PRETE
    if derniere and not derniere.reussie:
        action = "création" if derniere.fichier == CREER else "suppression"
        return Voyant(
            "rouge",
            f"La dernière {action} n'a pas réussi. Des ressources peuvent "
            "rester sur AWS : ouvre le détail, puis relance ou supprime.",
            utilisable=en_place,
        )
    if aws == INCONNUE:
        return Voyant("gris", "État inconnu : AWS n'a pas pu être lu.")
    if aws == INCOMPLETE:
        return Voyant("rouge", "L'application est incomplète sur AWS.")
    if en_place:
        if derniere and derniere.fichier == CREER:
            return Voyant(
                "vert",
                "Infrastructure prête et vérification réussie : les chiffres "
                "affichés ont été comparés à l'oracle indépendant.",
                utilisable=True,
            )
        return Voyant(
            "gris",
            "L'application est en place, mais ce bouton ne l'a pas encore testée.",
            utilisable=True,
        )
    if derniere and derniere.fichier == SUPPRIMER:
        return Voyant(
            "gris",
            "Tout est effacé : application et données.",
            application=False,
        )
    if derniere:
        return Voyant("rouge", "L'application a disparu depuis la dernière création.")
    return Voyant("gris", "L'application n'est pas sur AWS.", application=False)
