from __future__ import annotations

import ast
import sys
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from importlib import import_module
from pathlib import Path
from typing import Any

from scripts.lancer_cas import charger_cas
from suivi_energie.coeur import calculer_bilans

DATE_INGESTION = datetime(2025, 4, 1, 8, 0, tzinfo=timezone.utc)


def entree_du_cas(identifiant: str) -> dict[str, Any]:
    for cas in charger_cas():
        if cas["id"] == identifiant:
            return deepcopy(cas["entree"])
    raise AssertionError(f"cas introuvable : {identifiant}")


def test_un_fichier_qui_cumule_plusieurs_erreurs_les_renvoie_toutes() -> None:
    entree = {
        "fichier": [
            {
                "site": "Lyon",
                "objectifMensuelKwh": 2500,
                "compteurs": [
                    {
                        "compteur": "CH-01",
                        "usage": "chauffage",
                        "kwh": -10,
                        "kwhHeuresCreuses": 0,
                        "joursReleves": 30,
                    },
                    {
                        "compteur": "IT-01",
                        "usage": "informatique",
                        "kwh": 100,
                        "kwhHeuresCreuses": 120,
                        "joursReleves": 30,
                    },
                ],
            },
            {
                "site": "Rennes",
                "objectifMensuelKwh": 900,
                "compteurs": [],
            },
            {
                "site": "",
                "objectifMensuelKwh": 500,
                "compteurs": [
                    {
                        "compteur": "X-01",
                        "usage": "autre",
                        "kwh": 10,
                        "kwhHeuresCreuses": 10,
                        "joursReleves": 30,
                    }
                ],
            },
        ],
        "libelles": {
            "Lyon": "Siège Lyon",
            "Rennes": "Agence Rennes",
        },
    }

    resultat = calculer_bilans(entree, DATE_INGESTION)

    assert resultat["erreur"] == "donnees_invalides"
    assert resultat["lignes_ecrites"] == []
    assert resultat["details"] == [
        "Lyon / CH-01 : kWh négatif",
        "Lyon / IT-01 : heures creuses supérieures au total",
        "Rennes : aucun compteur",
        "ligne 3 : nom de site vide",
    ]
    assert not any("libellé" in detail for detail in resultat["details"])


def test_tous_les_libelles_absents_sont_nommes() -> None:
    entree = entree_du_cas("nominal-deux-sites")
    entree["libelles"] = {"Lyon": "   "}

    resultat = calculer_bilans(entree, DATE_INGESTION)

    assert resultat["erreur"] == "libelle_absent"
    assert resultat["lignes_ecrites"] == []
    assert resultat["details"] == [
        "Lyon : aucun libellé fourni",
        "Nantes : aucun libellé fourni",
    ]


def test_deux_heures_d_ingestion_differentes_donnent_deux_dates() -> None:
    entree = entree_du_cas("nominal-deux-sites")
    deuxieme_heure = DATE_INGESTION + timedelta(hours=2)

    premier = calculer_bilans(entree, DATE_INGESTION)
    deuxieme = calculer_bilans(entree, deuxieme_heure)

    premieres_lignes = premier["lignes_ecrites"]
    deuxiemes_lignes = deuxieme["lignes_ecrites"]
    assert [ligne["dateIngestion"] for ligne in premieres_lignes] == [
        DATE_INGESTION.isoformat(),
        DATE_INGESTION.isoformat(),
    ]
    assert [ligne["dateIngestion"] for ligne in deuxiemes_lignes] == [
        deuxieme_heure.isoformat(),
        deuxieme_heure.isoformat(),
    ]
    assert {
        ligne["dateIngestion"] for ligne in premieres_lignes
    }.isdisjoint(
        ligne["dateIngestion"] for ligne in deuxiemes_lignes
    )
    sans_date = lambda lignes: [
        {cle: valeur for cle, valeur in ligne.items() if cle != "dateIngestion"}
        for ligne in lignes
    ]
    assert sans_date(premieres_lignes) == sans_date(deuxiemes_lignes)


def test_le_coeur_ne_modifie_pas_l_entree() -> None:
    entree = entree_du_cas("nominal-deux-sites")
    copie = deepcopy(entree)

    calculer_bilans(entree, DATE_INGESTION)

    assert entree == copie


def test_le_coeur_n_importe_que_la_bibliotheque_standard() -> None:
    module = import_module("suivi_energie.coeur")
    dossier = Path(module.__file__).resolve().parent
    racines_importees: set[str] = set()

    for chemin in dossier.rglob("*.py"):
        arbre = ast.parse(chemin.read_text(encoding="utf-8"))
        for noeud in ast.walk(arbre):
            if isinstance(noeud, ast.Import):
                racines_importees.update(
                    alias.name.split(".")[0] for alias in noeud.names
                )
            elif (
                isinstance(noeud, ast.ImportFrom)
                and noeud.level == 0
                and noeud.module
            ):
                racines_importees.add(noeud.module.split(".")[0])

    externes = racines_importees - set(sys.stdlib_module_names) - {"__future__"}
    assert not externes, f"imports externes dans coeur/ : {sorted(externes)}"
