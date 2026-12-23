from __future__ import annotations

import calendar
import csv
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from scripts.generer_donnees import COLONNES_COMPTEURS, COLONNES_RELEVES, COLONNES_SITES
from scripts.generer_donnees import generer_annee, generer_donnees, main

USAGES_AUTORISES = {
    "chauffage",
    "eclairage",
    "informatique",
    "climatisation",
    "autre",
}


def lire_csv(chemin: Path) -> list[dict[str, str]]:
    with chemin.open(encoding="utf-8", newline="") as flux:
        return list(csv.DictReader(flux))


def test_deux_generations_successives_sont_identiques(tmp_path: Path) -> None:
    chemins_a = generer_donnees(tmp_path / "a")
    chemins_b = generer_donnees(tmp_path / "b")

    assert set(chemins_a) == set(chemins_b) == {
        "sites",
        "compteurs",
        "releves",
    }
    for table in chemins_a:
        assert chemins_a[table].read_bytes() == chemins_b[table].read_bytes()


def test_volumes_et_colonnes(tmp_path: Path) -> None:
    chemins = generer_donnees(tmp_path)
    sites = lire_csv(chemins["sites"])
    compteurs = lire_csv(chemins["compteurs"])
    releves = lire_csv(chemins["releves"])

    assert chemins["releves"].name == "releves-2025-03.csv"
    assert len(sites) == 5
    assert len(compteurs) == 12
    assert len(releves) == len(compteurs) * 31
    assert all(set(ligne) == set(COLONNES_SITES) for ligne in sites)
    assert all(set(ligne) == set(COLONNES_COMPTEURS) for ligne in compteurs)
    assert all(set(ligne) == set(COLONNES_RELEVES) for ligne in releves)


def test_releves_couvrent_mars_2025_et_respectent_les_bornes(tmp_path: Path) -> None:
    chemins = generer_donnees(tmp_path)
    compteurs = lire_csv(chemins["compteurs"])
    releves = lire_csv(chemins["releves"])

    dates_attendues = {
        (date(2025, 3, 1) + timedelta(days=i)).isoformat() for i in range(31)
    }
    for compteur in compteurs:
        lignes = [
            releve
            for releve in releves
            if releve["compteur_id"] == compteur["compteur_id"]
        ]
        assert len(lignes) == 31
        assert {ligne["date"] for ligne in lignes} == dates_attendues

    for releve in releves:
        kwh = float(releve["kwh"])
        heures_creuses = float(releve["kwh_heures_creuses"])
        assert kwh >= 0
        assert 0 <= heures_creuses <= kwh


def test_references_et_usages_sont_valides(tmp_path: Path) -> None:
    chemins = generer_donnees(tmp_path)
    sites = lire_csv(chemins["sites"])
    compteurs = lire_csv(chemins["compteurs"])

    identifiants_sites = {site["site_id"] for site in sites}
    identifiants_compteurs = {compteur["compteur_id"] for compteur in compteurs}
    assert len(identifiants_sites) == len(sites)
    assert len(identifiants_compteurs) == len(compteurs)
    assert all(site["nom"].strip() for site in sites)
    assert all(compteur["site_id"] in identifiants_sites for compteur in compteurs)
    assert all(compteur["usage"] in USAGES_AUTORISES for compteur in compteurs)
    assert all(
        releve["compteur_id"] in identifiants_compteurs
        for releve in lire_csv(chemins["releves"])
    )


def test_au_moins_un_site_au_dessus_et_un_en_dessous_de_l_objectif(
    tmp_path: Path,
) -> None:
    chemins = generer_donnees(tmp_path)
    sites = lire_csv(chemins["sites"])
    compteurs = lire_csv(chemins["compteurs"])
    releves = lire_csv(chemins["releves"])

    site_du_compteur = {
        compteur["compteur_id"]: compteur["site_id"] for compteur in compteurs
    }
    totaux: dict[str, float] = defaultdict(float)
    for releve in releves:
        totaux[site_du_compteur[releve["compteur_id"]]] += float(releve["kwh"])

    altitudes = {
        site["site_id"]: totaux[site["site_id"]]
        - int(site["objectif_mensuel_kwh"])
        for site in sites
    }
    assert any(ecart > 0 for ecart in altitudes.values())
    assert any(ecart < 0 for ecart in altitudes.values())


def test_generation_de_toute_l_annee_est_deterministe_et_couvre_les_12_mois(
    tmp_path: Path,
) -> None:
    chemins_a = generer_annee(tmp_path / "a", 2025)
    chemins_b = generer_annee(tmp_path / "b", 2025)
    mois_attendus = [f"2025-{mois:02d}" for mois in range(1, 13)]

    assert list(chemins_a["releves"]) == mois_attendus
    assert list(chemins_b["releves"]) == mois_attendus
    assert chemins_a["sites"].read_bytes() == chemins_b["sites"].read_bytes()
    assert (
        chemins_a["compteurs"].read_bytes() == chemins_b["compteurs"].read_bytes()
    )

    compteurs = lire_csv(chemins_a["compteurs"])
    total_releves = 0
    for mois in mois_attendus:
        chemin_a = chemins_a["releves"][mois]
        assert chemin_a.read_bytes() == chemins_b["releves"][mois].read_bytes()
        lignes = lire_csv(chemin_a)
        annee, numero_mois = (int(partie) for partie in mois.split("-"))
        jours_attendus = {
            (date(annee, numero_mois, jour)).isoformat()
            for jour in range(
                1, calendar.monthrange(annee, numero_mois)[1] + 1
            )
        }
        assert len(lignes) == len(compteurs) * len(jours_attendus)
        for compteur in compteurs:
            dates_compteur = {
                ligne["date"]
                for ligne in lignes
                if ligne["compteur_id"] == compteur["compteur_id"]
            }
            assert dates_compteur == jours_attendus
        for ligne in lignes:
            kwh = float(ligne["kwh"])
            heures_creuses = float(ligne["kwh_heures_creuses"])
            assert kwh >= 0
            assert 0 <= heures_creuses <= kwh
        total_releves += len(lignes)

    assert total_releves == 365 * len(compteurs)


def test_generation_annuelle_reprend_mars_a_l_identique_et_le_cli_annee(
    tmp_path: Path, capsys
) -> None:
    chemins_mars = generer_donnees(tmp_path / "mars")
    chemins_annee = generer_annee(tmp_path / "annee", 2025)

    assert (
        chemins_annee["releves"]["2025-03"].read_bytes()
        == chemins_mars["releves"].read_bytes()
    )
    assert chemins_annee["sites"].read_bytes() == chemins_mars["sites"].read_bytes()

    sortie_cli = tmp_path / "cli"
    assert main(["--annee", "2025", "--sortie", str(sortie_cli)]) == 0
    assert len(list(sortie_cli.glob("releves-2025-*.csv"))) == 12
    assert capsys.readouterr().out.count("releves 2025-") == 12
