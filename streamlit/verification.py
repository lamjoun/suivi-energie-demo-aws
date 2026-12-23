"""Contrôle qu'il ne reste vraiment rien de la démo sur AWS.

Terraform dit ce qu'il a détruit ; ce module, lui, interroge AWS service par
service. C'est la différence entre « je crois avoir tout supprimé » et « j'ai
vérifié ». Une ressource créée à la main, ou laissée par une destruction
interrompue, apparaît ici.

Tout est en lecture seule : ce module ne supprime jamais rien.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

NOM = "suivi-energie-demo"
BASE_GLUE = NOM.replace("-", "_")
FONCTIONS = ("integration", "api")
# Absences normales : la ressource n'existe pas, chaque service le dit à sa façon.
ABSENCES = {
    "404",
    "AccessDeniedException",
    "EntityNotFoundException",
    "InvalidRequestException",
    "NoSuchBucket",
    "NoSuchEntity",
    "ResourceNotFoundException",
    "ConnectionNotFoundException",
}


@dataclass(frozen=True)
class Controle:
    """Le résultat d'un contrôle : ce qu'on a cherché, et ce qu'on a trouvé."""

    service: str
    restes: tuple[str, ...]
    erreur: str | None = None

    @property
    def propre(self) -> bool:
        return not self.restes and self.erreur is None


def _absent(erreur: Exception) -> bool:
    return (
        isinstance(erreur, ClientError)
        and erreur.response["Error"]["Code"] in ABSENCES
    )


def _chercher(service: str, trouver: Callable[[], list[str]]) -> Controle:
    """Exécute un contrôle et transforme toute panne en résultat lisible."""
    try:
        return Controle(service, tuple(trouver()))
    except ClientError as erreur:
        if _absent(erreur):
            return Controle(service, ())
        return Controle(service, (), f"non vérifié : {erreur}")
    except BotoCoreError as erreur:
        return Controle(service, (), f"non vérifié : {erreur}")


def _lambdas(session: Any) -> list[str]:
    client = session.client("lambda")
    restes = []
    for suffixe in FONCTIONS:
        nom = f"{NOM}-{suffixe}"
        try:
            client.get_function_configuration(FunctionName=nom)
        except ClientError as erreur:
            if not _absent(erreur):
                raise
            continue
        restes.append(nom)
    return restes


def _buckets(session: Any, compte: str) -> list[str]:
    client = session.client("s3")
    restes = []
    for usage in ("donnees", "etat"):
        bucket = f"{NOM}-{usage}-{compte}"
        try:
            client.head_bucket(Bucket=bucket)
        except ClientError as erreur:
            if not _absent(erreur):
                raise
            continue
        restes.append(bucket)
    return restes


def _images(session: Any) -> list[str]:
    try:
        session.client("ecr").describe_repositories(repositoryNames=[NOM])
    except ClientError as erreur:
        if erreur.response["Error"]["Code"] == "RepositoryNotFoundException":
            return []
        raise
    return [NOM]


def _tables(session: Any) -> list[str]:
    session.client("glue").get_database(Name=BASE_GLUE)
    return [BASE_GLUE]


def _athena(session: Any) -> list[str]:
    session.client("athena").get_work_group(WorkGroup=NOM)
    return [NOM]


def _journaux(session: Any) -> list[str]:
    groupes = session.client("logs").describe_log_groups(
        logGroupNamePrefix="/aws/"
    )["logGroups"]
    return [
        groupe["logGroupName"]
        for groupe in groupes
        if groupe["logGroupName"].endswith(NOM)
        or groupe["logGroupName"].startswith(f"/aws/lambda/{NOM}-")
    ]


def _droits(session: Any) -> list[str]:
    iam = session.client("iam")
    restes = []
    for suffixe in ("github", "codebuild", *FONCTIONS):
        try:
            iam.get_role(RoleName=f"{NOM}-{suffixe}")
        except ClientError as erreur:
            if not _absent(erreur):
                raise
            continue
        restes.append(f"rôle {NOM}-{suffixe}")
    for fournisseur in iam.list_open_id_connect_providers()[
        "OpenIDConnectProviderList"
    ]:
        if "token.actions.githubusercontent.com" in fournisseur["Arn"]:
            restes.append("fournisseur d'identité GitHub")
    for politique in iam.list_policies(Scope="Local")["Policies"]:
        if politique["PolicyName"] == f"{NOM}-limite":
            restes.append(f"politique {NOM}-limite")
    return restes


def _budget(session: Any, compte: str) -> list[str]:
    budgets = session.client("budgets").describe_budgets(AccountId=compte)[
        "Budgets"
    ]
    return [
        budget["BudgetName"]
        for budget in budgets
        if budget["BudgetName"] == f"{NOM}-alerte"
    ]


def _codebuild(session: Any) -> list[str]:
    restes = []
    if session.client("codebuild").batch_get_projects(names=[NOM])["projects"]:
        restes.append(f"projet {NOM}")
    connexions = session.client("codeconnections").list_connections(
        ProviderTypeFilter="GitHub"
    )["Connections"]
    # Tout ce qui porte le nom du projet, pas seulement le nom exact : une
    # connexion créée à la main — « suivi-energie-demo-aws » par exemple —
    # échappe à Terraform, donc à la destruction, et resterait invisible.
    restes += [
        f"connexion {connexion['ConnectionName']}"
        for connexion in connexions
        if str(connexion.get("ConnectionName", "")).startswith(NOM)
    ]
    return restes


def controler(session: Any) -> list[Controle]:
    """Passe en revue tout ce que la démo a pu créer, dans l'ordre du socle."""
    compte = session.client("sts").get_caller_identity()["Account"]
    return [
        _chercher("Fonctions Lambda", lambda: _lambdas(session)),
        _chercher("Buckets S3", lambda: _buckets(session, compte)),
        _chercher("Images ECR", lambda: _images(session)),
        _chercher("Base et tables Glue", lambda: _tables(session)),
        _chercher("Groupe de travail Athena", lambda: _athena(session)),
        _chercher("Journaux CloudWatch", lambda: _journaux(session)),
        _chercher("Rôles et droits IAM", lambda: _droits(session)),
        _chercher("Alerte de budget", lambda: _budget(session, compte)),
        _chercher("Chaîne CodeBuild", lambda: _codebuild(session)),
    ]


def resume(controles: list[Controle], region: str = "") -> str:
    """Une phrase, lisible sans rien connaître d'AWS.

    La région est nommée quand on la connaît : ce contrôle n'interroge que
    celle du projet, et une ressource créée à la main ailleurs lui échappe.
    """
    restes = sum(len(controle.restes) for controle in controles)
    incertains = [c.service for c in controles if c.erreur]
    ou = f" dans {region}" if region else ""
    if restes:
        return f"{restes} ressource(s) restent sur AWS{ou} : rien n'est terminé."
    if incertains:
        return (
            f"Aucun reste trouvé{ou}, mais "
            f"{len(incertains)} contrôle(s) n'ont pas pu aboutir : "
            + ", ".join(incertains)
        )
    return f"Plus rien de la démo{ou} : tout a bien été supprimé."
