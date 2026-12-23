"""La seconde chaîne (CodeBuild) et le contrôle « il ne reste rien »."""

from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import asdict
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("boto3", reason="dépendances AWS non installées")
from botocore.exceptions import ClientError

from tests.aws.faux_aws import RACINE

DOSSIER = RACINE / "streamlit"
DEBUT = datetime(2025, 4, 1, 8, 0, tzinfo=timezone.utc)
CREER, SUPPRIMER = "creer.yml", "supprimer.yml"


@pytest.fixture
def modules(monkeypatch):
    """Les modules de la page s'importent depuis streamlit/."""
    monkeypatch.setenv("DEPOT_GITHUB", "proprietaire/demo")
    monkeypatch.syspath_prepend(str(DOSSIER))
    yield
    for module in ("client", "deploiement", "socle", "codebuild", "verification"):
        sys.modules.pop(module, None)


class FauxCodeBuild:
    """Le strict nécessaire de l'API CodeBuild, en mémoire."""

    def __init__(self) -> None:
        self.builds: list[dict] = []
        self.demarrages: list[list[dict]] = []
        self.projet_absent = False

    def _controler(self) -> None:
        if self.projet_absent:
            raise ClientError(
                {"Error": {"Code": "ResourceNotFoundException", "Message": ""}},
                "ListBuildsForProject",
            )

    def ajouter(self, action: str, statut: str, numero: int | None = None) -> dict:
        build = {
            "buildNumber": numero if numero is not None else len(self.builds) + 1,
            "buildStatus": statut,
            "startTime": DEBUT,
            "endTime": DEBUT + timedelta(seconds=245),
            "environment": {
                "environmentVariables": [{"name": "ACTION", "value": action}]
            },
            "logs": {"deepLink": "https://journaux.example/1"},
            "phases": [
                {"phaseType": "SUBMITTED", "phaseStatus": "SUCCEEDED"},
                {"phaseType": "INSTALL", "phaseStatus": "SUCCEEDED"},
                {"phaseType": "BUILD", "phaseStatus": None},
            ],
        }
        self.builds.insert(0, build)
        return build

    def list_builds_for_project(self, projectName, sortOrder):
        self._controler()
        assert (projectName, sortOrder) == ("suivi-energie-demo", "DESCENDING")
        return {"ids": [f"id-{b['buildNumber']}" for b in self.builds]}

    def batch_get_builds(self, ids):
        self._controler()
        return {"builds": [b for b in self.builds if f"id-{b['buildNumber']}" in ids]}

    def start_build(self, projectName, environmentVariablesOverride):
        self._controler()
        self.demarrages.append(environmentVariablesOverride)
        valeurs = {v["name"]: v["value"] for v in environmentVariablesOverride}
        self.ajouter(valeurs["ACTION"], "IN_PROGRESS")


@pytest.fixture
def chaine(modules):
    from codebuild import ChaineCodeBuild

    faux = FauxCodeBuild()
    return ChaineCodeBuild(lambda: faux), faux


def test_codebuild_lance_la_meme_action_que_github(chaine) -> None:
    chaine, faux = chaine
    chaine.lancer(CREER)
    assert faux.demarrages == [[
        {"name": "ACTION", "value": "creer", "type": "PLAINTEXT"},
        {"name": "CONFIRMATION", "value": "non", "type": "PLAINTEXT"},
    ]]
    # Tant qu'AWS ne montre rien, la demande reste connue de la page.
    assert chaine.en_attente() == CREER


def test_codebuild_refuse_une_suppression_sans_confirmation(chaine) -> None:
    from codebuild import ErreurCodeBuild

    chaine, faux = chaine
    with pytest.raises(ErreurCodeBuild, match="majuscules"):
        chaine.lancer(SUPPRIMER, "supprimer")
    assert faux.demarrages == []
    chaine.lancer(SUPPRIMER, "SUPPRIMER")
    valeurs = {v["name"]: v["value"] for v in faux.demarrages[0]}
    assert valeurs == {"ACTION": "supprimer", "CONFIRMATION": "SUPPRIMER"}


def test_codebuild_refuse_deux_executions_en_meme_temps(chaine) -> None:
    from codebuild import ErreurCodeBuild

    chaine, faux = chaine
    faux.ajouter("creer", "IN_PROGRESS")
    with pytest.raises(ErreurCodeBuild, match="déjà en cours"):
        chaine.lancer(CREER)
    assert faux.demarrages == []


def test_codebuild_dit_ce_qu_il_a_fait_et_ou_regarder(chaine) -> None:
    chaine, faux = chaine
    assert chaine.derniere() is None
    faux.ajouter("creer", "SUCCEEDED")
    derniere = chaine.derniere()
    assert derniere.fichier == CREER and derniere.terminee and derniere.reussie
    assert derniere.duree() == "4 min 05 s"
    assert derniere.url == "https://journaux.example/1"
    # Les phases d'intendance ne sont pas montrées, les vraies le sont.
    assert chaine.etapes(derniere.numero) == [("ok", "Install"), ("en_cours", "Build")]


def test_un_simple_passage_de_tests_n_est_pas_un_bouton(chaine) -> None:
    chaine, faux = chaine
    faux.ajouter("tests", "SUCCEEDED")
    assert chaine.derniere() is None


def test_un_projet_absent_ne_bloque_pas_le_bouton_qui_le_creerait(chaine) -> None:
    """Avant la première création, lire les exécutions répond « aucune »."""
    from codebuild import ErreurCodeBuild

    chaine, faux = chaine
    faux.projet_absent = True
    # Sans cela, la page se verrouillerait sur l'erreur et le bouton Créer,
    # seul capable d'ajouter le projet, serait grisé.
    assert chaine.derniere() is None
    assert chaine.etapes(1) == []
    # Mais tenter de lancer sur un projet absent reste expliqué.
    with pytest.raises(ErreurCodeBuild, match="ajouté au socle"):
        chaine.lancer(CREER)


def test_codebuild_na_besoin_daucune_variable_github(chaine) -> None:
    chaine, _ = chaine
    assert chaine.variables() == set() and not chaine.besoin_role_github


def test_seule_la_chaine_github_recoit_le_nom_du_role(modules) -> None:
    """CodeBuild tourne déjà dans le compte : rien à lui transmettre.

    Sans ce contrôle, la création s'arrêtait sur « cette chaîne ne parle pas
    à GitHub », juste après avoir construit le socle.
    """
    import socle
    from codebuild import ChaineCodeBuild
    from deploiement import Deploiement

    assert Deploiement().besoin_role_github
    assert not ChaineCodeBuild(lambda: None).besoin_role_github
    # L'étape est conditionnée à ce drapeau, et à rien d'autre.
    source = (DOSSIER / "socle.py").read_text("utf-8")
    pose = source[source.index("Donner à GitHub le nom de son rôle") - 400 :]
    assert "self.deploiement.besoin_role_github" in pose[:400]
    assert hasattr(socle.Operation, "creer")


class FaussesConnexions:
    def __init__(self, statut: str | None) -> None:
        self.statut = statut

    def list_connections(self, ProviderTypeFilter):
        if self.statut is None:
            return {"Connections": []}
        return {
            "Connections": [
                {"ConnectionName": "suivi-energie-demo", "ConnectionStatus": self.statut}
            ]
        }


def test_une_connexion_en_attente_arrete_tout_et_dit_ou_cliquer(modules) -> None:
    """Le seul geste manuel de la démo doit être annoncé, pas subi."""
    from codebuild import ChaineCodeBuild, ErreurCodeBuild

    faux = FauxCodeBuild()
    attente = ChaineCodeBuild(
        lambda: faux, connexions=lambda: FaussesConnexions("PENDING")
    )
    assert attente.connexion_a_autoriser()
    with pytest.raises(ErreurCodeBuild) as echec:
        attente.lancer(CREER)
    assert "Connexions" in str(echec.value) and "console" in str(echec.value)
    assert faux.demarrages == []  # rien n'est parti

    # Une fois autorisée, plus rien ne gêne.
    prete = ChaineCodeBuild(
        lambda: faux, connexions=lambda: FaussesConnexions("AVAILABLE")
    )
    assert not prete.connexion_a_autoriser()
    prete.lancer(CREER)
    assert len(faux.demarrages) == 1

    # Et sans moyen de lire les connexions, on ne bloque personne.
    assert not ChaineCodeBuild(lambda: faux).connexion_a_autoriser()


class FausseSession:
    """Un compte AWS où l'on choisit ce qui reste."""

    def __init__(
        self,
        restes: set[str] | None = None,
        panne: str = "",
        connexions: tuple[str, ...] = (),
    ) -> None:
        self.restes = restes or set()
        self.panne = panne
        self.connexions = connexions

    def client(self, service):
        return _FauxService(service, self)


class _FauxService:
    def __init__(self, service: str, session: FausseSession) -> None:
        self.service = service
        self.session = session

    def _absent(self, operation: str, code: str = "ResourceNotFoundException"):
        return ClientError({"Error": {"Code": code, "Message": ""}}, operation)

    def get_caller_identity(self):
        return {"Account": "123456789012"}

    def get_function_configuration(self, FunctionName):
        if FunctionName not in self.session.restes:
            raise self._absent("GetFunctionConfiguration")
        return {"State": "Active"}

    def head_bucket(self, Bucket):
        if Bucket not in self.session.restes:
            raise self._absent("HeadBucket", "404")

    def describe_repositories(self, repositoryNames):
        if "ecr" not in self.session.restes:
            raise self._absent("DescribeRepositories", "RepositoryNotFoundException")
        return {"repositories": [{}]}

    def get_database(self, Name):
        if "glue" not in self.session.restes:
            raise self._absent("GetDatabase", "EntityNotFoundException")
        return {}

    def get_work_group(self, WorkGroup):
        if self.session.panne == "athena":
            raise self._absent("GetWorkGroup", "ThrottlingException")
        if "athena" not in self.session.restes:
            raise self._absent("GetWorkGroup", "InvalidRequestException")
        return {}

    def describe_log_groups(self, logGroupNamePrefix):
        return {
            "logGroups": [
                {"logGroupName": nom}
                for nom in self.session.restes
                if nom.startswith("/aws/")
            ]
        }

    def get_role(self, RoleName):
        if RoleName not in self.session.restes:
            raise self._absent("GetRole", "NoSuchEntity")
        return {}

    def list_open_id_connect_providers(self):
        return {"OpenIDConnectProviderList": []}

    def list_policies(self, Scope):
        return {"Policies": []}

    def describe_budgets(self, AccountId):
        return {"Budgets": []}

    def batch_get_projects(self, names):
        return {"projects": [{}] if "codebuild" in self.session.restes else []}

    def list_connections(self, ProviderTypeFilter):
        return {
            "Connections": [
                {"ConnectionName": nom, "ConnectionStatus": "AVAILABLE"}
                for nom in self.session.connexions
            ]
        }


def test_le_controle_voit_un_compte_entierement_nettoye(modules) -> None:
    import verification

    controles = verification.controler(FausseSession())
    assert [c.service for c in controles if not c.propre] == []
    assert "tout a bien été supprimé" in verification.resume(controles)
    # La région est nommée : ce contrôle n'en regarde qu'une, et le dire
    # évite de faire passer « rien ici » pour « rien nulle part ».
    assert "dans eu-west-3" in verification.resume(controles, "eu-west-3")


def test_le_controle_denonce_ce_qui_reste(modules) -> None:
    import verification

    session = FausseSession({
        "suivi-energie-demo-api",
        "suivi-energie-demo-donnees-123456789012",
        "ecr",
        "glue",
        "/aws/lambda/suivi-energie-demo-api",
        "suivi-energie-demo-github",
        "codebuild",
    })
    controles = {c.service: c for c in verification.controler(session)}
    assert controles["Fonctions Lambda"].restes == ("suivi-energie-demo-api",)
    assert controles["Images ECR"].restes == ("suivi-energie-demo",)
    # Le nom suivi-energie-demo-api désigne ici la Lambda et son rôle.
    assert controles["Rôles et droits IAM"].restes == (
        "rôle suivi-energie-demo-github",
        "rôle suivi-energie-demo-api",
    )
    assert controles["Groupe de travail Athena"].propre
    assert "8 ressource(s) restent" in verification.resume(
        list(controles.values())
    )


def test_une_connexion_creee_a_la_main_est_vue(modules) -> None:
    """Terraform ne la connaît pas, donc ne la supprimera jamais.

    Cas vécu : au lieu de débloquer la connexion en attente, on en crée une
    nouvelle dans la console. Elle porte un nom voisin, échappe à la
    destruction, et ne doit pas passer inaperçue.
    """
    import verification

    session = FausseSession(
        connexions=("suivi-energie-demo-aws", "un-autre-projet")
    )
    controle = next(
        c for c in verification.controler(session) if c.service.startswith("Chaîne")
    )
    assert controle.restes == ("connexion suivi-energie-demo-aws",)
    # Et on ne dénonce pas les connexions qui ne nous regardent pas.
    assert "un-autre-projet" not in " ".join(controle.restes)


def test_une_application_en_ligne_est_annoncee_avant_sa_verification(
    modules,
) -> None:
    """La démo est utilisable bien avant la fin des contrôles.

    Mesuré sur un vrai compte : en ligne au bout de 3 min 30, vérifiée au
    bout de 9 min. Laisser les onglets fermés pendant ces minutes revenait
    à cacher une démo qui marchait déjà.
    """
    from deploiement import PRETE, voyant_pendant_la_creation

    voyant = voyant_pendant_la_creation(PRETE)
    assert voyant and voyant.couleur == "bleu" and voyant.utilisable
    # On ne promet pas l'exactitude tant que l'oracle n'a pas parlé.
    assert "vérification se poursuit" in voyant.message
    # Et tant qu'AWS ne répond pas « prête », on n'annonce rien du tout.
    assert voyant_pendant_la_creation("absente") is None

    # Les boutons, eux, restent verrouillés pendant le travail.
    source = (DOSSIER / "app.py").read_text("utf-8")
    assert "libre = github and voyant is not None and not travail" in source
    # L'annonce ne vaut que pour une création : pendant une suppression,
    # l'application répond encore, et la dire « en ligne » serait trompeur.
    assert "if creation_en_route(derniere):" in source


def test_un_etat_en_cours_decriture_est_relu_puis_explique(
    modules, monkeypatch
) -> None:
    """Terraform remplace le fichier ; il est illisible un court instant.

    Cas vécu : pendant une suppression, la page s'est arrêtée sur un
    `PermissionError` brut au lieu d'attendre un battement.
    """
    import socle

    monkeypatch.setattr(socle.time, "sleep", lambda _: None)

    class Fichier:
        def __init__(self, refus: int) -> None:
            self.refus, self.lectures = refus, 0

        def read_text(self, encoding: str) -> str:
            self.lectures += 1
            if self.lectures <= self.refus:
                raise PermissionError(13, "Permission denied")
            return '{"resources": []}'

    # Deux refus puis une réussite : la page ne doit rien voir passer.
    fichier = Fichier(2)
    assert socle.lire_etat(fichier) == {} and fichier.lectures == 3

    # Un refus persistant devient un message lisible, pas une trace.
    with pytest.raises(socle.ErreurSocle, match="en cours d'écriture"):
        socle.lire_etat(Fichier(99))


def test_un_controle_impossible_ne_passe_pas_pour_un_succes(modules) -> None:
    import verification

    controles = verification.controler(FausseSession(panne="athena"))
    athena = next(c for c in controles if c.service.startswith("Groupe"))
    assert not athena.propre and not athena.restes and athena.erreur
    message = verification.resume(controles)
    assert "n'ont pas pu aboutir" in message


def test_le_script_de_ci_accepte_les_actions_des_deux_chaines(modules) -> None:
    """buildspec.yml et les workflows appellent le même script, aux mêmes noms."""
    from codebuild import ACTIONS

    script = (RACINE / "infra" / "ci.sh").read_text("utf-8")
    buildspec = (RACINE / "infra" / "buildspec.yml").read_text("utf-8")
    for action in ACTIONS.values():
        assert f"bash infra/ci.sh {action}" in (
            script + buildspec
        ) or f"{action} |" in script or f"| {action}" in script
    assert 'bash infra/ci.sh "$ACTION"' in buildspec


def test_la_page_propose_les_deux_chaines(modules, monkeypatch) -> None:
    """Le radio existe, et prévient quand CodeBuild manque au socle."""
    app_test = pytest.importorskip("streamlit.testing.v1")
    monkeypatch.setattr(subprocess, "run", _gh_muet)
    page = app_test.AppTest.from_file(str(DOSSIER / "app.py"), default_timeout=30)
    page.run()
    radios = [r for r in page.radio if r.label == "Déployer avec"]
    assert radios and list(radios[0].options) == ["GitHub Actions", "CodeBuild"]
    assert any(
        b.label == "Vérifier que tout a été supprimé" for b in page.button
    )
    # Un seul endroit décide de la chaîne : pas de case qui dirait le contraire.
    assert not [c for c in page.checkbox if "CodeBuild" in c.label]


def test_le_socle_decoule_de_la_chaine_choisie(modules) -> None:
    """Déployer avec CodeBuild suppose CodeBuild dans le socle, sans le dire."""
    source = (DOSSIER / "app.py").read_text("utf-8")
    assert "avec_codebuild = chaine_choisie() == CODEBUILD" in source
    # Et ce qui existe déjà n'est jamais retiré sans qu'on le demande.
    assert "or codebuild_dans_le_socle()" in source


def _gh_sub(reponse, code=0):
    """Un faux gh qui ne sait répondre qu'à la question du sub OIDC."""

    def executer(commande, **options):
        if "api" in commande:
            return subprocess.CompletedProcess(commande, code, reponse, "")
        return subprocess.CompletedProcess(commande, 0, '{"nameWithOwner":"a/b"}', "")

    return executer


def test_l_identite_suit_la_forme_que_github_emet(modules, monkeypatch) -> None:
    """GitHub peut émettre la forme immuable : on la lui demande, sans deviner."""
    import deploiement

    monkeypatch.setenv("DEPOT_GITHUB", "proprio/demo")
    monkeypatch.delenv("IDENTITE_DEPOT_GITHUB", raising=False)

    # Forme simple : l'identité est le dépôt lui-même.
    monkeypatch.setattr(
        subprocess, "run", _gh_sub('{"use_default":true,"use_immutable_subject":false}')
    )
    deploiement._depot_retenu = deploiement._identite_retenue = None
    assert deploiement.identite_depot() == "proprio/demo"

    # Forme immuable : on retient exactement ce que GitHub annonce, sans repo:.
    monkeypatch.setattr(
        subprocess,
        "run",
        _gh_sub(
            '{"use_default":true,"use_immutable_subject":true,'
            '"sub_claim_prefix":"repo:proprio@42/demo@1007"}'
        ),
    )
    deploiement._depot_retenu = deploiement._identite_retenue = None
    assert deploiement.identite_depot() == "proprio@42/demo@1007"

    # Réglage indisponible : on retombe sur la forme simple, sans planter.
    monkeypatch.setattr(subprocess, "run", _gh_sub("", code=1))
    deploiement._depot_retenu = deploiement._identite_retenue = None
    assert deploiement.identite_depot() == "proprio/demo"


def test_le_socle_transmet_les_deux_formes_a_terraform(modules, monkeypatch) -> None:
    """Terraform doit recevoir le dépôt et l'identité du jeton, séparément."""
    import socle

    monkeypatch.setenv("DEPOT_GITHUB", "proprio/demo")
    monkeypatch.setenv("IDENTITE_DEPOT_GITHUB", "proprio@42/demo@1007")
    import deploiement

    deploiement._depot_retenu = deploiement._identite_retenue = None

    class FausseSession:
        def get_credentials(self):
            class C:
                access_key, secret_key, token = "a", "b", "c"

                def get_frozen_credentials(self):
                    return self

            return C()

    variables = socle.Terraform(FausseSession(), "qui@example.com")._environnement()
    assert variables["TF_VAR_depot_github"] == "proprio/demo"
    assert variables["TF_VAR_identite_depot_github"] == "proprio@42/demo@1007"


def test_un_depot_introuvable_dit_quoi_faire(modules, monkeypatch) -> None:
    """Un clone que git refuse de lire ne doit pas produire un message brut."""
    import deploiement

    def gh_casse(commande, **options):
        return subprocess.CompletedProcess(
            commande, 1, "", "failed to run git: fatal: detected dubious ownership"
        )

    monkeypatch.setattr(subprocess, "run", gh_casse)
    monkeypatch.delenv("DEPOT_GITHUB", raising=False)
    deploiement._depot_retenu = None
    with pytest.raises(deploiement.ErreurGitHub) as echec:
        deploiement.depot()
    assert "DEPOT_GITHUB" in str(echec.value)
    # Et la variable reste le moyen de s'en sortir, sans toucher au code.
    monkeypatch.setenv("DEPOT_GITHUB", "proprietaire/demo")
    deploiement._depot_retenu = None
    assert deploiement.depot() == "proprietaire/demo"


def test_le_cache_de_la_page_ne_garde_que_des_types_simples(modules) -> None:
    """Streamlit enregistre son cache : un objet à nous casserait au rechargement."""
    import inspect
    import pickle

    import streamlit  # noqa: F401  (présent si la page est installable)

    source = (DOSSIER / "app.py").read_text("utf-8")
    caches = re.findall(
        r"@st\.cache_data\([^)]*\)\s*\ndef (\w+)\([^)]*\)\s*->\s*([^:]+):", source
    )
    assert caches, "les fonctions mises en cache doivent rester repérables"
    for nom, retour in caches:
        assert "Execution" not in retour, (
            f"{nom} met en cache un objet de nos classes : le cache doit se "
            "limiter à des types simples (dict, str, list…)."
        )

    # Et la forme retenue se recharge bien, elle.
    from deploiement import Execution

    brute = asdict(
        Execution(1, CREER, True, True, DEBUT, DEBUT, "https://exemple.test")
    )
    assert Execution(**pickle.loads(pickle.dumps(brute))).numero == 1
    assert inspect.signature(Execution).parameters.keys() == brute.keys()


def _gh_muet(commande, **options):
    """Aucune information : la page doit rester affichable malgré tout."""
    return subprocess.CompletedProcess(commande, 1, "", "gh auth login")
