variable "version_image" {
  description = "Étiquette de l'image à déployer, déjà présente dans ECR."
  type        = string
}

data "aws_ecr_repository" "images" {
  name = local.nom
}

locals {
  arn_bucket = aws_s3_bucket.donnees.arn
  arn_glue   = "arn:aws:glue:eu-west-3:${local.compte}"

  fonctions = {
    integration = {
      memoire = 1024
      droits = [
        # Sans ListBucket, un objet absent répondrait 403 au lieu de 404.
        { Effect = "Allow", Action = ["s3:ListBucket"], Resource = [local.arn_bucket] },
        {
          Effect = "Allow"
          Action = ["s3:GetObject"]
          Resource = [
            "${local.arn_bucket}/depot/*",
            "${local.arn_bucket}/tables/sites/*",
            "${local.arn_bucket}/tables/compteurs/*",
          ]
        },
        {
          Effect = "Allow"
          Action = ["s3:PutObject"]
          Resource = [
            "${local.arn_bucket}/tables/releves/*",
            "${local.arn_bucket}/tables/bilans_mensuels/*",
            "${local.arn_bucket}/traites/*",
            "${local.arn_bucket}/rejets/*",
          ]
        },
        { Effect = "Allow", Action = ["s3:DeleteObject"], Resource = ["${local.arn_bucket}/depot/*"] },
      ]
    }
    api = {
      memoire = 512
      droits = [
        {
          Effect = "Allow"
          Action = [
            "athena:StartQueryExecution",
            "athena:GetQueryExecution",
            "athena:GetQueryResults",
            "athena:StopQueryExecution",
          ]
          Resource = [aws_athena_workgroup.demo.arn]
        },
        {
          Effect = "Allow"
          Action = ["glue:GetDatabase", "glue:GetTable", "glue:GetTables", "glue:GetPartitions"]
          Resource = [
            "${local.arn_glue}:catalog",
            "${local.arn_glue}:database/${aws_glue_catalog_database.energie.name}",
            "${local.arn_glue}:table/${aws_glue_catalog_database.energie.name}/*",
          ]
        },
        { Effect = "Allow", Action = ["s3:ListBucket", "s3:GetBucketLocation"], Resource = [local.arn_bucket] },
        {
          Effect   = "Allow"
          Action   = ["s3:GetObject"]
          Resource = ["${local.arn_bucket}/tables/*", "${local.arn_bucket}/athena-resultats/*"]
        },
        { Effect = "Allow", Action = ["s3:PutObject"], Resource = ["${local.arn_bucket}/athena-resultats/*"] },
      ]
    }
  }
}

# Déclarés ici pour disparaître avec le reste à la destruction.
resource "aws_cloudwatch_log_group" "fonctions" {
  for_each          = local.fonctions
  name              = "/aws/lambda/${local.nom}-${each.key}"
  retention_in_days = 7
}

resource "aws_iam_role" "fonctions" {
  for_each = local.fonctions
  name     = "${local.nom}-${each.key}"
  # Créée par le socle : le maximum que ces rôles peuvent recevoir.
  permissions_boundary = "arn:aws:iam::${local.compte}:policy/${local.nom}-limite"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "fonctions" {
  for_each = local.fonctions
  name     = "acces"
  role     = aws_iam_role.fonctions[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(each.value.droits, [{
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
      Resource = ["${aws_cloudwatch_log_group.fonctions[each.key].arn}:*"]
    }])
  })
}

resource "aws_lambda_function" "fonctions" {
  for_each      = local.fonctions
  function_name = "${local.nom}-${each.key}"
  role          = aws_iam_role.fonctions[each.key].arn
  package_type  = "Image"
  image_uri     = "${data.aws_ecr_repository.images.repository_url}:${var.version_image}"
  architectures = ["x86_64"]
  memory_size   = each.value.memoire
  timeout       = 60

  image_config {
    command = ["suivi_energie.aws.fonctions.${each.key}"]
  }

  environment {
    variables = {
      BUCKET_DONNEES = aws_s3_bucket.donnees.id
      BASE_GLUE      = aws_glue_catalog_database.energie.name
      GROUPE_ATHENA  = aws_athena_workgroup.demo.name
    }
  }

  depends_on = [aws_iam_role_policy.fonctions]
}

resource "aws_lambda_permission" "depot" {
  statement_id   = "notification-s3"
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.fonctions["integration"].function_name
  principal      = "s3.amazonaws.com"
  source_arn     = aws_s3_bucket.donnees.arn
  source_account = local.compte
}

# Limitée à depot/ : la fonction écrit ailleurs dans ce même bucket, et ne doit
# jamais se relancer elle-même.
resource "aws_s3_bucket_notification" "depot" {
  bucket = aws_s3_bucket.donnees.id

  lambda_function {
    lambda_function_arn = aws_lambda_function.fonctions["integration"].arn
    events              = ["s3:ObjectCreated:*"]
    filter_prefix       = "depot/"
    filter_suffix       = ".csv"
  }

  depends_on = [aws_lambda_permission.depot, aws_s3_object.reference]
}

# Pour Postman. Seul un appel signé par une identité autorisée du compte passe.
resource "aws_lambda_function_url" "api" {
  function_name      = aws_lambda_function.fonctions["api"].function_name
  authorization_type = "AWS_IAM"
}

output "bucket_donnees" {
  value = aws_s3_bucket.donnees.id
}

output "url_api" {
  value = aws_lambda_function_url.api.function_url
}

output "fonctions" {
  value = { for nom, fonction in aws_lambda_function.fonctions : nom => fonction.function_name }
}
