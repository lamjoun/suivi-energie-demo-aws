# 06 — Les deux chaînes de déploiement

[← Index](README.md)

La démo peut être déployée de deux façons, **au choix dans la page**. Les deux font exactement le même travail, par le même script `infra/ci.sh`. L'intérêt est de les comparer sur une tâche identique.

```mermaid
flowchart LR
    P["Page Streamlit"] -->|"au choix"| G["GitHub Actions"]
    P -->|"au choix"| C["CodeBuild"]
    G --> S["infra/ci.sh"]
    C --> S
    S --> AWS["Terraform → AWS"]
```

## Ce qu'elles partagent

| | |
|---|---|
| le script | `infra/ci.sh tests \| creer \| supprimer` |
| les tests | les mêmes, avant tout déploiement |
| le contrôle du plan | une création ne supprime jamais |
| la vérification | comparaison à l'oracle après déploiement |
| **aucune clé AWS stockée** | dans les deux cas |

## Ce qui les distingue

| | GitHub Actions | CodeBuild |
|---|---|---|
| Où ça tourne | chez GitHub | dans votre compte AWS |
| Comment il obtient l'accès | **OIDC** : il présente une identité signée, AWS la vérifie et prête un accès temporaire | un **rôle de service** attaché au projet |
| Comment il lit le code | il l'a déjà | par une **connexion GitHub**, à autoriser une fois en console |
| Dans le socle | toujours | seulement si vous la choisissez |
| Préparation | aucune | une autorisation manuelle, une fois |

## GitHub Actions : l'accès sans clé

Plutôt que de stocker une clé AWS chez GitHub — qui fuirait un jour — GitHub présente un **jeton signé** décrivant qui il est : quel dépôt, quelle branche, quel workflow. AWS vérifie la signature et, si la condition de confiance correspond, prête un accès temporaire de quelques minutes.

La condition est stricte :

```text
token.actions.githubusercontent.com:sub = repo:<votre dépôt>:ref:refs/heads/main
```

Un autre dépôt, une autre branche, un fork : refusé. Le nom du rôle est visible et ce n'est pas un problème : sans jeton valide pour **ce** dépôt, il ne sert à rien.

Côté dépôt, une seule variable est nécessaire, `ROLE_AWS`, posée automatiquement à la création du socle. Aucun secret.

> Le dialogue complet entre GitHub et AWS — ce que contient le jeton, ce qu'AWS vérifie, et pourquoi un refus arrive parfois alors que tout semble juste — est détaillé dans [09 — OIDC, GitHub et AWS](09-oidc-github-aws.md).

Trois workflows, et leurs garde-fous :

| Fichier | Rôle | Protection |
|---|---|---|
| `tests.yml` | tests à chaque proposition de modification | **aucun accès à AWS** |
| `creer.yml` | créer, déployer, vérifier | branche `main`, déclenchement manuel |
| `supprimer.yml` | supprimer | branche `main`, confirmation obligatoire |

Les actions externes sont épinglées à un identifiant de commit exact, pas à une étiquette mouvante : une version ne peut pas changer sous vos pieds. Un test le vérifie.

## CodeBuild : déjà dans AWS

CodeBuild tourne dans le compte : il n'a donc rien à prouver, son rôle de service suffit. En revanche il doit **lire le dépôt**, et c'est là qu'intervient la connexion.

Terraform la crée **« en attente »** : seul le propriétaire du compte GitHub peut donner l'accord, et cela ne s'automatise pas. Une fois, dans la console AWS :

> *CodePipeline → Paramètres → Connexions → la connexion du projet → « Mettre à jour la connexion en attente » → autoriser.*

Le plus simple est d'y aller directement : `https://<région>.console.aws.amazon.com/codesuite/settings/connections`. La page affiche de toute façon un bouton qui ouvre cette adresse, et refuse de lancer CodeBuild tant que la connexion n'est pas disponible.

Vérification en ligne de commande :

```bash
aws codeconnections list-connections --provider-type-filter GitHub
```

Tant qu'elle n'est pas disponible, la page le signale et le déploiement par CodeBuild échouerait à la lecture du dépôt.

Le projet tourne en mode privilégié, nécessaire pour construire l'image des fonctions, et sa variable `ACTION` dit quoi faire :

```yaml
phases:
  build:
    commands:
      - if [ "$ACTION" = "creer" ]; then bash infra/ci.sh tests; fi
      - bash infra/ci.sh "$ACTION"
```

## Comment la page déclenche une chaîne

La page n'a aucun accès privilégié : elle utilise votre `gh`, déjà connecté. Tout tient en une commande.

```bash
gh workflow run creer.yml --repo <proprietaire/depot> --ref main
gh workflow run supprimer.yml --repo … --ref main --raw-field confirmation=SUPPRIMER
```

`gh` traduit cela en `POST /repos/{owner}/{repo}/actions/workflows/{fichier}/dispatches`. Ce qui rend ce déclenchement possible, c'est la déclaration `on: workflow_dispatch` en tête du workflow — sans elle, pas de bouton.

Avant d'envoyer quoi que ce soit, trois refus :

| Refus | Pourquoi |
|---|---|
| suppression sans le mot `SUPPRIMER` exact | une destruction ne se déclenche pas par inadvertance |
| une exécution est déjà en cours | **l'état est relu chez GitHub à cet instant** : une autre fenêtre a pu lancer entre-temps |
| la variable `ROLE_AWS` manque | la chaîne n'aurait aucun accès à AWS ; elle est posée par le bouton Créer |

Le suivi n'est ensuite que de la lecture :

```bash
gh run list --repo … --branch main --event workflow_dispatch --limit 20 \
   --json databaseId,workflowName,status,conclusion,createdAt,updatedAt,url
gh run view <numéro> --repo … --json jobs
```

Le filtre `--event workflow_dispatch` écarte les tests lancés par une proposition de modification, et le nom affiché du workflow dit quel bouton l'a déclenché.

Un détail explique un comportement visible : GitHub met quelques secondes à montrer une exécution qu'on vient de demander. La page mémorise donc la demande et affiche « demande envoyée » pendant ce laps de temps — sinon elle semblerait n'avoir rien fait, et vous recliqueriez.

GitHub pose enfin ses propres garde-fous, indépendants de la page : `concurrency: group: aws` et `if: github.ref == 'refs/heads/main'`. Même sans passer par la page, deux déploiements ne peuvent pas se chevaucher.

**Pour CodeBuild**, la même méthode fait un `start_build` en passant la variable `ACTION`. Les deux chaînes offrent exactement les mêmes opérations à la page, qui ignore donc laquelle agit.

## Choisir, dans la page

Le sélecteur **Déployer avec** bascule d'une chaîne à l'autre. Chacune garde son propre avancement, et la page suit les étapes en direct dans les deux cas, avec un lien vers le détail — l'exécution chez GitHub, ou les journaux CloudWatch.

Si vous choisissez CodeBuild alors que le socle n'en contient pas, la page vous le dit : cliquez sur **Créer**, et le socle sera complété sans toucher au reste. Rien d'autre à régler — et ce qui existe déjà n'est jamais retiré au passage, même si vous revenez ensuite à GitHub Actions.

## Ce qui a été vérifié sur un vrai compte

Les deux chaînes ont été exercées dans les deux sens, sur un vrai compte :

| Chemin | Résultat mesuré |
|---|---|
| GitHub Actions — créer et tester | 9 min 31, les cinq contrôles passés contre l'oracle |
| GitHub Actions — supprimer | 42 s |
| CodeBuild — créer et tester | 9 min 06, les mêmes cinq contrôles passés |
| CodeBuild — supprimer | 45 s, `Destroy complete! Resources: 22 destroyed.` |

Dans chaque cas, la suppression de l'application laisse le socle intact — c'est ce qui permet de recréer sans tout reconstruire. Le socle, lui, ne se supprime que depuis le poste : il contient l'état Terraform, qu'une chaîne ne peut pas effacer sous ses propres pieds.

## Ce que la comparaison a donné

Les deux chaînes ayant exécuté le même script sur le même commit, voici les durées mesurées — création complète, tests compris, dépôt d'images vide au départ dans les deux cas.

| | GitHub Actions | CodeBuild |
|---|---|---|
| **Total** | **9 min 31** | **9 min 58** |
| Installer Python et lancer les tests | 49 s | 78 s |
| Contrôles Terraform, sans AWS | ~35 s | 24 s |
| Ouvrir l'état dans S3 | 12 s | 8 s |
| **Construire et pousser l'image** | **52 s** | **24 s** |
| Plan Terraform | 8 s | 85 s |
| Appliquer | 66 s | 60 s |
| **Vérifier contre l'oracle** | **5 min 01** | **4 min 32** |

Trois choses à en retenir.

**La vitesse ne départage pas.** Une demi-minute d'écart sur dix minutes : le choix se fait sur d'autres critères.

**La moitié du temps est l'attente de la vérification** — déposer le CSV, laisser la fonction le traiter, interroger Athena. Cette part ne dépend pas de la chaîne. Vouloir accélérer le déploiement en changeant d'outil serait donc se tromper de cible.

**Là où CodeBuild gagne vraiment, c'est l'envoi de l'image** : deux fois plus rapide, parce qu'il est dans la même région qu'ECR quand GitHub pousse depuis l'extérieur. Sur un projet où les images sont grosses ou fréquentes, cet écart-là compte. L'écart inverse sur le plan Terraform, mesuré une seule fois, ressemble davantage à de la variance réseau qu'à une différence de fond.

## Lequel préférer

**GitHub Actions** pour commencer, et c'est le choix par défaut : rien à autoriser à la main, l'historique des exécutions est lisible à côté du code, et l'accès temporaire par OIDC est le modèle le plus sûr.

**CodeBuild** quand le code ne doit pas quitter le compte AWS, quand les images sont lourdes, ou quand la construction demande des ressources qu'un exécuteur public n'offre pas. Prix de cette indépendance : une autorisation manuelle au début, et des journaux à lire dans la console plutôt que sur la page du dépôt.

Les deux restent disponibles dans la page, précisément pour qu'on puisse refaire cette comparaison sur son propre compte.

---

Suite : [07 — Exploiter et dépanner](07-exploitation-depannage.md) · [← Index](README.md)
