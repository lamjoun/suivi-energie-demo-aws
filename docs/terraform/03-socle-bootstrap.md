# 03 — Le socle

[← Index](README.md)

Le socle est ce qui doit exister **avant** l'application : l'alerte de budget, la mémoire de Terraform, le dépôt d'images, et l'accès que la chaîne de déploiement utilisera. Il se crée une fois, et se supprime en dernier.

## Pourquoi il est à part

L'application est déployée par une chaîne automatique. Cette chaîne a besoin d'un accès à AWS — un rôle — et cet accès fait partie du socle. Une chaîne ne peut donc pas créer proprement ce dont elle dépend pour exister : **c'est la page Streamlit qui s'en charge, depuis le poste, avec votre connexion AWS**.

Même raisonnement pour la suppression : la chaîne efface l'application, le poste efface le socle.

## Ses variables

| Variable | Obligatoire | Rôle |
|---|---|---|
| `email_alerte` | oui | l'adresse qui reçoit l'alerte de budget. Marquée `sensitive`, et **jamais écrite dans le dépôt** : elle se saisit dans la page |
| `depot_github` | oui | le dépôt autorisé à déployer, au format `proprietaire/depot` |
| `identite_depot_github` | non | l'identité du dépôt dans le jeton OIDC, si GitHub émet la forme immuable qui comporte des numéros |
| `avec_codebuild` | non, `false` | ajoute la seconde chaîne de déploiement |

La page remplit ces variables toute seule, par l'environnement (`TF_VAR_...`). À la main :

```bash
terraform -chdir=infra/bootstrap init
terraform -chdir=infra/bootstrap plan \
  -state=<chemin/hors/du/dépôt>/bootstrap.tfstate \
  -var="email_alerte=vous@example.com" \
  -var="depot_github=proprietaire/depot"
```

## Ce qu'il crée

```mermaid
flowchart TB
    B["Alerte de budget<br/>10 $/mois"]
    E[("Bucket de l'état<br/>privé, avec versions")]
    I[("Dépôt d'images<br/>10 dernières")]
    O["Fournisseur d'identité GitHub"] --> R["Rôle de déploiement"]
    R --> L["Limite des droits<br/>le maximum qu'une fonction peut recevoir"]
    CB["Projet CodeBuild<br/>optionnel"] -.-> C["Connexion GitHub<br/>à autoriser en console"]
```

Trois points méritent attention.

**L'alerte d'abord.** Elle porte sur tout le compte, pas seulement sur la démo. C'est voulu : une ressource oubliée ailleurs se verrait aussi.

**Le rôle n'accepte qu'un dépôt et qu'une branche.** La condition de confiance exige que le jeton présenté corresponde à `repo:<votre dépôt>:ref:refs/heads/main`. Une autre branche, un autre dépôt, un autre compte : refusé. Le nom d'un rôle n'est pas un secret — c'est cette condition qui protège, pas la discrétion.

**Les droits de déploiement sont bornés.** Une politique de limite fixe le maximum qu'une fonction peut recevoir, et le rôle ne peut pas modifier son propre rôle. Une chaîne compromise ne peut donc pas s'octroyer davantage.

## Le créer

Depuis la page : bouton **Créer**. S'il manque, le socle est construit d'abord ; sinon on passe directement au déploiement.

Au premier passage, la page demande l'adresse de l'alerte. Le contenu du socle suit le sélecteur **Déployer avec** : choisissez CodeBuild et sa chaîne sera construite avec le reste ; restez sur GitHub Actions et rien ne sera à autoriser en console.

La page applique le socle **ressource par ressource**, par une liste explicite. Deux conséquences utiles : une création interrompue reprend là où elle s'est arrêtée, et un plan qui voudrait supprimer quelque chose est refusé avant application.

## Le supprimer

Dans la page : écrivez `SUPPRIMER`, cochez **Supprimer aussi le socle**, validez. L'ordre est imposé — l'application d'abord, le socle ensuite — et la page vérifie qu'il ne reste rien de l'application avant de toucher au socle.

Un garde-fou en plus : si le plan de destruction contient un budget qui n'est pas celui de la démo, tout s'arrête. On ne supprime jamais l'alerte de quelqu'un d'autre.

Puis, bouton **Vérifier que tout a été supprimé** : AWS est interrogé service par service, sans passer par Terraform. Voir [07](07-exploitation-depannage.md).

## Son état est sur le poste

L'état du socle **ne vit pas dans AWS** — il ne peut pas, puisqu'il contient le bucket qui l'accueillerait. Il reste sur la machine, **hors du dépôt**, et il est indispensable pour tout supprimer.

Perdu, il laisse un socle que la page ne sait plus démonter : il faudra le reprendre avec `terraform import`, ou supprimer les ressources à la main. Voir [05](05-fichiers-et-state.md).

---

Suite : [04 — La démo](04-demo.md) · [← Index](README.md)
