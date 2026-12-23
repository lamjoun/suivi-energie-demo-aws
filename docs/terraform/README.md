# Terraform dans ce projet

**Terraform décrit l'infrastructure AWS dans des fichiers texte, puis la crée, la met à jour et la détruit d'une commande.** C'est ce qui permet à cette démo de n'exister que le temps d'une démonstration, sans rien laisser derrière.

```mermaid
flowchart LR
    F["Fichiers .tf<br/>le résultat voulu"] --> P["terraform plan<br/>ce qui va changer"]
    P --> A["terraform apply<br/>on applique"]
    A --> AWS["Ressources AWS"]
    AWS -.->|"relu à chaque fois"| E[("État<br/>ce qui a été créé")]
    E --> P
    A2["terraform destroy"] --> AWS
    E --> A2
```

Deux ensembles séparés, pour une raison simple : l'un doit exister avant l'autre.

| | Dossier | Contenu | Son état vit |
|---|---|---|---|
| **Socle** | `infra/bootstrap` | alerte de budget, dépôt d'images, bucket de l'état, accès des chaînes de déploiement | sur le poste |
| **Démo** | `infra/demo` | bucket de données, tables, Athena, les deux fonctions, journaux | dans le bucket créé par le socle |

## Sommaire

| Page | Ce qu'on y trouve |
|---|---|
| [01 — Les notions](01-concepts.md) | provider, ressource, variable, sortie, état, plan, verrou — chaque mot illustré par ce projet |
| [02 — L'architecture](02-architecture.md) | ce que Terraform crée ici, socle et démo, avec les schémas |
| [03 — Le socle](03-socle-bootstrap.md) | ce qu'il contient, ses variables, comment il se crée et se détruit |
| [04 — La démo](04-demo.md) | les ressources de l'application, son déploiement, sa suppression |
| [05 — Les fichiers et l'état](05-fichiers-et-state.md) | l'arborescence commentée, où vit l'état, les verrous, ce qui n'est jamais versionné |
| [06 — Les deux chaînes](06-ci-cd.md) | GitHub Actions et CodeBuild, l'accès sans clé, le choix dans la page |
| [07 — Exploiter et dépanner](07-exploitation-depannage.md) | les gestes courants, les erreurs fréquentes, le contrôle final |
| [08 — Glossaire](08-glossaire.md) | les sigles, en une ligne chacun |
| [09 — OIDC, GitHub et AWS](09-oidc-github-aws.md) | se connecter sans clé : ce qui est créé, le dialogue étape par étape, et le piège de l'identité immuable |

## Par où commencer

**Vous découvrez Terraform** → [01](01-concepts.md), puis [02](02-architecture.md). Vous saurez de quoi on parle et ce que la démo fabrique.

**Vous voulez la faire tourner** → [03](03-socle-bootstrap.md), puis [04](04-demo.md). Le socle une fois, la démo autant de fois que vous voulez.

**Quelque chose ne va pas** → [07](07-exploitation-depannage.md). Les symptômes y sont classés avec leur cause.

**Vous relisez le code** → [05](05-fichiers-et-state.md) pour l'organisation, [06](06-ci-cd.md) pour le déploiement.

## Deux règles qui gouvernent tout le reste

**Rien n'est créé à la main.** Une ressource ajoutée depuis la console AWS n'entre pas dans l'état : elle survit à la destruction et elle se paie. Tout ce qui existe est décrit dans `infra/`.

**Tout doit pouvoir disparaître.** Les buckets, le dépôt d'images et le groupe de travail Athena sont déclarés avec l'option qui autorise leur suppression même pleins ; les journaux ont une durée de conservation. Sans cela, `destroy` échoue et laisse des restes.

---

Retour au [README du dépôt](../../README.md).
