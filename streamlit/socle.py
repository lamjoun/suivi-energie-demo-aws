"""Le socle, créé et supprimé depuis le poste avec Terraform.

GitHub reçoit son accès à AWS par le socle : il ne peut donc ni le créer, ni le
supprimer. La page le fait ici, avec la connexion « aws login » du poste.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from deploiement import (
    ABSENTE,
    CREER,
    SUPPRIMER,
    Deploiement,
    ErreurGitHub,
    depot,
    etat_aws,
    identite_depot,
)

NOM = "suivi-energie-demo"
RACINE = Path(__file__).resolve().parents[1]
DOSSIER = RACINE / "infra" / "bootstrap"
# Hors du dépôt : cet état ne doit jamais être publié.
ETAT = Path(
    os.environ.get("ETAT_SOCLE")
    or RACINE.parent / "etat-terraform" / "bootstrap.tfstate"
)
# Le socle minimal : il suffit pour déployer avec GitHub Actions, et ne demande
# aucune manipulation dans la console AWS.
RESSOURCES = (
    "aws_budgets_budget.alerte",
    "aws_s3_bucket.etat",
    "aws_s3_bucket_versioning.etat",
    "aws_s3_bucket_public_access_block.etat",
    "aws_ecr_repository.images",
    "aws_ecr_lifecycle_policy.images",
    "aws_iam_openid_connect_provider.github",
    "aws_iam_policy.limite",
    "aws_iam_role.chaines",
    "aws_iam_role_policy.chaines",
)
# En plus, quand on veut aussi pouvoir déployer avec CodeBuild. La connexion
# naît « en attente » : elle s'autorise une seule fois dans la console AWS.
RESSOURCES_CODEBUILD = (
    "aws_codeconnections_connection.github",
    "aws_cloudwatch_log_group.codebuild",
    "aws_codebuild_project.demo",
)
ALERTE = f"{NOM}-alerte"


def ressources(avec_codebuild: bool) -> tuple[str, ...]:
    """Ce que le socle doit contenir, selon la chaîne souhaitée."""
    return RESSOURCES + (RESSOURCES_CODEBUILD if avec_codebuild else ())


def codebuild_dans_le_socle(chemin: Path = ETAT) -> bool:
    """Vrai si le socle déjà créé contient la chaîne CodeBuild."""
    presentes = lire_etat(chemin)
    return all(adresse in presentes for adresse in RESSOURCES_CODEBUILD)

# PERDU : le socle est sur AWS, mais son état n'est pas sur ce poste.
PRESENT, PARTIEL, ABSENT, PERDU = "present", "partiel", "absent", "perdu"

# Titre de l'opération en cours. Nommé ici parce que la page s'en sert pour
# savoir qu'une création est en route, et donc que l'application peut être
# en ligne avant la fin de sa vérification.
TITRE_CREATION = "Préparation de la création"

LIMITE_SUPPRESSION = 40 * 60


# Une connexion perdue en route : on attend « aws login », puis on reprend.
ATTENTE_CONNEXION = 30 * 60
REPRISES_MAXIMALES = 5
MARGE_CONNEXION = 4 * 60
COUPURE_TERRAFORM = re.compile(
    r"ExpiredToken|InvalidClientTokenId|UnrecognizedClient|RequestExpired"
    r"|security token included in the request|No valid credential"
    r"|no such host|dial tcp|connection reset|TLS handshake timeout",
    re.IGNORECASE,
)
CODES_COUPURE = {
    "ExpiredToken",
    "ExpiredTokenException",
    "InvalidClientTokenId",
    "RequestExpired",
    "UnrecognizedClientException",
}


class ErreurSocle(Exception):
    """Message lisible à afficher dans la page."""


class ConnexionPerdue(Exception):
    """AWS ne répond plus : connexion expirée ou réseau coupé."""


def _est_coupure(erreur: Exception) -> bool:
    if isinstance(erreur, ClientError):
        return erreur.response["Error"]["Code"] in CODES_COUPURE
    # Les autres erreurs du kit AWS viennent du réseau ou de la connexion.
    return isinstance(erreur, (ConnexionPerdue, BotoCoreError))


def lire_etat(chemin: Path) -> dict[str, list[dict[str, Any]]]:
    """Ce que Terraform a créé : adresse, puis attributs de chaque élément.

    La lecture est réessayée brièvement : Terraform ne modifie pas ce fichier,
    il le **remplace**, et pendant cet instant il est illisible — surtout sur
    un partage réseau. Vu en vrai, la page s'est arrêtée sur une trace brute
    pendant une suppression, alors qu'il suffisait d'attendre un battement.
    """
    for attente in (0.3, 0.6, 0):
        try:
            contenu = json.loads(chemin.read_text(encoding="utf-8"))
            break
        except FileNotFoundError:
            return {}
        except PermissionError:
            if not attente:
                raise ErreurSocle(
                    "L'état du socle n'est pas lisible pour le moment : il est "
                    "sans doute en cours d'écriture. Clique sur Actualiser."
                ) from None
            time.sleep(attente)
        except ValueError:
            raise ErreurSocle(f"L'état du socle est illisible : {chemin}") from None
    return {
        f"{r['type']}.{r['name']}": [i["attributes"] for i in r["instances"]]
        for r in contenu.get("resources", [])
        if r["mode"] == "managed" and r["instances"]
    }


def recuperer_etat(chemin: Path, dossier: Path = DOSSIER) -> None:
    """Reprend l'état de secours que Terraform écrit s'il n'a pas pu enregistrer."""
    secours = dossier / "errored.tfstate"
    if not secours.exists():
        return
    try:
        nouveau = json.loads(secours.read_text(encoding="utf-8"))
        ancien = (
            json.loads(chemin.read_text(encoding="utf-8"))
            if chemin.exists()
            else {"lineage": nouveau["lineage"], "serial": -1}
        )
        valable = (
            nouveau["lineage"] == ancien["lineage"]
            and nouveau["serial"] >= ancien["serial"]
        )
    except (ValueError, KeyError):
        valable = False
    if not valable:
        raise ErreurSocle(
            f"Terraform a laissé un état de secours qui ne correspond pas : "
            f"{secours}. Rien n'a été fait : demande un contrôle."
        )
    chemin.parent.mkdir(parents=True, exist_ok=True)
    if chemin.exists():
        shutil.copy2(chemin, chemin.with_name("avant-reprise.tfstate"))
    shutil.copy2(secours, chemin)
    secours.replace(chemin.with_name("secours-repris.tfstate"))


def _bucket_etat(compte: str) -> str:
    return f"{NOM}-etat-{compte}"


def _bucket_existe(s3: Any, bucket: str) -> bool:
    try:
        s3.head_bucket(Bucket=bucket)
    except ClientError as erreur:
        if erreur.response["Error"]["Code"] in ("404", "NoSuchBucket"):
            return False
        raise
    return True


def etat_socle(session: Any, chemin: Path = ETAT) -> str:
    compte = session.client("sts").get_caller_identity()["Account"]
    ressources = lire_etat(chemin)
    existe = _bucket_existe(session.client("s3"), _bucket_etat(compte))
    if not ressources:
        return PERDU if existe else ABSENT
    buckets = ressources.get("aws_s3_bucket.etat")
    if buckets and buckets[0]["bucket"] != _bucket_etat(compte):
        raise ErreurSocle(
            "L'état du socle vient d'un autre compte AWS que celui connecté."
        )
    complet = existe and all(adresse in ressources for adresse in RESSOURCES)
    return PRESENT if complet else PARTIEL


def email_connu(chemin: Path = ETAT) -> str:
    """L'adresse déjà choisie : dans la fenêtre PowerShell, ou dans l'état."""
    if adresse := os.environ.get("TF_VAR_email_alerte"):
        return adresse
    for budget in lire_etat(chemin).get("aws_budgets_budget.alerte", []):
        for notification in budget.get("notification") or []:
            for adresse in notification.get("subscriber_email_addresses") or []:
                return adresse
    return ""


class Terraform:
    """Lance Terraform dans le dossier du socle, sans rien demander."""

    def __init__(
        self,
        session: Any,
        email: str,
        chemin: Path = ETAT,
        avec_codebuild: bool = False,
    ):
        self.session = session
        self.email = email
        self.chemin = chemin
        self.avec_codebuild = avec_codebuild

    def _environnement(self) -> dict[str, str]:
        """Ce que Terraform reçoit : l'accès AWS, et les valeurs des variables."""
        # Accès temporaire transmis en mémoire : Terraform n'a pas à réécrire le
        # fichier de connexion que cette page utilise en même temps.
        identite = self.session.get_credentials()
        acces = identite.get_frozen_credentials()
        # Mieux vaut attendre une connexion neuve que d'être coupé au milieu.
        bientot = getattr(identite, "refresh_needed", None)
        if bientot and bientot(MARGE_CONNEXION):
            raise ConnexionPerdue("La connexion expire dans quelques minutes.")
        return {
            **os.environ,
            "AWS_ACCESS_KEY_ID": acces.access_key,
            "AWS_SECRET_ACCESS_KEY": acces.secret_key,
            "AWS_SESSION_TOKEN": acces.token or "",
            "AWS_REGION": "eu-west-3",
            "TF_VAR_email_alerte": self.email,
            # Le dépôt n'est jamais écrit en dur : le socle autorise celui-ci.
            "TF_VAR_depot_github": depot(),
            # Et sous la forme exacte que GitHub met dans son jeton.
            "TF_VAR_identite_depot_github": identite_depot(),
            "TF_VAR_avec_codebuild": "true" if self.avec_codebuild else "false",
            "TF_IN_AUTOMATION": "1",
            "TF_INPUT": "0",
        }
    def _lancer(self, *arguments: str) -> str:
        environnement = self._environnement()
        environnement.pop("AWS_PROFILE", None)
        try:
            resultat = subprocess.run(
                ["terraform", f"-chdir={DOSSIER}", *arguments],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                stdin=subprocess.DEVNULL,
                env=environnement,
            )
        except FileNotFoundError:
            raise ErreurSocle(
                "Terraform n'est pas installé, ou cette fenêtre ne le trouve pas."
            ) from None
        if resultat.returncode:
            erreur = resultat.stderr
            if COUPURE_TERRAFORM.search(erreur):
                raise ConnexionPerdue(erreur[-300:])
            if "state lock" in erreur:
                raise ErreurSocle(
                    "Une autre commande Terraform utilise déjà l'état du socle. "
                    "Attends sa fin, puis recommence."
                )
            if re.search(r"already ?(exists|owned)|DuplicateRecord", erreur, re.I):
                raise ErreurSocle(
                    "Une ressource du socle existe déjà sur AWS, mais Terraform "
                    "ne la connaît pas. Rien n'est créé en double. Il faut la "
                    f"rattacher avec « terraform import » : {erreur[-600:]}"
                )
            raise ErreurSocle(f"Terraform s'est arrêté : {erreur[-900:]}")
        return resultat.stdout

    def _appliquer(
        self, options: list[str], controler: Callable[[list[dict]], bool]
    ) -> None:
        """Prépare un plan, le contrôle, puis applique exactement ce plan."""
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        self._lancer("init", "-no-color", "-lockfile=readonly")
        with tempfile.TemporaryDirectory() as dossier:
            plan = str(Path(dossier) / "socle.tfplan")
            etat = f"-state={self.chemin}"
            attente = "-lock-timeout=30s"
            self._lancer(
                "plan", "-no-color", attente, etat, f"-out={plan}", *options
            )
            changements = json.loads(self._lancer("show", "-json", plan)).get(
                "resource_changes", []
            )
            if controler(changements):
                self._lancer("apply", "-no-color", attente, etat, plan)

    def creer(self) -> None:
        def controler(changements: list[dict]) -> bool:
            for c in changements:
                # « tainted » : création coupée au milieu, à refaire.
                if "delete" in c["change"]["actions"] and (
                    c.get("action_reason") != "replace_because_tainted"
                ):
                    raise ErreurSocle(
                        "Terraform veut supprimer une partie du socle. Rien n'a "
                        "été fait : demande un contrôle."
                    )
            return any(c["change"]["actions"] != ["no-op"] for c in changements)

        self._appliquer(
            [f"-target={r}" for r in ressources(self.avec_codebuild)], controler
        )

    def supprimer(self) -> None:
        def controler(changements: list[dict]) -> bool:
            for c in changements:
                avant = c["change"].get("before") or {}
                if c["type"] == "aws_budgets_budget" and avant.get("name") != ALERTE:
                    raise ErreurSocle(
                        "Terraform veut supprimer un budget étranger à la démo. "
                        "Rien n'a été fait."
                    )
            return any("delete" in c["change"]["actions"] for c in changements)

        self._appliquer(["-destroy"], controler)
        if lire_etat(self.chemin):
            raise ErreurSocle("Le socle n'est pas entièrement supprimé.")

    def role_github(self) -> str:
        return self._lancer(
            "output", "-raw", f"-state={self.chemin}", "role_github"
        ).strip()


def demo_vide(session: Any, fonctions: list[str]) -> bool:
    """Vrai si l'application n'a plus rien sur AWS, d'après son propre état."""
    if etat_aws(session.client("lambda"), fonctions) != ABSENTE:
        return False
    compte = session.client("sts").get_caller_identity()["Account"]
    try:
        objet = session.client("s3").get_object(
            Bucket=_bucket_etat(compte), Key="demo/terraform.tfstate"
        )
    except ClientError as erreur:
        if erreur.response["Error"]["Code"] in ("NoSuchKey", "NoSuchBucket"):
            return True
        raise
    return not json.loads(objet["Body"].read()).get("resources")


class Operation:
    """Une suite d'étapes menée en arrière-plan, qui survit à un rechargement."""

    def __init__(
        self,
        deploiement: Deploiement,
        nouvelle_session: Callable[[], Any],
        fonctions: list[str],
        chemin: Path = ETAT,
        dormir: Callable[[float], None] = time.sleep,
    ):
        self.deploiement = deploiement
        self.nouvelle_session = nouvelle_session
        self.fonctions = fonctions
        self.chemin = chemin
        self.dormir = dormir
        self.titre = ""
        self.etapes: list[list[str]] = []  # [état, nom]
        self.erreur: str | None = None
        self.pause: str | None = None  # ce qu'il faut faire pour continuer
        self.finies = 0  # change à chaque fin : la page relit alors tout
        self._fil: threading.Thread | None = None
        self._verrou = threading.Lock()

    def en_cours(self) -> bool:
        return bool(self._fil and self._fil.is_alive())

    def attendre(self) -> None:
        if self._fil:
            self._fil.join()

    @property
    def _trace(self) -> Path:
        return self.chemin.with_name("operation-en-cours.json")

    def _noter_le_debut(self) -> None:
        """Laisse une trace sur le disque, au cas où la page serait fermée."""
        self._trace.parent.mkdir(parents=True, exist_ok=True)
        self._trace.write_text(json.dumps({"titre": self.titre}), encoding="utf-8")

    def interrompue(self) -> str | None:
        """Le titre d'une opération commencée et jamais finie."""
        if self.en_cours():
            return None
        try:
            return json.loads(self._trace.read_text(encoding="utf-8"))["titre"]
        except (OSError, ValueError, KeyError):
            return None

    def _avec_aws(self, fonction: Callable[[Any], Any], patienter: bool = True) -> Any:
        """Exécute, et reprend après une coupure de la connexion AWS.

        Chaque reprise relit AWS et l'état : rien n'est refait en double.
        """
        for _ in range(REPRISES_MAXIMALES):
            try:
                session = self.nouvelle_session()
                session.client("sts").get_caller_identity()
                return fonction(session)
            except (ConnexionPerdue, BotoCoreError, ClientError) as erreur:
                if not patienter or not _est_coupure(erreur):
                    raise
            self._attendre_connexion()
        raise ErreurSocle(
            "La connexion AWS se coupe sans arrêt. Ce qui est fait est gardé : "
            "recommence plus tard, la suite reprendra."
        )

    def _attendre_connexion(self) -> None:
        self.pause = (
            "En pause : la connexion AWS est coupée. Tape `aws login` dans une "
            "autre fenêtre PowerShell. La suite reprendra toute seule."
        )
        try:
            for _ in range(ATTENTE_CONNEXION // 10):
                self.dormir(10)
                try:
                    self.nouvelle_session().client("sts").get_caller_identity()
                    return
                except (BotoCoreError, ClientError) as erreur:
                    if not _est_coupure(erreur):
                        raise
        finally:
            self.pause = None
        raise ErreurSocle(
            "La connexion AWS n'est pas revenue. Ce qui est fait est gardé : "
            "tape `aws login`, puis recommence, la suite reprendra."
        )

    def _demarrer(self, titre: str, travail: Callable[[], None]) -> None:
        def executer() -> None:
            try:
                recuperer_etat(self.chemin)
                travail()
                self._trace.unlink(missing_ok=True)
            except (ErreurSocle, ErreurGitHub) as erreur:
                self.erreur = str(erreur)
            except (ConnexionPerdue, BotoCoreError, ClientError) as erreur:
                self.erreur = (
                    "Appel AWS impossible. Si ta connexion a expiré, tape "
                    f"`aws login`, puis recommence. ({erreur})"
                )
            except Exception as erreur:  # une panne doit rester visible
                self.erreur = f"Erreur inattendue : {type(erreur).__name__} {erreur}"
            if self.etapes:
                self.etapes[-1][0] = "echec" if self.erreur else "ok"
            self.finies += 1

        with self._verrou:
            if self.en_cours():
                raise ErreurSocle("Une opération est déjà en cours. Attends sa fin.")
            self.titre, self.etapes, self.erreur = titre, [], None
            self._fil = threading.Thread(target=executer, daemon=True)
            self._fil.start()

    def _etape(self, nom: str) -> None:
        if self.etapes:
            self.etapes[-1][0] = "ok"
        self.etapes.append(["en_cours", nom])

    def creer(self, email: str, avec_codebuild: bool = False) -> None:
        """Crée le socle s'il manque, puis lance la chaîne de déploiement."""

        def travail() -> None:
            self._etape("Vérifier le socle")
            # La connexion est contrôlée avant de commencer quoi que ce soit.
            etat = self._avec_aws(
                lambda s: etat_socle(s, self.chemin), patienter=False
            )
            # Le socle est réappliqué à chaque fois, même complet : c'est sans
            # effet s'il est déjà conforme, et c'est le seul moyen de rattraper
            # un réglage qui a changé depuis — par exemple la forme de
            # l'identité que GitHub met dans son jeton.
            if etat != PERDU:
                # Un socle déjà là garde l'adresse qu'il connaît : la page ne
                # la redemande pas à chaque création.
                adresse = email.strip() or email_connu(self.chemin)
                if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", adresse):
                    raise ErreurSocle(
                        "Le socle est à créer : écris l'adresse e-mail qui "
                        "recevra l'alerte de budget."
                    )
                self._noter_le_debut()
                self._etape(
                    "Vérifier et mettre à jour le socle"
                    if etat == PRESENT
                    else "Créer le socle depuis ce PC"
                )
                self._avec_aws(
                    lambda s: Terraform(
                        s, adresse, self.chemin, avec_codebuild
                    ).creer()
                )
            # CodeBuild tourne déjà dans le compte : il n'a aucun nom de rôle
            # à recevoir, et cette chaîne ne parle même pas à GitHub.
            if (
                self.deploiement.besoin_role_github
                and etat != PERDU
                and (
                    etat != PRESENT
                    or "ROLE_AWS" not in self.deploiement.variables()
                )
            ):
                self._etape("Donner à GitHub le nom de son rôle")
                role = self._avec_aws(
                    lambda s: Terraform(s, email, self.chemin).role_github()
                )
                self.deploiement.gh(
                    ["variable", "set", "ROLE_AWS", "--repo", depot(),
                     "--body", role]
                )
            self._etape("Lancer la création")
            self.deploiement.lancer(CREER)

        self._demarrer(TITRE_CREATION, travail)

    def supprimer(self, confirmation: str) -> None:
        """Supprime l'application avec GitHub, puis le socle depuis ce poste."""

        def travail() -> None:
            self._etape("Vérifier ce qui reste sur AWS")
            etat, vide = self._avec_aws(
                lambda s: (
                    etat_socle(s, self.chemin),
                    demo_vide(s, self.fonctions),
                ),
                patienter=False,
            )
            if etat == PERDU:
                raise ErreurSocle(
                    f"L'état du socle n'est pas sur ce PC ({self.chemin}). "
                    "Rien n'a été supprimé."
                )
            self._noter_le_debut()
            if not vide:
                self._etape("Supprimer l'application avec GitHub")
                self._supprimer_application(confirmation)
                self._etape("Vérifier que l'application est effacée")
                if not self._avec_aws(lambda s: demo_vide(s, self.fonctions)):
                    raise ErreurSocle(
                        "Il reste une partie de l'application. Le socle est gardé."
                    )
            if etat != ABSENT:
                self._etape("Supprimer le socle depuis ce PC")
                # Terraform demande une adresse, même pour supprimer.
                self._avec_aws(
                    lambda s: Terraform(
                        s, "inutile@example.com", self.chemin
                    ).supprimer()
                )
            self._etape("Retirer le rôle de GitHub")
            if "ROLE_AWS" in self.deploiement.variables():
                self.deploiement.gh(
                    ["variable", "delete", "ROLE_AWS", "--repo", depot()]
                )

        self._demarrer("Suppression de l'application et du socle", travail)

    def _supprimer_application(self, confirmation: str) -> None:
        avant = self.deploiement.derniere()
        self.deploiement.lancer(SUPPRIMER, confirmation)
        for _ in range(LIMITE_SUPPRESSION // 10):
            self.dormir(10)
            try:
                derniere = self.deploiement.derniere()
            except ErreurGitHub:
                continue  # une coupure passagère ne doit pas tout arrêter
            if derniere and derniere.numero > (avant.numero if avant else 0):
                if not derniere.terminee:
                    continue
                if derniere.fichier == SUPPRIMER and derniere.reussie:
                    return
                break
            if not self.deploiement.en_attente():
                break
        raise ErreurSocle(
            "GitHub n'a pas supprimé l'application. Le socle est gardé : ouvre "
            "le détail sur GitHub."
        )
