"""Cœur métier pur : contrôles et calculs, sans accès aux fichiers ni au réseau."""

from .bilans import calculer_bilans

__all__ = ["calculer_bilans"]
