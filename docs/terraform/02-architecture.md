# 02 — Ce que Terraform construit

[← Index](README.md)

Le besoin tient en trois lignes : un fichier CSV arrive chaque mois, on le contrôle et on calcule un bilan par site, puis on interroge les données. Le tout **sans serveur allumé en permanence**.

## L'image du guichet

| Dans un guichet | Sur AWS | Son rôle ici |
|---|---|---|
| la boîte aux lettres | **S3** | recevoir le CSV, garder les tables |
| la sonnette | **notification S3** | prévenir qu'un fichier est arrivé |
| l'employé qui contrôle | **Lambda `integration`** | vérifier, calculer, ranger |
| le catalogue | **Glue** | dire quelles colonnes contient chaque table |
| l'archiviste | **Athena** | chercher dans les fichiers, en SQL |
| l'employé qui répond | **Lambda `api`** | traduire une question, répondre |
| les badges | **IAM** | donner à chacun le strict nécessaire |
| le cahier | **CloudWatch** | garder les journaux sept jours |

Une **Lambda** démarre quand on l'appelle, puis s'arrête. On ne paie que pendant qu'elle travaille.

## Vue d'ensemble

```mermaid
flowchart LR
    CSV["CSV du mois"] --> DEPOT

    subgraph S3["Bucket S3 des données"]
        DEPOT["depot/"]
        TABLES["tables/"]
        TRAITES["traites/"]
        REJETS["rejets/"]
    end

    DEPOT -->|"notification"| INT["Lambda integration"]
    INT -->|"fichier valide"| TABLES
    INT -->|"fichier valide"| TRAITES
    INT -->|"au moins une erreur"| REJETS

    PAGE["Page Streamlit<br/>sur le poste"] --> API["Lambda api"]
    API --> ATHENA["Athena"]
    GLUE["Glue"] -.->|"colonnes"| ATHENA
    ATHENA -->|"lit"| TABLES
```

Il n'y a **aucune base de données** : Athena lit directement les CSV rangés dans S3, et Glue lui indique le nom et le type des colonnes.

## Un fichier arrive

```mermaid
sequenceDiagram
    participant U as Utilisateur
    participant S as S3
    participant L as Lambda integration
    U->>S: dépose releves-2025-03.csv dans depot/
    S->>L: notification
    L->>S: lit le CSV, les sites et les compteurs
    L->>L: contrôle, puis calcule les bilans
    alt fichier valide
        L->>S: écrit les relevés et les bilans du mois
        L->>S: range le CSV dans traites/
    else au moins une erreur
        L->>S: écrit la liste des erreurs dans rejets/
        L->>S: range le CSV dans rejets/
    end
```

Trois choix d'infrastructure évitent des ennuis bien connus :

- **la notification est limitée au préfixe `depot/` et au suffixe `.csv`.** La fonction écrit dans le bucket qui la déclenche : sans cette limite, elle se relancerait elle-même sans fin ;
- **un seul fichier de bilans par mois, à nom fixe.** Déposer deux fois le même mois remplace les données au lieu de les additionner ;
- **le traitement peut être rejoué.** S3 envoie parfois deux fois le même événement : un second passage ne fabrique rien de plus.

## On pose une question

```mermaid
sequenceDiagram
    participant P as Page Streamlit
    participant A as Lambda api
    participant Q as Athena
    participant S as S3
    P->>A: question 1, site LYO, mois 2025-03
    A->>Q: requête SQL
    Q->>S: lit les fichiers de tables/
    S-->>Q: lignes
    Q-->>A: résultat
    A-->>P: 3763.4 kWh
```

La page appelle la fonction directement, avec la connexion AWS du poste. L'API a aussi une adresse web, pour un client comme Postman : elle **refuse tout appel non signé** par un `403`, et ce refus est vérifié à chaque déploiement.

## L'inventaire

**Socle** — `infra/bootstrap`

| Ressource | Rôle |
|---|---|
| alerte de budget | un e-mail au-dessus de 10 $ par mois, constaté ou prévu ; elle prévient, elle ne bloque rien |
| bucket de l'état + ses réglages | la mémoire de la démo ; privé, avec versions |
| dépôt d'images + sa règle de rétention | l'image des fonctions ; les dix dernières sont gardées |
| fournisseur d'identité, rôles, droits | l'accès des chaînes de déploiement, sans aucune clé |
| *(au choix)* projet CodeBuild, sa connexion, ses journaux | la seconde chaîne — voir [06](06-ci-cd.md) |

L'alerte est créée **avant** le reste : on ne veut pas découvrir une dépense après coup.

**Démo** — `infra/demo`

| Ressource | Nombre | Rôle |
|---|---|---|
| bucket des données et ses réglages | 4 | dépôt, traités, rejets, tables ; privé ; notification restreinte |
| fichiers de référence | 2 | les sites et les compteurs |
| base et tables Glue | 5 | la description des quatre tables |
| groupe de travail Athena | 1 | les requêtes, plafonnées à 100 Mo lus |
| fonctions Lambda | 2 | intégration et API |
| rôles et droits | 4 | un rôle par fonction, limité à ce qu'elle utilise |
| journaux | 2 | conservés sept jours |
| autorisation S3 → Lambda | 1 | déclenche l'intégration à chaque dépôt |
| adresse de l'API | 1 | signature obligatoire |

## Où est le code

| Élément | Fichier |
|---|---|
| contrôles et calculs | `src/suivi_energie/coeur/bilans.py` |
| les 11 questions en SQL | `src/suivi_energie/adaptateurs/questions.py` |
| entrée des deux fonctions | `src/suivi_energie/aws/fonctions.py` |
| intégration depuis S3 | `src/suivi_energie/aws/integration.py` |
| lecture par Athena | `src/suivi_energie/aws/athena.py` |
| image des fonctions | `Dockerfile.lambda` |
| bucket, tables, Athena | `infra/demo/stockage.tf` |
| fonctions, droits, notification | `infra/demo/fonctions.tf` |

Le cœur métier ne connaît ni AWS ni SQL : il reçoit des structures, il rend des lignes ou des erreurs. C'est ce qui rend les règles vérifiables sans rien déployer.

---

Suite : [03 — Le socle](03-socle-bootstrap.md) · [← Index](README.md)
