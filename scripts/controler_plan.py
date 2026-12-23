"""Refuse un plan Terraform qui supprime ou remplace une ressource.

terraform show -json demo.tfplan | python -m scripts.controler_plan
"""

from __future__ import annotations

import json
import sys
from typing import Any


def suppressions(plan: dict[str, Any]) -> list[str]:
    return [
        changement["address"]
        for changement in plan.get("resource_changes", [])
        if "delete" in changement["change"]["actions"]
    ]


def main() -> int:
    refus = suppressions(json.load(sys.stdin))
    if refus:
        print("Arrêt : ce plan supprimerait ou remplacerait :")
        for adresse in refus:
            print(f"  - {adresse}")
        return 1
    print("Plan accepté : aucune suppression.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
