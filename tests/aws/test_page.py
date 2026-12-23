"""Page Streamlit et ses deux boutons, avec GitHub et AWS simulés."""

from __future__ import annotations

import gc
import io
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

pytest.importorskip("boto3", reason="dépendances AWS non installées")
import boto3
from botocore.exceptions import ClientError

from suivi_energie.aws import fonctions
from tests.aws.faux_aws import RACINE
from tests.aws.test_aws import aws, deposer  # noqa: F401  (fixture)

DOSSIER = RACINE / "streamlit"
DEBUT = datetime(2025, 4, 1, 8, 0, tzinfo=timezone.utc)
CREER, SUPPRIMER = "creer.yml", "supprimer.yml"
DEPOT = "proprietaire/suivi-energie-demo-aws"
TITRES = {
    CREER: "1. Créer et tester sur AWS",
    SUPPRIMER: "2. Supprimer de AWS",
}


class FauxGitHub:
    """Répond aux commandes gh et retient les boutons déclenchés."""

    def __init__(self) -> None:
        self.executions: list[dict] = []
        self.lances: list[list[str]] = []
        self.variables = ["ROLE_AWS"]
        self.erreur: str | None = None
        self.terraform: FauxTerraform | None = None
        self.apres_lancement = lambda fichier: None

    def ajouter(self, fichier: str, statut: str, conclusion: str = "") -> None:
        numero = len(self.executions) + 1
        self.executions.insert(0, {
            "databaseId": numero,
            "workflowName": TITRES[fichier],
            "status": statut,
            "conclusion": conclusion,
            "createdAt": DEBUT.isoformat(),
            "updatedAt": (DEBUT + timedelta(seconds=245)).isoformat(),
            "url": f"https://github.com/exemple/actions/runs/{numero}",
        })

    def __call__(self, commande, **options):
        if commande[0] == "terraform":
            return self.terraform(commande, **options)
        assert commande[0] == "gh"
        assert options["stdin"] == subprocess.DEVNULL
        if self.erreur:
            return subprocess.CompletedProcess(commande, 1, "", self.erreur)
        match commande[1:3]:
            case ["run", "list"]:
                sortie = self.executions
            case ["run", "view"]:
                sortie = {"jobs": [{"name": "creer", "steps": [
                    {"name": "Set up job", "status": "completed",
                     "conclusion": "success"},
                    {"name": "Lancer les tests sans AWS", "status": "completed",
                     "conclusion": "success"},
                    {"name": "Créer", "status": "in_progress", "conclusion": ""},
                ]}]}
            case ["repo", "view"]:
                sortie = {"nameWithOwner": DEPOT}
            case ["api", _]:
                # Le réglage du sub OIDC : ici, la forme simple.
                sortie = {"use_default": True, "use_immutable_subject": False}
            case ["variable", "list"]:
                sortie = [{"name": nom} for nom in self.variables]
            case ["workflow", "run"]:
                self.lances.append(commande[3:])
                self.apres_lancement(commande[3])
                sortie = ""
            case ["variable", "set"]:
                self.variables.append(commande[3])
                sortie = ""
            case ["variable", "delete"]:
                self.variables.remove(commande[3])
                sortie = ""
            case _:
                raise AssertionError(commande)
        return subprocess.CompletedProcess(commande, 0, json.dumps(sortie), "")


COMPTE = "123456789012"
BUCKET = f"suivi-energie-demo-etat-{COMPTE}"


class FauxTerraform:
    """Tient l'état du socle dans un vrai fichier, et le bucket dans S3."""

    def __init__(self, chemin, s3) -> None:
        self.chemin = chemin
        self.s3 = s3
        self.commandes: list[str] = []
        self.emails: set[str] = set()
        self.changements: list[dict] | None = None  # imposés par un test
        self.echec: str | None = None
        self.coupures: list[tuple[str, int]] = []  # commande, reste dans l'état
        self.a_la_coupure = lambda: None
        self.destruction = False

    def ecrire(self, adresses) -> None:
        def attributs(adresse):
            if adresse == "aws_s3_bucket.etat":
                return {"bucket": BUCKET}
            if adresse == "aws_budgets_budget.alerte":
                return {"notification": [
                    {"subscriber_email_addresses": ["alerte@example.com"]}
                ]}
            return {}

        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        self.chemin.write_text(json.dumps({"resources": [
            {"mode": "managed", "type": a.split(".")[0], "name": a.split(".")[1],
             "instances": [{"attributes": attributs(a)}]}
            for a in adresses
        ]}))
        self.s3.bucket = "aws_s3_bucket.etat" in adresses

    def __call__(self, commande, **options):
        from socle import RESSOURCES

        assert commande[1].startswith("-chdir=")
        assert options["stdin"] == subprocess.DEVNULL
        assert options["env"]["AWS_SESSION_TOKEN"] == "jeton"
        self.emails.add(options["env"]["TF_VAR_email_alerte"])
        nom = commande[2]
        self.commandes.append(nom)
        if self.coupures and self.coupures[0][0] == nom:
            self.ecrire(RESSOURCES[:self.coupures.pop(0)[1]])
            self.a_la_coupure()
            return subprocess.CompletedProcess(
                commande, 1, "", "Error: ExpiredToken: the token is expired"
            )
        sortie = ""
        if nom in ("plan", "apply", "output"):
            assert f"-state={self.chemin}" in commande
        if nom == "plan":
            self.destruction = "-destroy" in commande
            if not self.destruction:
                assert {c for c in commande if c.startswith("-target=")} == {
                    f"-target={r}" for r in RESSOURCES
                }
        elif nom == "show":
            action = "delete" if self.destruction else "create"
            sortie = json.dumps({"resource_changes": (
                self.changements if self.changements is not None else [
                    {"type": r.split(".")[0], "change": {
                        "actions": [action],
                        "before": {"name": "suivi-energie-demo-alerte"},
                    }} for r in RESSOURCES
                ]
            )})
        elif nom == "apply":
            if self.echec:
                return subprocess.CompletedProcess(commande, 1, "", self.echec)
            self.ecrire([] if self.destruction else RESSOURCES)
        elif nom == "output":
            sortie = f"arn:aws:iam::{COMPTE}:role/suivi-energie-demo-github"
        return subprocess.CompletedProcess(commande, 0, sortie, "")


class FauxS3Etat:
    def __init__(self) -> None:
        self.bucket = True
        self.demo: list = []

    def head_bucket(self, Bucket):
        assert Bucket == BUCKET
        if not self.bucket:
            raise ClientError({"Error": {"Code": "404"}}, "HeadBucket")

    def get_object(self, Bucket, Key):
        assert (Bucket, Key) == (BUCKET, "demo/terraform.tfstate")
        return {"Body": io.BytesIO(json.dumps({"resources": self.demo}).encode())}


class FausseLambda:
    def __init__(self) -> None:
        self.presente = True
        self.expiree = False

    def _controler(self, operation: str, presence: bool = True) -> None:
        code = "ExpiredTokenException" if self.expiree else (
            None if self.presente or not presence else "ResourceNotFoundException"
        )
        if code:
            raise ClientError({"Error": {"Code": code, "Message": ""}}, operation)

    def get_function_configuration(self, FunctionName):
        self._controler("GetFunctionConfiguration")
        return {"State": "Active", "LastUpdateStatus": "Successful"}

    def invoke(self, FunctionName, InvocationType, Payload):
        self._controler("Invoke")
        assert FunctionName == "suivi-energie-demo-api"
        reponse = fonctions.api(json.loads(Payload), None)
        return {"Payload": io.BytesIO(json.dumps(reponse).encode())}


@pytest.fixture
def github(monkeypatch) -> FauxGitHub:
    faux = FauxGitHub()
    monkeypatch.setattr(subprocess, "run", faux)
    monkeypatch.setenv("DEPOT_GITHUB", DEPOT)
    monkeypatch.syspath_prepend(str(DOSSIER))
    yield faux
    for module in ("client", "deploiement", "socle"):
        sys.modules.pop(module, None)


@pytest.fixture
def fausse_lambda(github, monkeypatch, tmp_path) -> FausseLambda:
    faux, s3 = FausseLambda(), FauxS3Etat()
    chemin = tmp_path / "etat" / "bootstrap.tfstate"
    monkeypatch.setenv("ETAT_SOCLE", str(chemin))
    monkeypatch.delenv("TF_VAR_email_alerte", raising=False)

    class Session:
        def __init__(self, **_):
            pass

        def client(self, service, **__):
            # La page lit aussi CodeBuild : sans projet, elle doit simplement
            # n'y trouver aucune exécution.
            from tests.aws.test_chaines import FauxCodeBuild, FaussesConnexions

            return {
                "lambda": faux,
                "s3": s3,
                "sts": self,
                "codebuild": FauxCodeBuild(),
                "codeconnections": FaussesConnexions(None),
            }[service]

        def get_caller_identity(self):
            faux._controler("GetCallerIdentity", presence=False)
            return {"Account": COMPTE}

        def get_credentials(self):
            return self

        def get_frozen_credentials(self):
            return SimpleNamespace(access_key="a", secret_key="b", token="jeton")

    monkeypatch.setattr(boto3, "Session", Session)
    from socle import RESSOURCES

    github.terraform = FauxTerraform(chemin, s3)
    github.terraform.ecrire(RESSOURCES)
    return faux


@pytest.fixture
def ouvrir(github, fausse_lambda):
    app_test = pytest.importorskip("streamlit.testing.v1")
    import streamlit as st

    def ouvrir_page(vider: bool = True):
        if vider:
            st.cache_data.clear()
            st.cache_resource.clear()
        page = app_test.AppTest.from_file(
            str(DOSSIER / "app.py"), default_timeout=30
        ).run()
        assert not page.exception
        return page

    yield ouvrir_page
    st.cache_data.clear()
    st.cache_resource.clear()


@pytest.fixture
def sans_attente(github, monkeypatch):
    """Remplace les pauses ; l'action donnée joue ce qui se passe pendant."""

    def regler(pendant=lambda: None):
        import socle

        monkeypatch.setattr(
            socle.Operation.__init__, "__defaults__",
            (socle.ETAT, lambda _: pendant()),
        )

    return regler


def finir_operation(page):
    """Attend la fin du travail en arrière-plan, puis relit la page."""
    from socle import Operation

    for objet in gc.get_objects():
        if isinstance(objet, Operation):
            objet.attendre()
    page.run()
    assert not page.exception
    return page


def bouton(page, nom: str):
    return next(b for b in page.button if b.label == nom)


def case(page, debut: str):
    return next(c for c in page.checkbox if c.label.startswith(debut))


def case_socle(page):
    return case(page, "Supprimer aussi le socle")


def titre(page) -> str:
    return next(m.value for m in page.markdown if m.value.startswith("### "))


def test_voyant_vert_puis_bilans_et_questions(
    aws, github, ouvrir  # noqa: F811
) -> None:
    deposer(aws)
    github.ajouter(CREER, "completed", "success")
    page = ouvrir()
    assert "🟢" in titre(page) and not page.error
    assert "4 min 05 s" in page.caption[2].value
    assert page.selectbox[0].value == "2025-03"
    assert page.metric[0].value == "10809.5 kWh"
    bouton(page, "Répondre").click().run()
    assert not page.exception and not page.error
    assert len(page.dataframe) == 2
    assert github.lances == []

    # La réponse survit à un rafraîchissement : la page se relit souvent seule.
    page.run()
    assert len(page.dataframe) == 2
    assert "Réponse à la question 1" in page.caption[-1].value


def test_creer_declenche_une_seule_fois_et_bloque_les_boutons(
    github, fausse_lambda, ouvrir
) -> None:
    fausse_lambda.presente = False
    page = ouvrir()
    assert "n'est pas sur AWS" in titre(page) and not page.tabs
    bouton(page, "Créer").click().run()
    finir_operation(page)
    assert not page.exception and not page.error
    # Le socle est déjà là, mais il est quand même réappliqué : c'est sans
    # effet s'il est conforme, et cela rattrape un réglage qui aurait changé.
    assert github.terraform.commandes == ["init", "plan", "show", "apply"]
    assert github.lances == [[CREER, "--repo", DEPOT, "--ref", "main"]]
    assert bouton(page, "Créer").disabled and bouton(page, "Supprimer").disabled

    # Un rechargement garde l'attente, avant même que GitHub montre l'exécution.
    page = ouvrir(vider=False)
    assert bouton(page, "Créer").disabled
    assert "demande envoyée" in page.warning[0].value

    github.ajouter(CREER, "in_progress")
    page = ouvrir()
    assert bouton(page, "Créer").disabled and not page.tabs
    assert "⏳ Créer" in [m.value for m in page.markdown]
    assert "Set up job" not in " ".join(m.value for m in page.markdown)


def test_supprimer_exige_la_confirmation(
    aws, github, fausse_lambda, ouvrir  # noqa: F811
) -> None:
    github.ajouter(CREER, "completed", "success")
    page = ouvrir()
    for saisie in ("", "supprimer"):
        page.text_input[0].set_value(saisie)
        bouton(page, "Supprimer").click().run()
        assert "Rien n'a été supprimé" in page.error[0].value
    assert github.lances == []
    page.text_input[0].set_value("SUPPRIMER")
    bouton(page, "Supprimer").click().run()
    assert github.lances[0][0] == SUPPRIMER
    assert github.lances[0][-1] == "confirmation=SUPPRIMER"

    github.ajouter(SUPPRIMER, "completed", "success")
    fausse_lambda.presente = False
    page = ouvrir()
    assert "Tout est effacé" in titre(page)
    assert not page.tabs and not bouton(page, "Créer").disabled
    # Il ne reste que le socle : sans la case, rien ne part.
    page.text_input[0].set_value("SUPPRIMER")
    bouton(page, "Supprimer").click().run()
    assert "Coche la case" in page.error[0].value
    assert len(github.lances) == 1


def test_un_echec_passe_au_rouge_et_permet_de_supprimer(
    github, fausse_lambda, ouvrir
) -> None:
    fausse_lambda.presente = False
    github.ajouter(CREER, "completed", "failure")
    page = ouvrir()
    assert "🔴" in titre(page)
    assert not bouton(page, "Supprimer").disabled


def test_les_connexions_expirees_sont_expliquees(
    github, fausse_lambda, ouvrir
) -> None:
    fausse_lambda.expiree = True
    page = ouvrir()
    assert "aws login" in page.error[0].value
    # La connexion refaite est reprise sans relancer la page.
    fausse_lambda.expiree = False
    fausse_lambda.presente = False
    bouton(page, "Actualiser").click().run()
    assert not page.error

    github.erreur = "To get started with GitHub CLI, please run:  gh auth login"
    page = ouvrir()
    assert "gh auth login" in page.error[0].value
    assert bouton(page, "Créer").disabled and bouton(page, "Supprimer").disabled


def test_rien_ne_part_sans_acces_ou_pendant_une_execution(github) -> None:
    from deploiement import Deploiement, ErreurGitHub

    github.variables = []
    with pytest.raises(ErreurGitHub, match="ROLE_AWS manque"):
        Deploiement().lancer(CREER)
    github.variables = ["ROLE_AWS"]
    github.ajouter(SUPPRIMER, "queued")
    with pytest.raises(ErreurGitHub, match="déjà en cours"):
        Deploiement().lancer(CREER)
    assert github.lances == []


def test_une_demande_perdue_finit_par_debloquer_la_page(github) -> None:
    from deploiement import Deploiement

    heure = [0.0]
    d = Deploiement(horloge=lambda: heure[0])
    d.lancer(CREER)
    assert d.en_attente() == CREER
    heure[0] = 121
    assert d.en_attente() is None


def test_le_choix_de_chaine_survit_au_rechargement(
    aws, github, ouvrir  # noqa: F811
) -> None:
    """Sinon le clic suivant part sur une chaîne qu'on n'a pas choisie.

    Cas vécu : après un rechargement, la page revenait à GitHub Actions sans
    le dire. Un « Créer » destiné à CodeBuild a lancé GitHub Actions pendant
    que CodeBuild travaillait, et le compte rendu attribuait à l'une le
    travail de l'autre.
    """
    github.ajouter(CREER, "completed", "success")
    page = ouvrir()
    assert page.radio[0].value == "GitHub Actions"
    page = page.radio[0].set_value("CodeBuild").run()
    assert not page.exception

    # Rechargement : nouvelle session, même serveur. Le cache est conservé.
    page = ouvrir(vider=False)
    assert page.radio[0].value == "CodeBuild"
    # Et le travail de GitHub Actions n'est pas mis au compte de CodeBuild :
    # CodeBuild n'a rien exécuté, la page ne doit donc annoncer aucun détail.
    textes = " ".join(m.value for m in page.markdown)
    assert "Détail sur GitHub Actions" not in textes
    assert "Détail sur CodeBuild" not in textes


def test_les_noms_correspondent_aux_workflows(github) -> None:
    from deploiement import NOMS

    for nom, fichier in NOMS.items():
        texte = (RACINE / ".github" / "workflows" / fichier).read_text("utf-8")
        assert re.search(r"^name: (.+)$", texte, re.M).group(1) == nom


def cocher_et_supprimer(page):
    champ = next(c for c in page.text_input if "SUPPRIMER" in c.label)
    champ.set_value("SUPPRIMER")
    case_socle(page).check()
    bouton(page, "Supprimer").click().run()
    return finir_operation(page)


def test_creer_construit_le_socle_absent(github, fausse_lambda, ouvrir) -> None:
    fausse_lambda.presente = False
    github.variables = []
    github.terraform.ecrire([])
    page = ouvrir()
    assert "Socle : absent" in page.caption[1].value
    assert case_socle(page).disabled and bouton(page, "Supprimer").disabled

    bouton(page, "Créer").click().run()
    finir_operation(page)
    assert "adresse e-mail" in page.error[0].value
    assert github.lances == [] and github.terraform.commandes == []

    page.text_input[0].set_value("moi@example.com")
    bouton(page, "Créer").click().run()
    finir_operation(page)
    assert not page.error
    assert github.terraform.commandes == ["init", "plan", "show", "apply", "output"]
    assert github.terraform.emails >= {"moi@example.com"}
    assert github.variables == ["ROLE_AWS"]
    assert [lance[0] for lance in github.lances] == [CREER]


def test_la_case_supprime_l_application_puis_le_socle(
    aws, github, fausse_lambda, ouvrir, sans_attente  # noqa: F811
) -> None:
    sans_attente()

    def github_supprime(fichier):
        assert github.terraform.commandes == []  # l'application d'abord
        fausse_lambda.presente = False
        github.ajouter(fichier, "completed", "success")

    github.apres_lancement = github_supprime
    github.ajouter(CREER, "completed", "success")
    page = cocher_et_supprimer(ouvrir())
    assert not page.error
    assert [lance[0] for lance in github.lances] == [SUPPRIMER]
    assert github.terraform.commandes == ["init", "plan", "show", "apply"]
    assert github.variables == []
    assert "Tout est effacé" in titre(page)
    assert "Socle : absent" in page.caption[1].value
    assert bouton(page, "Supprimer").disabled


def test_le_socle_reste_si_github_echoue(
    aws, github, fausse_lambda, ouvrir, sans_attente  # noqa: F811
) -> None:
    sans_attente()
    github.apres_lancement = lambda f: github.ajouter(f, "completed", "failure")
    page = cocher_et_supprimer(ouvrir())
    assert "Le socle est gardé" in page.error[0].value
    assert github.terraform.commandes == [] and github.variables == ["ROLE_AWS"]


def test_le_socle_seul_se_supprime_sans_relancer_github(
    github, fausse_lambda, ouvrir
) -> None:
    fausse_lambda.presente = False
    github.ajouter(SUPPRIMER, "completed", "success")
    page = cocher_et_supprimer(ouvrir())
    assert not page.error and github.lances == []
    assert "apply" in github.terraform.commandes


def test_le_socle_reste_si_l_application_a_des_restes(
    github, fausse_lambda, ouvrir, sans_attente
) -> None:
    sans_attente()
    fausse_lambda.presente = False
    github.terraform.s3.demo = [{"type": "aws_s3_bucket"}]
    github.apres_lancement = lambda f: github.ajouter(f, "completed", "success")
    page = cocher_et_supprimer(ouvrir())
    assert "Il reste une partie" in page.error[0].value
    assert github.terraform.commandes == []


def test_un_budget_etranger_n_est_jamais_supprime(
    github, fausse_lambda, ouvrir
) -> None:
    fausse_lambda.presente = False
    github.terraform.changements = [{
        "type": "aws_budgets_budget",
        "change": {"actions": ["delete"], "before": {"name": "Autre budget"}},
    }]
    page = cocher_et_supprimer(ouvrir())
    assert "budget étranger" in page.error[0].value
    assert "apply" not in github.terraform.commandes


def test_creer_ne_modifie_jamais_un_socle_incomplet(
    github, fausse_lambda, ouvrir
) -> None:
    from socle import RESSOURCES

    fausse_lambda.presente = False
    github.terraform.ecrire(RESSOURCES[:5])
    github.terraform.changements = [
        {"type": "aws_iam_role", "change": {"actions": ["delete", "create"]}}
    ]
    page = ouvrir()
    assert page.text_input[0].value == "alerte@example.com"
    bouton(page, "Créer").click().run()
    finir_operation(page)
    assert "Rien n'a été fait" in page.error[0].value
    assert "apply" not in github.terraform.commandes and github.lances == []


def test_une_panne_de_terraform_reste_affichee(
    github, fausse_lambda, ouvrir
) -> None:
    fausse_lambda.presente = False
    github.terraform.echec = "Error: accès refusé"
    page = cocher_et_supprimer(ouvrir())
    assert "accès refusé" in page.error[0].value
    assert any("❌ Supprimer le socle" in m.value for m in page.markdown)
    assert github.variables == ["ROLE_AWS"]


def test_un_etat_absent_du_poste_bloque_la_suppression(
    aws, github, fausse_lambda, ouvrir  # noqa: F811
) -> None:
    github.terraform.chemin.unlink()
    page = ouvrir()
    assert "n'est pas sur ce PC" in page.caption[1].value
    assert case_socle(page).disabled


def test_la_liste_du_socle_suit_le_code_terraform(github) -> None:
    from socle import RESSOURCES, RESSOURCES_CODEBUILD, ressources

    texte = "".join(
        f.read_text("utf-8") for f in (RACINE / "infra" / "bootstrap").glob("*.tf")
    )
    declarees = {
        f"{t}.{n}" for t, n in re.findall(r'^resource "(\w+)" "(\w+)"', texte, re.M)
    }
    # Rien de déclaré n'est oublié, et rien d'inventé n'est demandé.
    assert declarees == set(ressources(True))
    assert ressources(False) == RESSOURCES
    assert set(RESSOURCES).isdisjoint(RESSOURCES_CODEBUILD)


def test_le_depot_est_celui_du_clone_et_jamais_ecrit_en_dur(
    github, monkeypatch
) -> None:
    import deploiement

    monkeypatch.delenv("DEPOT_GITHUB", raising=False)
    deploiement._depot_retenu = None
    assert deploiement.depot() == DEPOT  # demandé à gh

    deploiement._depot_retenu = None
    monkeypatch.setenv("DEPOT_GITHUB", "autre/depot")
    assert deploiement.depot() == "autre/depot"  # la variable l'emporte

    texte = "".join(
        f.read_text("utf-8") for f in DOSSIER.glob("*.py")
    ) + "".join(
        f.read_text("utf-8")
        for f in (RACINE / "infra" / "bootstrap").glob("*.tf")
    )
    assert "lamjoun" not in texte


def test_une_connexion_expiree_au_depart_ne_lance_rien(
    github, fausse_lambda, ouvrir
) -> None:
    fausse_lambda.presente = False
    page = ouvrir()
    fausse_lambda.expiree = True
    cocher_et_supprimer(page)
    assert "aws login" in page.error[0].value
    assert github.lances == [] and github.terraform.commandes == []


@pytest.mark.parametrize("action", ["creer", "supprimer"])
def test_une_coupure_pendant_terraform_reprend_apres_aws_login(
    github, fausse_lambda, ouvrir, sans_attente, action
) -> None:
    fausse_lambda.presente = False
    attentes = []

    def couper():
        fausse_lambda.expiree = True

    def pendant():
        attentes.append(1)
        if len(attentes) == 3:  # « aws login » est refait après un moment
            fausse_lambda.expiree = False

    sans_attente(pendant)
    terraform = github.terraform
    terraform.a_la_coupure = couper
    terraform.coupures = [("apply", 4)]  # 4 ressources sont déjà traitées
    if action == "creer":
        terraform.ecrire([])
        page = ouvrir()
        page.text_input[0].set_value("moi@example.com")
        bouton(page, "Créer").click().run()
        finir_operation(page)
        assert [lance[0] for lance in github.lances] == [CREER]
    else:
        page = cocher_et_supprimer(ouvrir())
        assert "Socle : absent" in page.caption[1].value
    assert not page.error and len(attentes) == 3
    assert terraform.commandes[:8] == ["init", "plan", "show", "apply"] * 2
    assert not terraform.chemin.with_name("operation-en-cours.json").exists()


def test_une_coupure_entre_github_et_le_socle_reprend(
    aws, github, fausse_lambda, ouvrir, sans_attente  # noqa: F811
) -> None:
    def github_supprime(fichier):
        fausse_lambda.presente = False
        fausse_lambda.expiree = True
        github.ajouter(fichier, "completed", "success")

    attentes = []

    def pendant():
        attentes.append(1)
        if len(attentes) == 4:
            fausse_lambda.expiree = False

    sans_attente(pendant)
    github.apres_lancement = github_supprime
    page = cocher_et_supprimer(ouvrir())
    assert not page.error
    assert len(github.lances) == 1 and "apply" in github.terraform.commandes


def test_une_connexion_jamais_refaite_garde_le_travail(
    github, fausse_lambda, ouvrir, sans_attente
) -> None:
    sans_attente()
    fausse_lambda.presente = False
    github.terraform.coupures = [("apply", 4)]
    github.terraform.a_la_coupure = lambda: setattr(fausse_lambda, "expiree", True)
    page = cocher_et_supprimer(ouvrir())
    assert "la suite reprendra" in page.error[0].value
    # Plus tard, page relancée : la même demande finit le travail.
    fausse_lambda.expiree = False
    page = ouvrir()
    assert "interrompue avant la fin" in page.warning[0].value
    assert "Socle : incomplet" in page.caption[1].value
    page = cocher_et_supprimer(page)
    assert not page.error
    assert [w.value for w in page.warning] == []
    assert "Socle : absent" in page.caption[1].value


def test_l_etat_de_secours_est_repris_s_il_est_plus_recent(github, tmp_path) -> None:
    from socle import ErreurSocle, recuperer_etat

    etat, dossier = tmp_path / "bootstrap.tfstate", tmp_path / "bootstrap"
    dossier.mkdir()
    secours = dossier / "errored.tfstate"
    recuperer_etat(etat, dossier)  # rien à reprendre
    etat.write_text('{"lineage": "a", "serial": 3}')
    secours.write_text('{"lineage": "a", "serial": 5}')
    recuperer_etat(etat, dossier)
    assert json.loads(etat.read_text())["serial"] == 5 and not secours.exists()
    assert (tmp_path / "avant-reprise.tfstate").exists()
    secours.write_text('{"lineage": "autre", "serial": 9}')
    with pytest.raises(ErreurSocle, match="ne correspond pas"):
        recuperer_etat(etat, dossier)
    assert json.loads(etat.read_text())["serial"] == 5


def test_une_creation_coupee_au_milieu_peut_etre_refaite(
    github, fausse_lambda, ouvrir
) -> None:
    from socle import RESSOURCES

    fausse_lambda.presente = False
    github.terraform.ecrire(RESSOURCES[:5])
    github.terraform.changements = [{
        "type": "aws_iam_role",
        "action_reason": "replace_because_tainted",
        "change": {"actions": ["delete", "create"]},
    }]
    page = ouvrir()
    bouton(page, "Créer").click().run()
    finir_operation(page)
    assert not page.error and "apply" in github.terraform.commandes


def test_une_autre_erreur_aws_ne_met_pas_en_pause(github) -> None:
    from socle import _est_coupure

    def erreur(code):
        return ClientError({"Error": {"Code": code}}, "x")

    assert _est_coupure(erreur("ExpiredToken"))
    assert not _est_coupure(erreur("AccessDenied"))
