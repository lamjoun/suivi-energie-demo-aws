# 09 — OIDC : comment GitHub se connecte à AWS sans clé

[← Index](README.md)

GitHub Actions doit créer des ressources dans votre compte AWS. Il lui faut donc un accès. La solution évidente — créer une clé AWS et la coller dans les secrets du dépôt — est aussi la plus mauvaise : cette clé est permanente, elle se copie, elle se lit dans un journal mal filtré, et le jour où elle fuit, elle vaut pour toujours.

**OIDC remplace la clé par une preuve d'identité à usage unique.** GitHub ne détient aucun secret AWS. Il présente un papier signé qui dit « je suis l'exécution du dépôt X, sur la branche Y » ; AWS vérifie la signature, regarde si ce porteur figure sur sa liste, et prête un accès de quelques minutes.

## L'image du badge visiteur

| Dans un immeuble | Ici |
|---|---|
| Vous présentez votre carte d'identité | GitHub présente un **jeton signé** décrivant l'exécution |
| L'accueil vérifie qu'elle est authentique | AWS vérifie la **signature** auprès de GitHub |
| L'accueil consulte la liste des personnes attendues | AWS compare le jeton à la **condition de confiance** du rôle |
| On vous remet un badge valable une heure | AWS délivre un **accès temporaire** |
| Le badge ne sort pas de l'immeuble | L'accès expire tout seul, rien à révoquer |

Personne ne vous a donné de clé de l'immeuble. C'est toute l'idée.

## Les trois pièces que Terraform crée

```mermaid
flowchart TB
    F["Fournisseur d'identité<br/>token.actions.githubusercontent.com"]
    F --> R["Rôle suivi-energie-demo-github<br/>+ condition de confiance"]
    R --> P["Droits : ce que le rôle peut faire"]
    R --> L["Politique de limite :<br/>le maximum qu'il peut déléguer"]
```

**1. Le fournisseur d'identité** (`aws_iam_openid_connect_provider.github`) dit à AWS : « les jetons signés par `token.actions.githubusercontent.com` sont authentiques, et je n'accepte que ceux dont le destinataire est `sts.amazonaws.com` ». C'est la seule chose qui rend GitHub reconnaissable par votre compte.

**2. Le rôle** (`aws_iam_role.chaines["github"]`) est l'identité que GitHub emprunte. Sa **condition de confiance** est le cœur du dispositif :

```hcl
Condition = {
  StringEquals = {
    "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
    "token.actions.githubusercontent.com:sub" = "repo:${local.depot_github}:ref:refs/heads/main"
  }
}
```

Traduction : *« j'accepte un jeton si, et seulement si, il dit venir de ce dépôt précis, sur la branche main, et qu'il m'est destiné. »* Un autre dépôt, une autre branche, un fork de votre projet : refusé. Même quelqu'un qui connaîtrait le nom du rôle ne peut rien en faire — il lui faudrait faire émettre par GitHub un jeton portant *votre* dépôt, ce que GitHub ne fera jamais.

**3. Les droits**, et la **politique de limite** qui plafonne ce que ce rôle peut déléguer aux fonctions qu'il crée. Un rôle compromis ne peut donc pas s'octroyer davantage que ce plafond, ni modifier son propre rôle.

## Le dialogue, concrètement

```mermaid
sequenceDiagram
    participant W as Workflow GitHub
    participant G as Serveur de jetons GitHub
    participant S as AWS STS
    participant I as IAM
    participant T as Terraform

    Note over W: permissions: id-token: write
    W->>G: donne-moi un jeton pour l'audience sts.amazonaws.com
    G-->>W: JWT signé { iss, aud, sub, repository, ref, … }
    W->>S: AssumeRoleWithWebIdentity(rôle, ce jeton)
    S->>G: quelle est ta clé publique de signature ?
    G-->>S: les clés (JWKS)
    S->>S: signature valide ? jeton non expiré ?
    S->>I: le sub et l'aud satisfont-ils la condition du rôle ?
    alt tout correspond
        I-->>S: oui
        S-->>W: clé, secret et jeton de session, valables ~1 h
        W->>T: Terraform agit avec cet accès
    else une seule chose cloche
        I-->>S: non
        S-->>W: Not authorized to perform sts:AssumeRoleWithWebIdentity
    end
```

Trois détails qui comptent :

- **`permissions: id-token: write`** doit figurer dans le job. Sans cette ligne, GitHub refuse d'émettre le jeton — et l'erreur ne parle pas d'AWS du tout ;
- **le jeton ne quitte jamais la machine d'exécution** et vit quelques minutes. Ce n'est pas un secret à stocker ;
- **rien n'est enregistré côté GitHub** sinon le nom du rôle, dans une variable `ROLE_AWS` que la page pose à la création du socle. Un nom de rôle n'est pas un secret : c'est la condition de confiance qui protège.

## Ce que contient le jeton

GitHub signe un JWT dont voici les champs utiles :

| Champ | Exemple | À quoi il sert |
|---|---|---|
| `iss` | `https://token.actions.githubusercontent.com` | qui l'a émis — doit correspondre au fournisseur |
| `aud` | `sts.amazonaws.com` | à qui il est destiné — empêche de le rejouer ailleurs |
| `sub` | `repo:proprietaire/depot:ref:refs/heads/main` | **qui demande** — c'est ce que la condition compare |
| `repository`, `ref`, `workflow` | | le détail, utilisable pour des conditions plus fines |
| `exp` | | l'expiration, quelques minutes |

Le `sub` est la pièce décisive. Sa forme change selon le déclencheur :

| Déclenchement | `sub` |
|---|---|
| poussée ou lancement manuel sur `main` | `repo:prop/depot:ref:refs/heads/main` |
| une proposition de modification | `repo:prop/depot:pull_request` |
| un environnement nommé | `repo:prop/depot:environment:production` |

Ce projet n'autorise que la première forme. C'est pourquoi le workflow de tests, lui, n'a **aucun accès à AWS** : déclenché sur une proposition de modification, son jeton ne correspondrait pas — et il n'en demande même pas.

## Le piège de l'identité immuable

Voici un cas réel, rencontré en déployant ce projet. Tout était correct — fournisseur créé, condition exacte, `id-token: write` présent — et AWS refusait obstinément :

```
Could not assume role with OIDC:
Not authorized to perform sts:AssumeRoleWithWebIdentity
```

L'explication : GitHub peut émettre le `sub` sous une **forme immuable**, qui remplace les noms par des numéros internes :

```text
forme habituelle :  repo:proprietaire/depot:ref:refs/heads/main
forme immuable   :  repo:proprietaire@12345678/depot@87654321:ref:refs/heads/main
```

Pourquoi ? Parce qu'un nom de compte ou de dépôt peut être **renommé**, et qu'un autre peut alors reprendre l'ancien nom. Les numéros, eux, ne se réattribuent jamais : l'autorisation ne peut pas changer de destinataire à votre insu. C'est plus sûr — mais la condition écrite avec les noms ne correspond plus.

Ce réglage se lit :

```bash
gh api repos/<prop>/<depot>/actions/oidc/customization/sub
```

```json
{
  "use_default": true,
  "use_immutable_subject": true,
  "sub_claim_prefix": "repo:proprietaire@12345678/depot@87654321"
}
```

**La page le fait pour vous** : avant de créer le socle, elle demande à GitHub quelle forme il émet, et passe la bonne valeur à Terraform (`identite_depot_github`). Vous n'avez rien à saisir. Et si vous appliquez Terraform à la main, la variable est là pour ça.

C'est une illustration de quelque chose de plus général : **la condition de confiance doit décrire le jeton tel qu'il est émis, pas tel qu'on l'imagine.** En cas de doute, lisez le réglage plutôt que de deviner.

## Vérifier, quand ça ne marche pas

```bash
# Ce que le rôle exige exactement
aws iam get-role --role-name suivi-energie-demo-github \
  --query 'Role.AssumeRolePolicyDocument'

# Le fournisseur est-il là, avec la bonne audience ?
aws iam list-open-id-connect-providers

# Quelle forme de sub GitHub émet-il ?
gh api repos/<prop>/<depot>/actions/oidc/customization/sub
```

Les causes, par ordre de fréquence :

| Symptôme | Cause | Remède |
|---|---|---|
| refus juste après la création du socle | IAM n'a pas fini de propager | attendre deux minutes, relancer |
| refus persistant | `sub` immuable, ou mauvaise branche | relancer **Créer** : la page réapplique le socle avec la bonne forme |
| « Unable to get ACTIONS_ID_TOKEN_REQUEST_URL » | `id-token: write` manque | l'ajouter aux permissions du job |
| refus sur une proposition de modification | normal, et voulu | ces exécutions n'ont pas accès à AWS |

## Et CodeBuild ?

CodeBuild n'a pas besoin de tout cela : il tourne **déjà dans votre compte**, avec un rôle de service attaché au projet. Il n'a rien à prouver. En échange, il doit lire le dépôt, et c'est là qu'intervient une connexion GitHub à autoriser une fois à la main. Chaque approche déplace la difficulté : OIDC demande de décrire précisément qui l'on accepte, CodeBuild demande un accord manuel initial. Voir [06](06-ci-cd.md).

---

Suite : [Exploiter et dépanner](07-exploitation-depannage.md) · [← Index](README.md)
