"""Contrôles du déploiement automatique, avec un AWS simulé."""

from __future__ import annotations

import io
import json
import re
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("boto3", reason="dépendances AWS non installées")

from scripts import verifier_aws
from scripts.controler_plan import suppressions
from suivi_energie.aws import fonctions
from tests.aws.faux_aws import RACINE
from tests.aws.test_aws import aws  # noqa: F401  (fixture)

DOSSIER_WORKFLOWS = RACINE / ".github" / "workflows"


class FauxLambda:
    def invoke(self, **p):
        point_entree = getattr(fonctions, p["FunctionName"].rsplit("-", 1)[1])
        reponse = point_entree(json.loads(p["Payload"]), None)
        return {"Payload": io.BytesIO(json.dumps(reponse).encode())}


@pytest.fixture
def demo(aws, monkeypatch):  # noqa: F811
    """Le dépôt simulé lance l'intégration, comme la notification S3."""
    ecrire = aws.s3.put_object

    def ecrire_et_notifier(**p):
        ecrire(**p)
        if p["Key"].startswith("depot/"):
            fonctions.integration(
                {"Records": [{"s3": {"object": {"key": p["Key"]}}}]}, None
            )

    monkeypatch.setattr(aws.s3, "put_object", ecrire_et_notifier)
    return verifier_aws.Demo(
        aws.s3, FauxLambda(), "bucket-test", attendre=lambda _: None
    )


def test_la_verification_compare_aws_a_l_oracle(
    demo, aws, tmp_path  # noqa: F811
) -> None:
    assert verifier_aws.cas_de_reference(demo) == 6
    demo.deposer(verifier_aws.REFERENCE / verifier_aws.FICHIER)
    dossier = tmp_path / "oracle"
    dossier.mkdir()
    attendus = verifier_aws.preparer_oracle(dossier)
    assert verifier_aws.comparer_les_bilans(
        demo, attendus, aws.horloge.instant
    ) == 5
    assert verifier_aws.comparer_les_questions(demo, attendus) == 17


def test_l_oracle_ne_voit_que_le_mois_depose(tmp_path) -> None:
    """Sinon les questions annuelles compareraient 12 mois à un seul."""
    dossier = tmp_path / "oracle"
    dossier.mkdir()
    attendus = verifier_aws.preparer_oracle(dossier)
    assert sorted(f.name for f in dossier.glob("releves-*.csv")) == [
        verifier_aws.FICHIER
    ]
    assert {
        releve["date"][:7] for releve in attendus.releves
    } == {verifier_aws.MOIS}


def test_un_bilan_qui_ne_correspond_pas_a_l_oracle_est_refuse(
    demo, aws, tmp_path, monkeypatch  # noqa: F811
) -> None:
    demo.deposer(verifier_aws.REFERENCE / verifier_aws.FICHIER)
    dossier = tmp_path / "oracle"
    dossier.mkdir()
    attendus = verifier_aws.preparer_oracle(dossier)
    # Un relevé en plus dans l'oracle : les totaux ne peuvent plus coïncider.
    attendus.releves.append(
        {
            "compteur_id": "CH-01",
            "date": f"{verifier_aws.MOIS}-15",
            "kwh": 1000.0,
            "kwh_heures_creuses": 0.0,
        }
    )
    with pytest.raises(verifier_aws.EchecVerification, match="bilan de"):
        verifier_aws.comparer_les_bilans(demo, attendus, aws.horloge.instant)


def test_le_fichier_est_redepose_si_s3_ne_previent_pas(
    demo, monkeypatch
) -> None:
    depots = []
    notifier = demo.s3.put_object
    # Sur un bucket neuf, les premiers dépôts ne sont jamais signalés.
    muet = getattr(type(demo.s3), "put_object").__get__(demo.s3)

    def deposer(**p):
        if p["Key"].startswith("depot/"):
            depots.append(p["Key"])
        (muet if len(depots) < 3 else notifier)(**p)

    monkeypatch.setattr(demo.s3, "put_object", deposer)
    demo.deposer(verifier_aws.REFERENCE / verifier_aws.FICHIER)
    assert len(depots) == 3

    monkeypatch.setattr(demo.s3, "put_object", muet)
    with pytest.raises(verifier_aws.EchecVerification, match="10 minutes"):
        demo.deposer(verifier_aws.REFERENCE / verifier_aws.FICHIER)


def test_la_verification_refuse_un_ancien_depot(demo, tmp_path) -> None:
    demo.deposer(verifier_aws.REFERENCE / verifier_aws.FICHIER)
    dossier = tmp_path / "oracle"
    dossier.mkdir()
    attendus = verifier_aws.preparer_oracle(dossier)
    with pytest.raises(verifier_aws.EchecVerification, match="antérieur"):
        verifier_aws.comparer_les_bilans(
            demo,
            attendus,
            datetime.now(timezone.utc) + timedelta(hours=1),
        )


def test_un_plan_qui_supprime_ou_remplace_est_refuse() -> None:
    def changement(adresse, *actions):
        return {"address": adresse, "change": {"actions": list(actions)}}

    plan = {
        "resource_changes": [
            changement("a", "create"),
            changement("b", "update"),
            changement("c", "delete", "create"),
            changement("d", "delete"),
        ]
    }
    assert suppressions(plan) == ["c", "d"]


def test_les_workflows_sont_verrouilles() -> None:
    workflows = {
        f.name: f.read_text(encoding="utf-8")
        for f in DOSSIER_WORKFLOWS.glob("*.yml")
    }
    assert set(workflows) == {"tests.yml", "creer.yml", "supprimer.yml"}
    for texte in workflows.values():
        for action in re.findall(r"uses: (?!\./)(\S+)", texte):
            assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", action)
    # Une demande de fusion ne reçoit jamais d'accès à AWS.
    assert "id-token" not in workflows["tests.yml"]
    for nom in ("creer.yml", "supprimer.yml"):
        assert "pull_request" not in workflows[nom]
        assert "push:" not in workflows[nom]
        assert "refs/heads/main" in workflows[nom]
