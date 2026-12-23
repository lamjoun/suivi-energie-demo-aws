from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("boto3", reason="dépendances AWS non installées")

from scripts.generer_donnees import generer_annee, generer_donnees
from scripts.lancer_cas import charger_cas, comparer_resultat
from suivi_energie.aws import fonctions
from suivi_energie.aws.athena import (
    ErreurAthena,
    StockageAthena,
    lier_parametres,
)
from suivi_energie.aws.config import ConfigurationAWS
from suivi_energie.aws.integration import IntegrationS3
from tests.aides import RELEVES_INVALIDES, HorlogeReglable
from tests.aws.faux_aws import RACINE, TABLES, FauxAthena, FauxS3
from tests.oracle.questions import (
    CAS_REFERENCE,
    CAS_VARIANTES,
    ReponsesAttenduesCSV,
)

MARS = "releves-2025-03.csv"


@pytest.fixture
def aws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    reference = tmp_path / "reference"
    reference.mkdir()
    generer_donnees(reference)
    s3 = FauxS3()
    for table in ("sites", "compteurs"):
        s3.objets[f"tables/{table}/{table}.csv"] = (
            reference / f"{table}.csv"
        ).read_bytes()
    dossier = tmp_path / "athena"
    dossier.mkdir()
    athena = FauxAthena(s3, dossier)
    horloge = HorlogeReglable()
    service = IntegrationS3(
        s3, ConfigurationAWS("bucket-test", "base", "groupe"), horloge
    )
    monkeypatch.setattr(fonctions, "_service_integration", lambda: service)
    monkeypatch.setattr(
        fonctions, "_stockage", lambda: StockageAthena(athena, "base", "groupe")
    )
    return SimpleNamespace(
        s3=s3, athena=athena, horloge=horloge, reference=reference
    )


def deposer(aws: SimpleNamespace, nom: str = MARS, contenu: bytes | None = None):
    cle = f"depot/{nom}"
    if contenu is None:
        contenu = (aws.reference / nom).read_bytes()
    aws.s3.objets[cle] = contenu
    return notifier(cle)


def notifier(cle: str):
    evenement = {"Records": [{"s3": {"object": {"key": cle}}}]}
    return fonctions.integration(evenement, None)["resultats"][0]


def appeler(chemin: str, **parametres: str) -> tuple[int, dict]:
    reponse = fonctions.api(
        {"rawPath": chemin, "queryStringParameters": parametres or None}, None
    )
    return reponse["statusCode"], json.loads(reponse["body"])


@pytest.mark.parametrize("cas", charger_cas(), ids=lambda cas: cas["id"])
def test_les_six_cas_passent_en_mode_essai_sans_rien_ecrire(aws, cas) -> None:
    resultat = fonctions.integration(
        {"mode": "essai", "entree": cas["entree"]}, None
    )
    assert comparer_resultat(cas, json.loads(json.dumps(resultat))) == []
    assert aws.s3.appels == []


def test_un_depot_valide_ecrit_les_tables_et_range_le_fichier(aws) -> None:
    resultat = deposer(aws)
    assert resultat["statut"] == "integre"
    assert (resultat["nb_bilans"], resultat["nb_releves"]) == (5, 372)
    assert f"depot/{MARS}" not in aws.s3.objets
    assert f"traites/{MARS}" in aws.s3.objets
    for table, definition in TABLES.items():
        cles = [c for c in aws.s3.objets if c.startswith(f"tables/{table}/")]
        assert len(cles) == 1
        entete = aws.s3.objets[cles[0]].decode("utf-8-sig").splitlines()[0]
        assert entete.split(",") == [nom for nom, _ in definition["colonnes"]]


def test_un_depot_invalide_n_ecrit_que_dans_rejets(aws) -> None:
    deposer(aws)
    avant = {c: v for c, v in aws.s3.objets.items() if c.startswith("tables/")}
    resultat = deposer(aws, contenu=RELEVES_INVALIDES.encode())
    apres = {c: v for c, v in aws.s3.objets.items() if c.startswith("tables/")}
    assert resultat["erreur"] == "donnees_invalides"
    assert avant == apres
    assert f"rejets/{MARS}" in aws.s3.objets
    rapport = json.loads(aws.s3.objets["rejets/releves-2025-03.erreurs.json"])
    assert any("kWh négatif" in detail for detail in rapport["details"])
    assert any("compteur inconnu" in detail for detail in rapport["details"])


def test_rejouer_ou_redeposer_ne_cree_aucun_doublon(aws) -> None:
    deposer(aws)
    assert notifier(f"depot/{MARS}")["statut"] == "deja_traite"
    premiere = appeler("/bilans", mois="2025-03")[1]["bilans"]
    aws.horloge.avancer(hours=1)
    deposer(aws)
    seconde = appeler("/bilans", mois="2025-03")[1]["bilans"]
    assert len(premiere) == len(seconde) == 5
    assert premiere[0]["date_ingestion"] != seconde[0]["date_ingestion"]


def test_un_depot_plus_recent_n_est_jamais_efface(aws, monkeypatch) -> None:
    ecrire = aws.s3.put_object

    def ecrire_puis_redeposer(**parametres):
        ecrire(**parametres)
        aws.s3.objets[f"depot/{MARS}"] = b"nouveau"

    monkeypatch.setattr(aws.s3, "put_object", ecrire_puis_redeposer)
    deposer(aws)
    assert aws.s3.objets[f"depot/{MARS}"] == b"nouveau"


def test_un_nom_inconnu_est_ignore_et_une_cle_encodee_est_lue(aws) -> None:
    assert deposer(aws, "notes+perso.csv", b"x")["statut"] == "ignore"
    aws.s3.objets[f"depot/{MARS}"] = (aws.reference / MARS).read_bytes()
    assert notifier("depot%2Freleves-2025-03.csv")["statut"] == "integre"


def test_les_libelles_avec_virgule_et_guillemets_sont_conserves(aws) -> None:
    cle = "tables/sites/sites.csv"
    aws.s3.objets[cle] = (
        aws.s3.objets[cle]
        .decode()
        .replace("Siège Part-Dieu", '"Siège, dit ""PDI"""')
        .encode()
    )
    deposer(aws)
    reponse = appeler("/questions/1", site="LYO", mois="2025-03")[1]
    assert reponse["resultat"]["libelle"] == 'Siège, dit "PDI"'


def test_les_onze_questions_correspondent_aux_csv(aws) -> None:
    deposer(aws)
    attendus = ReponsesAttenduesCSV(aws.reference)
    for cas in [*CAS_REFERENCE, *CAS_VARIANTES]:
        statut, reponse = appeler(
            f"/questions/{cas['numero']}", **cas["parametres"]
        )
        assert statut == 200, reponse
        assert reponse["resultat"] == attendus.repondre(
            cas["numero"], cas["parametres"]
        )


def test_l_annee_complete_donne_douze_mois(aws) -> None:
    generer_annee(aws.reference, 2025)
    for numero in range(1, 13):
        assert deposer(aws, f"releves-2025-{numero:02d}.csv")["statut"] == "integre"
    attendus = ReponsesAttenduesCSV(aws.reference)
    assert len(appeler("/mois")[1]["mois"]) == 12
    assert appeler("/questions/6", annee="2025")[1]["resultat"] == (
        attendus.question_6("2025")
    )
    assert appeler("/questions/9", site="LYO")[1]["resultat"] == (
        attendus.question_9("LYO")
    )


def test_les_requetes_sont_du_sql_athena_valide(aws) -> None:
    sqlglot = pytest.importorskip("sqlglot")
    deposer(aws)
    for cas in [*CAS_REFERENCE, *CAS_VARIANTES]:
        appeler(f"/questions/{cas['numero']}", **cas["parametres"])
    appeler("/bilans", mois="2025-03")
    assert aws.athena.requetes
    for requete in aws.athena.requetes:
        sqlglot.parse_one(requete, read="trino")


def test_erreurs_de_l_api(aws) -> None:
    deposer(aws)
    assert appeler("/sante") == (200, {"statut": "ok"})
    assert len(appeler("/questions")[1]["questions"]) == 11
    assert appeler("/bilans", mois="2025-13")[0] == 422
    assert appeler("/questions/1", site="LYO")[0] == 422
    assert appeler("/questions/12")[0] == 404
    assert appeler("/integration")[0] == 404
    assert appeler("/questions/1", site="x' OR '1'='1", mois="2025-03")[0] == 404
    refus = fonctions.api({"requestContext": {"http": {"method": "POST"}}}, None)
    assert refus["statusCode"] == 405


def test_un_echec_d_athena_est_signale_sans_detail_interne(
    aws, monkeypatch
) -> None:
    def echec(**_):
        statut = {"State": "FAILED", "StateChangeReason": "secret interne"}
        return {"QueryExecution": {"Status": statut}}

    monkeypatch.setattr(aws.athena, "get_query_execution", echec)
    statut, corps = appeler("/mois")
    assert statut == 503
    assert "secret" not in corps["detail"]


def test_athena_trop_lent_est_interrompu(aws, monkeypatch) -> None:
    arrets = []
    monkeypatch.setattr(
        aws.athena,
        "get_query_execution",
        lambda **_: {"QueryExecution": {"Status": {"State": "RUNNING"}}},
    )
    aws.athena.stop_query_execution = lambda **p: arrets.append(p)
    instants = iter([0.0, 1.0, 50.0])
    stockage = StockageAthena(
        aws.athena,
        "base",
        "groupe",
        horloge=lambda: next(instants),
        dormir=lambda _: None,
    )
    with pytest.raises(ErreurAthena):
        stockage.lire_mois_disponibles()
    assert len(arrets) == 1


def test_les_parametres_sql_sont_echappes() -> None:
    assert lier_parametres("a = ?", ["l'été"]) == "a = 'l''été'"
    with pytest.raises(ValueError):
        lier_parametres("a = ?", [])
