"""Petits utilitaires partagés par les tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone


class HorlogeReglable:
    """Horloge de test que l'on avance à la demande."""

    def __init__(self, instant: datetime | None = None):
        self.instant = instant or datetime(
            2025, 4, 1, 8, 0, tzinfo=timezone.utc
        )
        self.appels = 0

    def __call__(self) -> datetime:
        self.appels += 1
        return self.instant

    def avancer(self, **duree: float) -> None:
        self.instant += timedelta(**duree)


# Quatre lignes, quatre erreurs différentes : valeur négative, heures creuses
# supérieures au total, date hors du mois, compteur inconnu.
RELEVES_INVALIDES = (
    "compteur_id,date,kwh,kwh_heures_creuses\n"
    "CH-01,2025-03-01,-5,0\n"
    "CH-01,2025-03-02,10,20\n"
    "CH-01,2025-02-28,10,1\n"
    "ZZ-99,2025-03-01,1,0\n"
)
