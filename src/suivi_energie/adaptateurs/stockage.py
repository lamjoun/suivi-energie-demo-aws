"""Interface de lecture SQL attendue par les questions.

Les questions ne dépendent que de ce contrat : un moteur capable d'exécuter
une requête et de rendre des lignes. Athena le remplit en production, et un
moteur simulé le remplit dans les tests, sans rien changer au SQL.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol


class StockageSQL(Protocol):
    """Ce que les questions attendent d'un stockage : lire des lignes SQL."""

    def lire_lignes(
        self, sql: str, parametres: Sequence[Any] | None = None
    ) -> list[tuple[Any, ...]]: ...
