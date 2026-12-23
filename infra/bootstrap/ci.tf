# Accès des deux chaînes de déploiement, GitHub Actions et CodeBuild.
# Aucune clé : GitHub présente une identité signée, CodeBuild a un rôle de service.

variable "depot_github" {
  description = "Dépôt autorisé à déployer, au format proprietaire/depot."
  type        = string

  validation {
    condition     = can(regex("^[\\w.-]+/[\\w.-]+$", var.depot_github))
    error_message = "Format attendu : proprietaire/depot."
  }
}

variable "identite_depot_github" {
  description = <<-TEXTE
    Identité du dépôt telle qu'elle apparaît dans le jeton OIDC de GitHub.
    Vide : on utilise depot_github, ce qui convient dans la plupart des cas.
    GitHub peut aussi émettre une forme immuable, qui ajoute les numéros du
    propriétaire et du dépôt (proprietaire@12345/depot@67890) ; dans ce cas,
    la recopier ici, sinon AWS refusera le jeton.
  TEXTE
  type        = string
  default     = ""
}

variable "avec_codebuild" {
  description = <<-TEXTE
    Créer aussi la chaîne CodeBuild : projet, connexion à GitHub et journaux.
    Sans elle, seul GitHub Actions déploie, et aucune étape manuelle n'est
    nécessaire dans la console AWS.
  TEXTE
  type        = bool
  default     = false
}

locals {
  # Identité du dépôt dans le jeton OIDC : la forme immuable si elle est
  # fournie, sinon le simple proprietaire/depot.
  depot_github = coalesce(
    var.identite_depot_github, var.depot_github
  )
  url_depot_github = "https://github.com/${var.depot_github}.git"
  codebuild        = var.avec_codebuild ? 1 : 0
  url_github       = "token.actions.githubusercontent.com"
  arn_limite       = "arn:aws:iam::${local.compte}:policy/${local.nom}-limite"
  arn_donnees      = "arn:aws:s3:::${local.nom}-donnees-${local.compte}"
  arn_etat         = "arn:aws:s3:::${local.nom}-etat-${local.compte}"
  arn_depot        = "arn:aws:ecr:eu-west-3:${local.compte}:repository/${local.nom}"
  arn_glue         = "arn:aws:glue:eu-west-3:${local.compte}"
  arn_athena       = "arn:aws:athena:eu-west-3:${local.compte}:workgroup/${local.nom}"
  arn_journaux     = "arn:aws:logs:eu-west-3:${local.compte}:log-group"
  arn_journaux_cb  = "${local.arn_journaux}:/aws/codebuild/${local.nom}"
  base_glue        = replace(local.nom, "-", "_")

  # Noms exacts, jamais « suivi-energie-demo-* » : une chaîne ne doit pas
  # pouvoir modifier son propre rôle.
  fonctions      = ["integration", "api"]
  arn_fonctions  = [for f in local.fonctions : "arn:aws:lambda:eu-west-3:${local.compte}:function:${local.nom}-${f}"]
  arn_roles_demo = [for f in local.fonctions : "arn:aws:iam::${local.compte}:role/${local.nom}-${f}"]

  arn_tables = [
    "${local.arn_glue}:catalog",
    "${local.arn_glue}:database/${local.base_glue}",
    "${local.arn_glue}:table/${local.base_glue}/*",
    "${local.arn_glue}:userDefinedFunction/${local.base_glue}/*",
  ]

  # Créer, mettre à jour et supprimer infra/demo, rien d'autre.
  droits_deploiement = [
    {
      Effect   = "Allow"
      Action   = ["s3:*"]
      Resource = [local.arn_donnees, "${local.arn_donnees}/*"]
    },
    {
      Effect   = "Allow"
      Action   = ["s3:ListBucket"]
      Resource = [local.arn_etat]
    },
    {
      Effect   = "Allow"
      Action   = ["s3:GetObject", "s3:PutObject"]
      Resource = ["${local.arn_etat}/demo/terraform.tfstate"]
    },
    {
      Effect   = "Allow"
      Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
      Resource = ["${local.arn_etat}/demo/terraform.tfstate.tflock"]
    },
    {
      Effect   = "Allow"
      Action   = ["ecr:GetAuthorizationToken"]
      Resource = ["*"]
    },
    {
      Effect = "Allow"
      Action = [
        "ecr:BatchCheckLayerAvailability",
        "ecr:BatchGetImage",
        "ecr:CompleteLayerUpload",
        "ecr:DescribeImages",
        "ecr:DescribeRepositories",
        "ecr:GetDownloadUrlForLayer",
        "ecr:GetRepositoryPolicy",
        "ecr:InitiateLayerUpload",
        "ecr:ListTagsForResource",
        "ecr:PutImage",
        "ecr:SetRepositoryPolicy",
        "ecr:UploadLayerPart",
      ]
      Resource = [local.arn_depot]
    },
    {
      Effect   = "Allow"
      Action   = ["lambda:*"]
      Resource = local.arn_fonctions
    },
    {
      Effect = "Allow"
      Action = [
        "glue:BatchDeleteTable",
        "glue:CreateDatabase",
        "glue:CreateTable",
        "glue:DeleteDatabase",
        "glue:DeleteTable",
        "glue:GetDatabase",
        "glue:GetPartitionIndexes",
        "glue:GetPartitions",
        "glue:GetTable",
        "glue:GetTables",
        "glue:GetTags",
        "glue:TagResource",
        "glue:UntagResource",
        "glue:UpdateDatabase",
        "glue:UpdateTable",
      ]
      Resource = local.arn_tables
    },
    {
      Effect   = "Allow"
      Action   = ["athena:*"]
      Resource = [local.arn_athena]
    },
    {
      Effect   = "Allow"
      Action   = ["logs:DescribeLogGroups"]
      Resource = ["*"]
    },
    {
      Effect = "Allow"
      Action = [
        "logs:CreateLogGroup",
        "logs:DeleteLogGroup",
        "logs:DeleteRetentionPolicy",
        "logs:ListTagsForResource",
        "logs:PutRetentionPolicy",
        "logs:TagResource",
        "logs:UntagResource",
      ]
      Resource = flatten([for f in local.fonctions : [
        "${local.arn_journaux}:/aws/lambda/${local.nom}-${f}",
        "${local.arn_journaux}:/aws/lambda/${local.nom}-${f}:*",
      ]])
    },
    {
      Effect = "Allow"
      Action = [
        "iam:DeleteRole",
        "iam:DeleteRolePolicy",
        "iam:GetRole",
        "iam:GetRolePolicy",
        "iam:ListAttachedRolePolicies",
        "iam:ListInstanceProfilesForRole",
        "iam:ListRolePolicies",
        "iam:ListRoleTags",
        "iam:TagRole",
        "iam:UntagRole",
      ]
      Resource = local.arn_roles_demo
    },
    {
      # Sans la limite, une chaîne pourrait donner tous les droits à une Lambda.
      Effect    = "Allow"
      Action    = ["iam:CreateRole", "iam:PutRolePolicy", "iam:PutRolePermissionsBoundary"]
      Resource  = local.arn_roles_demo
      Condition = { StringEquals = { "iam:PermissionsBoundary" = local.arn_limite } }
    },
    {
      Effect    = "Allow"
      Action    = ["iam:PassRole"]
      Resource  = local.arn_roles_demo
      Condition = { StringEquals = { "iam:PassedToService" = "lambda.amazonaws.com" } }
    },
  ]

  chaines = merge({
    github = {
      confiance = {
        Effect    = "Allow"
        Action    = "sts:AssumeRoleWithWebIdentity"
        Principal = { Federated = "arn:aws:iam::${local.compte}:oidc-provider/${local.url_github}" }
        Condition = {
          StringEquals = {
            "${local.url_github}:aud" = "sts.amazonaws.com"
            "${local.url_github}:sub" = "repo:${local.depot_github}:ref:refs/heads/main"
          }
        }
      }
      droits = []
    }
    }, var.avec_codebuild ? { codebuild = {
      confiance = {
        Effect    = "Allow"
        Action    = "sts:AssumeRole"
        Principal = { Service = "codebuild.amazonaws.com" }
        Condition = {
          StringEquals = {
            "aws:SourceAccount" = local.compte
            "aws:SourceArn"     = "arn:aws:codebuild:eu-west-3:${local.compte}:project/${local.nom}"
          }
        }
      }
      droits = [
        {
          Effect   = "Allow"
          Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
          Resource = ["${local.arn_journaux_cb}:*"]
        },
        {
          Effect = "Allow"
          Action = [
            "codeconnections:GetConnection",
            "codeconnections:GetConnectionToken",
            "codeconnections:UseConnection",
          ]
          Resource = [one(aws_codeconnections_connection.github[*].arn)]
        },
      ]
  } } : {})
}

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://${local.url_github}"
  client_id_list = ["sts.amazonaws.com"]
}

# Le maximum que peuvent recevoir les deux Lambda, quoi qu'écrive infra/demo.
resource "aws_iam_policy" "limite" {
  name        = "${local.nom}-limite"
  description = "Droits maximaux des Lambda de la démo"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "s3:DeleteObject",
          "s3:GetBucketLocation",
          "s3:GetObject",
          "s3:ListBucket",
          "s3:PutObject",
        ]
        Resource = [local.arn_donnees, "${local.arn_donnees}/*"]
      },
      {
        Effect = "Allow"
        Action = [
          "athena:GetQueryExecution",
          "athena:GetQueryResults",
          "athena:StartQueryExecution",
          "athena:StopQueryExecution",
        ]
        Resource = [local.arn_athena]
      },
      {
        Effect   = "Allow"
        Action   = ["glue:GetDatabase", "glue:GetPartitions", "glue:GetTable", "glue:GetTables"]
        Resource = local.arn_tables
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = [for f in local.fonctions : "${local.arn_journaux}:/aws/lambda/${local.nom}-${f}:*"]
      },
    ]
  })
}

resource "aws_iam_role" "chaines" {
  for_each = local.chaines
  name     = "${local.nom}-${each.key}"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [each.value.confiance]
  })
  depends_on = [aws_iam_openid_connect_provider.github]
}

resource "aws_iam_role_policy" "chaines" {
  for_each = local.chaines
  name     = "deploiement"
  role     = aws_iam_role.chaines[each.key].id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = concat(local.droits_deploiement, each.value.droits)
  })
}

# Créée « en attente » : elle se termine à la main, dans la console AWS.
resource "aws_codeconnections_connection" "github" {
  count         = local.codebuild
  name          = local.nom
  provider_type = "GitHub"
}

resource "aws_cloudwatch_log_group" "codebuild" {
  count             = local.codebuild
  name              = "/aws/codebuild/${local.nom}"
  retention_in_days = 7
}

# Aucun déclenchement automatique : ce projet se lance à la main, ou depuis la
# page Streamlit quand on choisit la chaîne CodeBuild.
resource "aws_codebuild_project" "demo" {
  count          = local.codebuild
  name           = local.nom
  description    = "Créer ou supprimer la démo, comme les boutons de GitHub Actions"
  service_role   = aws_iam_role.chaines["codebuild"].arn
  source_version = "main"
  build_timeout  = 30

  source {
    type      = "GITHUB"
    location  = local.url_depot_github
    buildspec = "infra/buildspec.yml"
    auth {
      type     = "CODECONNECTIONS"
      resource = one(aws_codeconnections_connection.github[*].arn)
    }
  }

  environment {
    type            = "LINUX_CONTAINER"
    compute_type    = "BUILD_GENERAL1_SMALL"
    image           = "aws/codebuild/amazonlinux-x86_64-standard:5.0"
    privileged_mode = true # nécessaire pour construire une image Docker

    # Sans précision, il ne fait que lancer les tests.
    environment_variable {
      name  = "ACTION"
      value = "tests"
    }
    environment_variable {
      name  = "CONFIRMATION"
      value = "non"
    }
  }

  artifacts {
    type = "NO_ARTIFACTS"
  }

  logs_config {
    cloudwatch_logs {
      group_name = one(aws_cloudwatch_log_group.codebuild[*].name)
    }
  }

  depends_on = [aws_iam_role_policy.chaines]
}

output "role_github" {
  value = aws_iam_role.chaines["github"].arn
}

output "projet_codebuild" {
  description = "Nom du projet CodeBuild, vide si la chaîne n'est pas créée."
  value       = one(aws_codebuild_project.demo[*].name)
}
