# 04 — La démo

[← Index](README.md)

C'est l'application elle-même : le bucket des données, les tables, Athena, les deux fonctions et leurs droits. Elle se crée et se détruit autant de fois qu'on veut, tant que le socle est là.

## Sa variable

| Variable | Rôle |
|---|---|
| `version_image` | l'étiquette de l'image à déployer, déjà présente dans le dépôt d'images |

Cette étiquette est le début de l'identifiant du commit déployé. On sait donc, en regardant une fonction, **quel code tourne** — et redéployer le même commit ne reconstruit rien.

## Ce qui se passe à la création

```mermaid
flowchart TB
    T["Tests, sans AWS"] --> IM{"L'image de ce commit<br/>est-elle déjà publiée ?"}
    IM -->|non| B["Construire et publier l'image"]
    IM -->|oui| P
    B --> P["terraform plan"]
    P --> C{"Le plan contient-il<br/>une suppression ?"}
    C -->|oui| STOP["Arrêt : rien n'est appliqué"]
    C -->|non| A["terraform apply"]
    A --> V["Déposer un CSV,<br/>comparer à l'oracle"]
```

Tout est dans `infra/ci.sh`, le même script pour les deux chaînes de déploiement.

L'étape de contrôle du plan mérite un mot : **créer ne doit jamais supprimer**. Si un changement impose de remplacer le bucket des données, la commande s'arrête au lieu d'effacer des données sans accord.

## La vérification, et pourquoi elle est crédible

Une fois l'application en place, `scripts/verifier_aws.py` :

1. rejoue les **6 cas de référence** en appelant la fonction d'intégration en mode essai — rien n'est écrit ;
2. dépose le CSV de mars dans `depot/` et attend son traitement ;
3. compare les **5 bilans** et **17 réponses** (les 11 questions et 6 variantes) à un **oracle indépendant** ;
4. vérifie qu'un appel non signé à l'adresse de l'API reçoit bien un `403`.

L'oracle (`tests/oracle/questions.py`) recalcule les réponses **directement depuis les CSV**, avec la seule bibliothèque standard. Il ne partage ni SQL, ni Athena, ni code applicatif avec ce qu'il contrôle. Comparer le résultat d'Athena à l'oracle a donc un sens : une erreur de SQL apparaît, au lieu d'être recopiée des deux côtés.

Un détail qui compte : l'oracle ne reçoit **que le mois réellement déposé**. Le dépôt contient douze mois ; comparer douze mois à un seul ferait échouer les questions annuelles sans raison.

## Le déploiement, en pratique

**Depuis la page** — bouton **Créer et tester**. Choisissez d'abord la chaîne, GitHub Actions ou CodeBuild : [06](06-ci-cd.md).

**À la main**, si vous voulez voir les commandes :

```bash
bash infra/ci.sh tests      # tests Python, fmt, validate, test Terraform
bash infra/ci.sh creer      # image, plan contrôlé, apply, vérification
bash infra/ci.sh supprimer  # destruction, puis contrôle qu'il ne reste rien
```

`supprimer` exige `CONFIRMATION=SUPPRIMER` dans l'environnement. Sans cela, il s'arrête sans rien faire.

## L'état de la démo vit dans S3

Contrairement au socle, l'état de la démo est dans le bucket créé par le socle, avec un verrou. Deux déploiements lancés en même temps ne peuvent donc pas s'écraser : le second attend, puis échoue proprement.

```bash
terraform -chdir=infra/demo init \
  -backend-config="bucket=suivi-energie-demo-etat-<numéro de compte>"
```

## La supprimer

Bouton **Supprimer** avec le mot `SUPPRIMER`, sans cocher la case : l'application part, le socle reste. Utile pour redéployer sans tout refaire.

La destruction se termine par un contrôle : s'il reste la moindre ressource dans l'état, la commande échoue plutôt que d'annoncer un succès.

---

Suite : [05 — Les fichiers et l'état](05-fichiers-et-state.md) · [← Index](README.md)
