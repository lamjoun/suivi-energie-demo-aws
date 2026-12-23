# Suivi énergétique sur AWS — une démo qui se crée et s'efface d'un bouton

Plusieurs sites relèvent leur consommation d'électricité. Chaque mois, un fichier CSV arrive. L'application le **contrôle**, calcule un **bilan par site**, puis répond à **onze questions** : quel site dépasse son objectif ? quel compteur consomme le plus en heures creuses ?

Tout cela tourne **sans aucun serveur allumé en permanence** : des fonctions qui démarrent à l'appel, des fichiers dans S3, du SQL par Athena. Et toute l'infrastructure est décrite en Terraform, donc elle se crée, se vérifie et **disparaît complètement** — ce qui est la seule façon honnête de faire une démo sur un compte payant.

![La page de pilotage](docs/images/page-streamlit.png)

Une page lancée sur votre poste pilote la démo de bout en bout : un bouton **Créer**, un bouton **Supprimer**, et un bouton **Vérifier que tout a été supprimé** qui interroge AWS service par service.

**Sommaire :** [Ce que ça fait](#ce-que-ça-fait) · [Démarrer](#démarrer) · [La page de pilotage](#la-page-de-pilotage) · [Ce que fait le bouton Créer](#ce-que-fait-exactement-le-bouton--créer-) · [L'architecture](#larchitecture) · [Les données](#les-données) · [Les onze questions](#les-onze-questions) · [Comment on sait que c'est juste](#comment-on-sait-que-cest-juste) · [Tests](#tests) · [Le coût](#le-coût) · [Organisation du code](#organisation-du-code) · [Pour aller plus loin](#pour-aller-plus-loin)

## Ce que ça fait

```mermaid
flowchart LR
    A["Fichier CSV du mois"] --> B{"Contrôles"}
    B -->|"valide"| C["Un bilan par site"]
    C --> D[("Tables dans S3")]
    D --> E["API : 11 questions"]
    C --> F["Fichier rangé dans traites/"]
    B -->|"une erreur suffit"| G["Fichier rangé dans rejets/<br/>avec la liste des erreurs"]
```

1. On dépose `releves-AAAA-MM.csv` dans le dépôt. L'arrivée du fichier déclenche le traitement.
2. Le fichier est contrôlé. **À la moindre erreur, il est rejeté en entier** : jamais de bilan calculé sur des données douteuses. Le compte rendu liste *toutes* les erreurs, pas seulement la première.
3. S'il est correct, les relevés sont regroupés par site puis par compteur, les bilans sont calculés, et le fichier est archivé.
4. Redéposer le même mois **remplace** ses données au lieu de les additionner.
5. On interroge ensuite par les onze questions.

**Un exemple.** En mars, le site de Lyon a trois compteurs :

| Compteur | Usage | Total (kWh) | Dont heures creuses |
|---|---|---|---|
| CH-01 | chauffage | 1 200 | 500 |
| EC-01 | éclairage | 300 | 40 |
| IT-01 | informatique | 700 | 550 |

Son bilan : **2 200 kWh**, pour un objectif de 2 500. Le chauffage consomme le plus, l'informatique consomme le plus en heures creuses.

**Ce qui fait rejeter un fichier :** un site sans nom, un site sans compteur, une consommation négative, des heures creuses supérieures au total ou négatives, un compteur inconnu, une date hors du mois, un relevé en double, une valeur non numérique.

## Démarrer

### Il vous faut

| | |
|---|---|
| **Un compte AWS** | avec de quoi créer les ressources listées plus bas. Comptez **moins d'un dollar** pour une démo complète, et lisez [Le coût](#le-coût) |
| **Python 3.13** | pour la page de pilotage et les tests |
| **Terraform 1.15+** | pour créer l'infrastructure |
| **L'AWS CLI**, connectée | la page utilise votre connexion ; rien n'est stocké dans le projet |
| **GitHub CLI** (`gh`), connectée | seulement si vous déployez avec GitHub Actions |

### Puis

```powershell
git clone <votre dépôt>
cd suivi-energie-demo-aws

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]" -r streamlit\requirements.txt

.\.venv\Scripts\python.exe -m streamlit run streamlit\app.py
```

La page s'ouvre dans le navigateur. Cliquez sur **Créer** : elle demande une adresse e-mail pour l'alerte de budget, construit ce qui manque, déploie, teste, et passe au vert. Comptez une dizaine de minutes la première fois.

Quand vous avez fini : **Supprimer**, en écrivant `SUPPRIMER`, puis **Vérifier que tout a été supprimé**.

> **Rien n'est écrit en dur.** Le dépôt autorisé à déployer est détecté depuis votre clone (ou imposé par la variable d'environnement `DEPOT_GITHUB`). L'adresse de l'alerte se saisit dans la page et **n'entre jamais dans Git**.

## La page de pilotage

Elle sert de télécommande et de vitrine. Trois parties.

**Piloter.** Les boutons **Créer** et **Supprimer**, le voyant d'état, et le sélecteur **Déployer avec**. Pendant une exécution, les étapes défilent, avec un lien vers le détail.

| Voyant | Ce qu'il dit |
|---|---|
| 🟢 | la démo répond **et** ses chiffres ont été comparés à l'oracle |
| 🔵 | la démo répond déjà, la vérification se poursuit |
| 🟠 | une exécution est en cours |
| 🔴 | la dernière tentative a échoué — le message explique quoi faire |
| ⚪ | rien n'est déployé |

Le bleu mérite un mot : une création demande une dizaine de minutes, dont les deux tiers ne déploient rien — ils *prouvent*. L'application, elle, répond au bout de trois minutes et demie. La page ouvre donc les onglets dès cet instant, tout en disant clairement que le verdict n'est pas encore tombé.

**Consulter.** Les bilans du mois et les onze questions, avec leurs paramètres. Les réponses viennent d'Athena, appelées en direct.

**Vérifier.** Le bouton **Vérifier que tout a été supprimé** interroge AWS service par service — Lambda, S3, ECR, Glue, Athena, journaux, IAM, budget, CodeBuild — **sans passer par Terraform**. C'est la différence entre « je crois avoir tout supprimé » et « j'ai vérifié » : il voit aussi ce qui aurait été créé à la main, donc jamais inscrit dans l'état Terraform. Il est en lecture seule, il ne supprime jamais rien.

### Ce que fait exactement le bouton « Créer »

Un seul clic, mais une douzaine d'étapes, réparties entre **votre poste** et **la chaîne de déploiement**. Les voici dans l'ordre, telles que la page les affiche.

```mermaid
flowchart TB
    subgraph POSTE["Sur votre poste — avec votre connexion AWS"]
        A1["1. Lire l'état du socle sur AWS"] --> A2["2. Plan Terraform du socle"]
        A2 --> A3{"3. Le plan supprime-t-il<br/>quelque chose ?"}
        A3 -->|oui| STOP["Arrêt : rien n'est appliqué"]
        A3 -->|non| A4["4. Appliquer ce plan exact"]
        A4 --> A5["5. Donner à GitHub le nom du rôle"]
        A5 --> A6["6. Déclencher la chaîne"]
    end
    A6 --> B1
    subgraph CHAINE["Dans la chaîne — GitHub Actions ou CodeBuild"]
        B1["7. Tests, sans aucun accès à AWS"] --> B2["8. Obtenir un accès temporaire"]
        B2 --> B3["9. Construire l'image, si elle manque"]
        B3 --> B4["10. Plan de la démo, puis contrôle"]
        B4 --> B5["11. Appliquer"]
        B5 --> B6["12. Vérifier contre l'oracle"]
    end
```

**Sur votre poste** — parce qu'une chaîne ne peut pas créer l'accès dont elle a besoin pour exister :

1. **L'état du socle est lu sur AWS.** Au passage, la connexion est contrôlée : mieux vaut s'arrêter tout de suite que s'interrompre au milieu.
2. **Un plan Terraform est préparé**, limité à la liste explicite des ressources du socle. Si le socle est déjà là, ce plan est vide et l'étape ne fait rien — c'est volontaire : réappliquer à chaque fois garantit que le socle correspond au code, par exemple après un changement de réglage côté GitHub.
3. **Le plan est contrôlé.** S'il contient la moindre suppression, tout s'arrête sans rien appliquer.
4. **Ce plan exact est appliqué** — pas un autre recalculé entre-temps.
5. **Le nom du rôle est donné à GitHub**, dans la variable `ROLE_AWS`. Aucun secret : juste un nom, voir [OIDC](docs/terraform/09-oidc-github-aws.md).
6. **La chaîne choisie est déclenchée.**

**Dans la chaîne** — tout vient de `infra/ci.sh`, le même script pour les deux :

7. **Les tests tournent d'abord**, et ce travail n'a **aucun accès à AWS** : tests Python, `terraform fmt`, `validate` et `test` sur le socle et la démo. Un code cassé ne touche jamais l'infrastructure.
8. **Un accès temporaire est obtenu** : jeton OIDC pour GitHub Actions, rôle de service pour CodeBuild.
9. **L'image des fonctions est construite**, étiquetée avec le début de l'identifiant du commit. Si cette étiquette est déjà publiée, rien n'est reconstruit : redéployer le même code est donc rapide.
10. **Le plan de la démo est préparé, puis contrôlé** par `scripts/controler_plan.py` : créer ne doit jamais supprimer.
11. **Le plan est appliqué.**
12. **Le résultat est vérifié** par `scripts/verifier_aws.py` : les 6 cas de référence en mode essai, le CSV de mars déposé puis traité, les 5 bilans et 17 réponses comparés à l'oracle, et le refus d'un appel non signé. Voir [Comment on sait que c'est juste](#comment-on-sait-que-cest-juste).

Comptez une dizaine de minutes la première fois, nettement moins ensuite.

Le bouton **Supprimer** suit le chemin inverse, et dans un ordre imposé : la chaîne efface l'application, la page vérifie qu'il n'en reste rien, puis — et seulement si vous cochez la case — le socle est supprimé depuis votre poste.

### Deux chaînes de déploiement, au choix

La même démo se déploie de deux façons, par le même script `infra/ci.sh`. L'intérêt est de les comparer sur un travail identique.

| | GitHub Actions | CodeBuild |
|---|---|---|
| Où ça tourne | chez GitHub | dans votre compte AWS |
| Comment il obtient l'accès | OIDC : une identité signée, contre un accès temporaire | un rôle de service |
| Préparation | aucune | une autorisation à donner une fois dans la console |
| **Clé AWS stockée** | **aucune** | **aucune** |

Le détail est dans [docs/terraform/06-ci-cd.md](docs/terraform/06-ci-cd.md). Il n'y a rien à régler : **le socle suit la chaîne choisie**. Tant que vous restez sur GitHub Actions, CodeBuild n'est pas créé et rien n'est à autoriser à la main.

## L'architecture

```mermaid
flowchart LR
    CSV["CSV du mois"] --> DEPOT

    subgraph S3["Bucket S3"]
        DEPOT["depot/"]
        TABLES["tables/"]
        TRAITES["traites/"]
        REJETS["rejets/"]
    end

    DEPOT -->|"notification"| INT["Lambda integration"]
    INT -->|"valide"| TABLES
    INT -->|"valide"| TRAITES
    INT -->|"invalide"| REJETS

    PAGE["Page Streamlit<br/>sur le poste"] --> API["Lambda api"]
    API --> ATHENA["Athena"]
    GLUE["Glue"] -.->|"colonnes"| ATHENA
    ATHENA -->|"lit"| TABLES
```

| Service | Son rôle ici |
|---|---|
| **S3** | reçoit le CSV, garde les tables, les archives et les rejets |
| **Notification S3** | prévient qu'un fichier est arrivé — limitée aux `.csv` du préfixe `depot/` |
| **Lambda `integration`** | contrôle, calcule, range |
| **Glue** | dit quelles colonnes contient chaque table |
| **Athena** | cherche dans les fichiers, en SQL, sans base de données |
| **Lambda `api`** | traduit une question en SQL et répond |
| **IAM** | donne à chacun le strict nécessaire |
| **CloudWatch** | garde les journaux sept jours |

**Il n'y a aucune base de données.** Athena lit directement les CSV rangés dans S3 ; Glue lui indique le nom et le type des colonnes. C'est ce qui permet à l'ensemble de ne rien coûter au repos.

Trois décisions évitent des ennuis classiques :

- **la notification est restreinte** au préfixe et au suffixe. La fonction écrit dans le bucket qui la déclenche : sans cette limite, elle se relancerait sans fin ;
- **un seul fichier de bilans par mois, à nom fixe** : redéposer un mois remplace au lieu d'ajouter ;
- **le traitement se rejoue sans dommage** : S3 envoie parfois deux fois le même événement.

L'API a aussi une adresse web, utilisable depuis un client HTTP : elle **refuse tout appel non signé** par un `403`, et ce refus est vérifié à chaque déploiement.

## Les données

```mermaid
erDiagram
    SITES ||--o{ COMPTEURS : "équipe"
    COMPTEURS ||--o{ RELEVES : "produit"
    SITES ||--o{ BILANS_MENSUELS : "a"
    SITES {
        string site_id PK
        string nom
        string ville
        int surface_m2
        int objectif_mensuel_kwh
    }
    COMPTEURS {
        string compteur_id PK
        string site_id FK
        string usage
        date date_pose
    }
    RELEVES {
        string compteur_id FK
        date date
        float kwh
        float kwh_heures_creuses
    }
    BILANS_MENSUELS {
        string site_id FK
        string mois
        float conso_totale_kwh
        string compteur_max_conso
        string compteur_max_heures_creuses
        string libelle
        datetime date_ingestion
    }
```

| Table | Une ligne représente | Volume |
|---|---|---|
| `sites` | un site, avec sa surface et son objectif mensuel | 5 |
| `compteurs` | un usage dans un site : chauffage, éclairage, informatique… | 12 |
| `releves` | la consommation d'un compteur sur une journée | 4 380 sur l'année |
| `bilans_mensuels` | **le résultat** : un site sur un mois | 5 par mois |

Les relevés déposés ressemblent à ceci :

```csv
compteur_id,date,kwh,kwh_heures_creuses
CH-01,2025-03-14,41.8,17.5
IT-01,2025-03-14,23.1,18.9
```

Toutes les données sont **fictives**, produites par un script à graine fixe — donc reproductibles à l'identique :

```powershell
python scripts\generer_donnees.py --annee 2025   # les 12 mois, le jeu versionné
python scripts\generer_donnees.py                # mars 2025 seulement
```

Le jeu de référence versionné couvre **les douze mois de 2025** : 4 380 relevés et 60 bilans.

## Les onze questions

Les identifiants de site sont ceux de `data/reference/sites.csv` : `LYO`, `NAN`, `LIL`, `BRE`, `MPL`.

| N° | Question | Paramètres |
|---|---|---|
| 1 | Consommation totale d'un site sur un mois | `site`, `mois` |
| 2 | Compteur qui consomme le plus sur un site | `site`, `mois` |
| 3 | Compteur qui consomme le plus en heures creuses | `site`, `mois` |
| 4 | Consommation moyenne par jour d'un compteur | `compteur`, `mois` |
| 5 | Sites qui ont dépassé leur objectif mensuel | `mois` |
| 6 | Classement des sites sur l'année | `annee` |
| 7 | Consommation au m² de chaque site | `mois` |
| 8 | Part des heures creuses par site | `mois` |
| 9 | Évolution d'un site, mois par mois | `site`, `annee` facultative |
| 10 | Répartition par usage | `mois`, `site` facultatif |
| 11 | Les 5 jours de plus forte consommation | `annee` ou `mois`, `site` facultatif |

Un mois sans données répond `404`, un paramètre manquant ou invalide répond `422`, une question inconnue répond `404`.

Les onze réponses sont du **SQL ordinaire** (`src/suivi_energie/adaptateurs/questions.py`). Le module qui les porte ne sait pas qui exécute ce SQL : il reçoit un stockage et n'utilise que `lire_lignes`. C'est ce qui permet de les tester sans AWS.

## Comment on sait que c'est juste

Une démo qui affiche des chiffres ne prouve rien tant qu'on ne sait pas d'où ils sortent. Après chaque déploiement, `scripts/verifier_aws.py` :

1. rejoue les **6 cas de référence** en appelant la fonction d'intégration en mode essai — rien n'est écrit ;
2. dépose le CSV de mars dans le dépôt et attend son traitement ;
3. compare les **5 bilans** et **17 réponses** (les 11 questions et 6 variantes) à un **oracle indépendant** ;
4. vérifie qu'un appel non signé à l'adresse de l'API reçoit bien un `403`.

L'oracle (`tests/oracle/questions.py`) recalcule les réponses **directement depuis les CSV**, avec la seule bibliothèque standard. Il ne partage ni SQL, ni Athena, ni code applicatif avec ce qu'il contrôle. Comparer Athena à l'oracle a donc un sens : une erreur de SQL apparaît, au lieu d'être recopiée des deux côtés.

Et avant tout déploiement, un contrôle refuse **tout plan de création qui contiendrait une suppression** (`scripts/controler_plan.py`). Créer ne doit jamais effacer des données au passage.

## Tests

```powershell
pytest                              # 84 tests, sans aucun accès à AWS
python scripts\lancer_cas.py        # les 6 cas de référence, en clair
terraform -chdir=infra\bootstrap test
terraform -chdir=infra\demo test
```

Les tests Python n'appellent jamais AWS : S3, Glue et Athena sont simulés, et le SQL est réellement exécuté par un moteur local, puis vérifié comme dialecte Trino. Les tests Terraform utilisent un fournisseur simulé — ils contrôlent par exemple que l'adresse de l'API n'est jamais publique, que la notification se limite aux CSV du dépôt, et que tout reste destructible.

La page de pilotage est testée elle aussi : voyants, enchaînements, confirmations, refus de supprimer un budget qui ne serait pas celui de la démo.

## Le coût

Une alerte de budget est créée **avant tout le reste** : un e-mail au-dessus de **10 $ par mois**, constatés ou prévus. Elle prévient, elle ne bloque rien.

En pratique, une démo créée, testée et supprimée dans la journée coûte **moins d'un dollar**. Ce qui se paie : le stockage conservé, les requêtes Athena (plafonnées ici à 100 Mo lus), les images gardées, les journaux (sept jours). Les fonctions ne tournent que quelques secondes.

Trois réflexes :

- supprimez la démo dès qu'elle a servi — elle se recrée en quelques minutes ;
- après destruction, utilisez le bouton de vérification : une ressource oubliée continue de se payer ;
- regardez la facture **deux ou trois jours plus tard** : AWS consolide avec du retard.

## Organisation du code

```text
src/suivi_energie/
├── coeur/          contrôles et calculs, sans dépendance externe
├── adaptateurs/    lecture des CSV et les 11 requêtes SQL
└── aws/            entrée des fonctions, intégration depuis S3, lecture par Athena
streamlit/          la page de pilotage : boutons, chaînes, vérification finale
infra/              Terraform (socle et démo) et le script des deux chaînes
scripts/            générateur de données, contrôle de plan, vérification après déploiement
tests/              tests sans AWS, et l'oracle indépendant des questions
data/reference/     le jeu annuel fictif, versionné
docs/terraform/     comment l'infrastructure est faite, et comment la dépanner
.github/workflows/  tests à chaque proposition, et les deux boutons
Dockerfile.lambda   l'image des deux fonctions
```

Le **cœur métier ne connaît ni AWS, ni SQL, ni bibliothèque web** : il reçoit des structures, il rend des lignes ou des erreurs. C'est ce qui rend les règles vérifiables sans rien déployer, et ce qui laisse les onze questions lisibles comme du SQL ordinaire.

## Pour aller plus loin

| | |
|---|---|
| [**L'infrastructure, expliquée**](docs/terraform/README.md) | les notions Terraform illustrées par ce projet, l'architecture, le socle, la démo, l'état, les deux chaînes, le dépannage, un glossaire |
| [Les notions Terraform](docs/terraform/01-concepts.md) | provider, ressource, état, plan, verrou — chaque mot avec son exemple ici |
| [Le socle](docs/terraform/03-socle-bootstrap.md) | pourquoi il est à part, ce qu'il contient, comment il s'efface |
| [Les deux chaînes](docs/terraform/06-ci-cd.md) | l'accès sans clé, la connexion GitHub, laquelle préférer |
| [Exploiter et dépanner](docs/terraform/07-exploitation-depannage.md) | les erreurs fréquentes, classées par message |

## Licence

Aucune licence n'est choisie. En attendant, tous les droits sont réservés.
