"""Lance les cas de l'oracle contre le cœur métier."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

RACINE_DEPOT = Path(__file__).resolve().parents[1]
CHEMIN_CAS = RACINE_DEPOT / "tests" / "oracle" / "cas.json"
HORODATAGE_ESSAI = datetime(2025, 4, 1, 8, 0, tzinfo=timezone.utc)


def charger_cas(chemin: Path = CHEMIN_CAS) -> list[dict[str, Any]]:
    """Charge la liste des cas sans jamais la modifier."""
    with Path(chemin).open(encoding="utf-8") as flux:
        contenu = json.load(flux)
    return contenu["cas"]


def _sans_date_ingestion(ligne: dict[str, Any]) -> dict[str, Any]:
    return {
        cle: valeur for cle, valeur in ligne.items() if cle != "dateIngestion"
    }


def comparer_resultat(
    cas: dict[str, Any], resultat: dict[str, Any]
) -> list[str]:
    """Compare un résultat au cas, selon la tolérance écrite dans l'oracle."""
    if not isinstance(resultat, dict):
        return ["le résultat doit être un dictionnaire"]

    attendu = cas["sortie_attendue"]
    ecarts: list[str] = []

    if resultat.get("erreur") != attendu.get("erreur"):
        ecarts.append(
            f"erreur attendue : {attendu.get('erreur')!r} ; "
            f"obtenue : {resultat.get('erreur')!r}"
        )

    lignes_obtenues = resultat.get("lignes_ecrites")
    if not isinstance(lignes_obtenues, list):
        ecarts.append("lignes_ecrites doit être une liste")
        lignes_obtenues = []

    lignes_normalisees: list[dict[str, Any]] = []
    for indice, ligne in enumerate(lignes_obtenues, start=1):
        if not isinstance(ligne, dict):
            ecarts.append(f"ligne {indice} : objet attendu")
            continue
        if "dateIngestion" not in ligne:
            ecarts.append(f"ligne {indice} : dateIngestion absente")
        lignes_normalisees.append(_sans_date_ingestion(ligne))

    lignes_attendues = [
        _sans_date_ingestion(ligne)
        for ligne in attendu.get("lignes_ecrites", [])
    ]
    if lignes_normalisees != lignes_attendues:
        ecarts.append(
            "lignes_ecrites différentes de l'attendu "
            f"(obtenu : {lignes_normalisees!r})"
        )

    details_obtenus = resultat.get("details", [])
    if not isinstance(details_obtenus, list):
        ecarts.append("details doit être une liste")
        details_obtenus = []
    for detail_attendu in attendu.get("details", []):
        if not any(
            detail_attendu in str(detail_obtenu)
            for detail_obtenu in details_obtenus
        ):
            ecarts.append(f"détail attendu absent : {detail_attendu!r}")

    return ecarts


def executer_cas(
    cas: dict[str, Any], date_ingestion: datetime = HORODATAGE_ESSAI
) -> dict[str, Any]:
    """Appelle le cœur avec l'entrée du cas et une date fixe pour le lanceur."""
    from suivi_energie.coeur import calculer_bilans

    return calculer_bilans(cas["entree"], date_ingestion)


def main() -> int:
    cas_liste = charger_cas()
    echecs = 0
    for cas in cas_liste:
        try:
            resultat = executer_cas(cas)
            ecarts = comparer_resultat(cas, resultat)
        except Exception as exc:  # le lanceur doit montrer chaque échec
            ecarts = [f"{type(exc).__name__}: {exc}"]
        if ecarts:
            echecs += 1
            print(f"ECHEC {cas['id']}")
            for ecart in ecarts:
                print(f"  - {ecart}")
        else:
            print(f"OK    {cas['id']}")
    reussis = len(cas_liste) - echecs
    print(f"\n{reussis}/{len(cas_liste)} cas verts")
    return 0 if echecs == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
