from __future__ import annotations

from datetime import datetime, timezone

import pytest

from scripts.lancer_cas import charger_cas, comparer_resultat, executer_cas

CAS_ORACLE = charger_cas()


def test_l_oracle_contient_six_cas() -> None:
    assert len(CAS_ORACLE) == 6
    assert len({cas["id"] for cas in CAS_ORACLE}) == 6


@pytest.mark.parametrize(
    "cas",
    CAS_ORACLE,
    ids=[cas["id"] for cas in CAS_ORACLE],
)
def test_cas_oracle(cas: dict) -> None:
    resultat = executer_cas(
        cas,
        datetime(2025, 4, 1, 8, 0, tzinfo=timezone.utc),
    )
    ecarts = comparer_resultat(cas, resultat)
    assert not ecarts, "\n".join(ecarts)
