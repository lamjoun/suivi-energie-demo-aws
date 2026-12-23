# Plan simulé, sans compte AWS : terraform test
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
}

variables {
  email_alerte = "alerte@example.com"
  depot_github = "proprietaire/suivi-energie-demo-aws"
}

run "socle" {
  command = plan

  assert {
    condition     = aws_budgets_budget.alerte.limit_amount == "10"
    error_message = "L'alerte doit être à 10 $."
  }
  assert {
    condition     = aws_s3_bucket.etat.force_destroy && aws_ecr_repository.images.force_delete
    error_message = "Le socle doit pouvoir être détruit."
  }
  assert {
    condition = (
      jsondecode(aws_iam_role.chaines["github"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"]
      == "repo:proprietaire/suivi-energie-demo-aws:ref:refs/heads/main"
    )
    error_message = "Seule la branche main du dépôt indiqué peut déployer."
  }
}

# Par défaut, aucune ressource CodeBuild : pas d'étape manuelle en console.
run "sans_codebuild" {
  command = plan

  assert {
    condition     = length(aws_codebuild_project.demo) == 0
    error_message = "CodeBuild ne doit pas être créé sans l'avoir demandé."
  }
  assert {
    condition = (
      length(aws_codeconnections_connection.github) == 0
      && length(aws_cloudwatch_log_group.codebuild) == 0
      && !contains(keys(aws_iam_role.chaines), "codebuild")
    )
    error_message = "Ni connexion, ni journaux, ni rôle CodeBuild attendus."
  }
}

run "avec_codebuild" {
  command = plan

  variables {
    avec_codebuild = true
  }

  assert {
    condition     = one(aws_codebuild_project.demo[*].source[0].location) == "https://github.com/proprietaire/suivi-energie-demo-aws.git"
    error_message = "CodeBuild doit lire le dépôt indiqué."
  }
  assert {
    condition     = contains(keys(aws_iam_role.chaines), "codebuild")
    error_message = "Le rôle de service CodeBuild est attendu."
  }
}

# La forme immuable du jeton OIDC, quand GitHub l'émet avec les numéros.
run "identite_immuable" {
  command = plan

  variables {
    identite_depot_github = "proprietaire@42/suivi-energie-demo-aws@1337"
  }

  assert {
    condition = (
      jsondecode(aws_iam_role.chaines["github"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"]
      == "repo:proprietaire@42/suivi-energie-demo-aws@1337:ref:refs/heads/main"
    )
    error_message = "L'identité immuable doit être reprise telle quelle."
  }
}
