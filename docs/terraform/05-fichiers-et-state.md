# 05 — Les fichiers et l'état

[← Index](README.md)

## L'arborescence

```text
infra/
├── bootstrap/                le socle, appliqué depuis le poste
│   ├── main.tf               alerte de budget, bucket de l'état, dépôt d'images
│   ├── ci.tf                 accès des chaînes : identité, rôles, droits, CodeBuild
│   ├── versions.tf           version de Terraform, provider, région, étiquettes
│   ├── .terraform.lock.hcl   versions exactes du provider — se versionne
│   └── tests/plan.tftest.hcl contrôles sans compte AWS
├── demo/                     l'application
│   ├── stockage.tf           bucket, cycle de vie, Glue, Athena
│   ├── fonctions.tf          les deux fonctions, leurs droits, la notification
│   ├── tables.json           les colonnes des quatre tables
│   ├── versions.tf           provider, backend S3, étiquettes
│   └── tests/plan.tftest.hcl contrôles sans compte AWS
├── ci.sh                     tests | creer | supprimer — le même pour les deux chaînes
└── buildspec.yml             comment CodeBuild appelle ci.sh
```

Les colonnes des tables sont dans un **JSON à part** plutôt que répétées dans le HCL : la description des données est une donnée, pas du code.

## Où vit l'état, et pourquoi là

| Ensemble | Emplacement de l'état | Raison |
|---|---|---|
| socle | un fichier sur le poste, **hors du dépôt** | il contient le bucket qui hébergerait l'état : il ne peut pas s'y ranger lui-même |
| démo | dans ce bucket, clé `demo/terraform.tfstate` | partagé entre le poste et les chaînes, avec un verrou |

L'état n'est pas un journal : c'est la **correspondance** entre ce que vous avez écrit et ce qui existe réellement. Sans lui, Terraform ne sait plus ce qu'il a créé — il voudra tout recréer, et ne saura rien supprimer.

D'où une règle ferme : **l'état du socle se conserve**. C'est lui qui permet de tout démonter à la fin.

## Le verrou

L'état de la démo est verrouillé pendant une opération. Si une commande s'interrompt brutalement, le verrou peut rester posé ; la suite est dans [07](07-exploitation-depannage.md).

## Ce qui n'est jamais versionné

| Jamais dans Git | Pourquoi |
|---|---|
| `*.tfstate`, `*.tfstate.*` | contiennent des valeurs réelles, parfois sensibles |
| `*.tfvars` | les valeurs d'un environnement, dont l'adresse d'alerte |
| `.terraform/` | des centaines de mégaoctets de provider téléchargé |
| `*.tfplan` | un plan est daté, il périme aussitôt |
| `.env`, clés, certificats | un secret poussé est un secret brûlé |

En revanche, `.terraform.lock.hcl` **se versionne** : il fige la version exacte du provider, pour que la même description produise la même infrastructure demain.

## Les étiquettes

Chaque ressource qui le permet porte l'étiquette `projet = suivi-energie-demo`, posée une seule fois dans `versions.tf` :

```hcl
provider "aws" {
  region = "eu-west-3"
  default_tags {
    tags = { projet = "suivi-energie-demo" }
  }
}
```

C'est ce qui rend une ressource oubliée retrouvable — et une facture explicable.

## Les noms

Les noms contiennent le numéro du compte là où c'est nécessaire (`...-donnees-<compte>`), car un nom de bucket est unique dans le monde entier. Le reste suit un préfixe commun, de sorte qu'un inventaire se fasse d'un coup d'œil.

---

Suite : [06 — Les deux chaînes](06-ci-cd.md) · [← Index](README.md)
