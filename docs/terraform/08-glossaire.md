# 08 — Glossaire

[← Index](README.md)

*Les mots du projet, une ligne chacun. Dans l'ordre alphabétique.*

| Mot | Définition |
|---|---|
| **apply** | la commande qui applique un plan : crée, modifie ou remplace |
| **ARN** | l'identifiant unique d'une ressource AWS, de la forme `arn:aws:service:région:compte:...` |
| **Athena** | le service qui interroge en SQL des fichiers rangés dans S3, sans base de données |
| **backend** | l'endroit où Terraform range son état : un fichier local, ou un bucket S3 |
| **bucket** | un espace de stockage S3, au nom unique dans le monde entier |
| **CloudWatch** | les journaux et les mesures ; ici, sept jours de conservation |
| **CodeBuild** | le service AWS qui exécute une chaîne de déploiement dans votre compte |
| **data** | en Terraform, une information lue sans être créée |
| **destroy** | la commande qui supprime tout ce que l'état contient |
| **ECR** | le dépôt d'images de conteneur dans AWS |
| **état (state)** | la correspondance entre ce qui est écrit et ce qui existe réellement |
| **force_destroy** | l'option qui autorise la suppression d'un bucket encore plein |
| **Glue** | le catalogue : il décrit le nom et le type des colonnes de chaque table |
| **HCL** | le langage des fichiers `.tf` |
| **IAM** | la gestion des identités et des droits |
| **import** | la commande qui fait entrer dans l'état une ressource déjà existante |
| **Lambda** | une fonction qui démarre à l'appel puis s'arrête ; facturée au temps d'exécution |
| **local** | en Terraform, une valeur calculée une fois et réutilisée |
| **mock_provider** | un fournisseur simulé, pour tester sans compte AWS |
| **OIDC** | le mécanisme par lequel GitHub prouve son identité à AWS, sans clé stockée |
| **output** | une valeur publiée après création, par exemple le nom d'un rôle |
| **plan** | la liste des changements prévus ; ne modifie rien |
| **politique de limite** | le maximum de droits qu'un rôle créé par la chaîne peut recevoir |
| **provider** | le greffon qui traduit les ressources en appels à un service |
| **remplacement** | une destruction suivie d'une recréation, notée `-/+` dans un plan |
| **ressource** | une chose à créer et à suivre, désignée par son adresse `type.nom` |
| **rôle** | une identité qu'on emprunte le temps d'une opération |
| **S3** | le stockage de fichiers d'AWS |
| **STS** | le service qui délivre les accès temporaires |
| **variable** | une valeur fournie de l'extérieur, par `-var` ou `TF_VAR_...` |
| **verrou (lock)** | l'empêchement de deux opérations simultanées sur le même état |
| **versions.tf** | le fichier qui fige les versions de Terraform et du provider |
| **workflow** | un fichier décrivant une chaîne GitHub Actions, dans `.github/workflows/` |

---

[← Index](README.md)
