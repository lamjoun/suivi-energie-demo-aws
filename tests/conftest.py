from __future__ import annotations

import shutil
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

RACINE_DEPOT = Path(__file__).resolve().parents[1]
DOSSIER_TEMPORAIRE = RACINE_DEPOT / ".tmp-tests"


@pytest.fixture
def tmp_path() -> Iterator[Path]:
    """Dossier temporaire accessible sur Windows comme sur Linux.

    Le dossier système de pytest est créé avec un mode restrictif que certains
    postes Windows Python 3.13 refusent ensuite de lister. On le remplace par
    un dossier court dans le dépôt, supprimé après chaque test.
    """
    dossier = DOSSIER_TEMPORAIRE / uuid.uuid4().hex
    dossier.mkdir(parents=True)
    try:
        yield dossier
    finally:
        shutil.rmtree(dossier, ignore_errors=True)
