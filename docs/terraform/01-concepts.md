# 01 — Les notions, illustrées par ce projet

[← Index](README.md)

Terraform ne « lance » rien sur AWS au sens habituel. Il **compare** ce que vous avez écrit avec ce qui existe, puis applique la différence. Toute la suite découle de là.

## Le vocabulaire minimal

| Mot | Ce que c'est | Ici |
|---|---|---|
| **provider** | le greffon qui parle à un service | `hashicorp/aws`, région `eu-west-3` |
| **ressource** | une chose à créer | un bucket, une fonction, un rôle |
| **data** | une chose qu'on lit sans la créer | le numéro du compte AWS courant |
| **variable** | une valeur fournie de l'extérieur | l'adresse qui reçoit l'alerte de budget |
| **local** | une valeur calculée une fois | les ARN construits à partir du numéro de compte |
| **output** | une valeur rendue après coup | le nom du rôle que GitHub doit prendre |
| **état** | la mémoire de ce qui a été créé | un fichier JSON, voir [05](05-fichiers-et-state.md) |
| **plan** | la liste des changements prévus | affichée avant toute application |
| **apply** | l'exécution de ce plan | crée, modifie, remplace |
| **destroy** | la suppression de tout l'ensemble | la fin de la démo |
| **verrou** | l'empêchement de deux exécutions simultanées | évite deux déploiements en même temps |

## Une ressource, de près

```hcl
resource "aws_s3_bucket" "donnees" {
  bucket        = "${local.nom}-donnees-${local.compte}"
  force_destroy = true
}
```

- `aws_s3_bucket` est le **type**, `donnees` le **nom interne**. Ensemble, ils forment l'**adresse** `aws_s3_bucket.donnees` : c'est ainsi que Terraform la suit dans l'état, et ainsi qu'on la désigne en ligne de commande.
- Le nom du bucket contient le numéro de compte, car un nom de bucket est unique **dans le monde entier**.
- `force_destroy` autorise la suppression même si le bucket contient des fichiers. Sans cela, la destruction échouerait et laisserait des frais.

## Variable, local, sortie

```hcl
variable "depot_github" {
  description = "Dépôt autorisé à déployer, au format proprietaire/depot."
  type        = string
}

locals {
  url_depot_github = "https://github.com/${var.depot_github}.git"
}

output "role_github" {
  value = aws_iam_role.chaines["github"].arn
}
```

Une **variable** est ce que l'extérieur décide : ici, quel dépôt a le droit de déployer. Rien n'est écrit en dur, donc un clone de ce projet fonctionne sans retoucher le code.

Un **local** évite de répéter un calcul. Une **sortie** publie un résultat : le nom du rôle est inconnu avant la création, et la page Streamlit en a besoin pour le donner à GitHub.

## Le cycle, en pratique

```bash
terraform init      # télécharge le provider, prépare le dossier
terraform validate  # la syntaxe et les types sont-ils corrects ?
terraform plan      # que va-t-il se passer ?
terraform apply     # on y va
terraform destroy   # on enlève tout
```

`plan` ne modifie rien : lisez-le. Les symboles disent tout — `+` création, `~` modification sur place, `-/+` **remplacement** (destruction puis recréation, donc perte de données), `-` suppression.

Dans ce projet, un contrôle automatique refuse tout plan de création qui contiendrait une suppression : voir `scripts/controler_plan.py`. Une création ne doit jamais effacer des données au passage.

## Tester sans compte AWS

Terraform sait simuler un fournisseur. Les fichiers `infra/*/tests/plan.tftest.hcl` vérifient des règles sans rien créer et sans coûter un centime :

```hcl
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
}

run "socle" {
  command = plan
  assert {
    condition     = aws_budgets_budget.alerte.limit_amount == "10"
    error_message = "L'alerte doit être à 10 $."
  }
}
```

C'est ce qui permet de contrôler, à chaque modification, que l'URL de l'API n'est jamais publique, que la notification se limite aux CSV déposés, et que tout reste destructible.

```bash
terraform -chdir=infra/bootstrap test
terraform -chdir=infra/demo test
```

---

Suite : [02 — L'architecture](02-architecture.md) · [← Index](README.md)
