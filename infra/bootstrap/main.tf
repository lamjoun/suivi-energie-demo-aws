# Socle, appliqué à la main une seule fois. Son état reste sur le poste :
# il sert à tout détruire à la fin.

variable "email_alerte" {
  description = "Adresse qui reçoit l'alerte de budget. Jamais écrite dans le dépôt."
  type        = string
  sensitive   = true
}

# L'alerte porte sur tout le compte AWS. Elle prévient, elle ne bloque rien.
resource "aws_budgets_budget" "alerte" {
  name         = "${local.nom}-alerte"
  budget_type  = "COST"
  limit_amount = "10"
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  dynamic "notification" {
    for_each = toset(["ACTUAL", "FORECASTED"])
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = 100
      threshold_type             = "PERCENTAGE"
      notification_type          = notification.value
      subscriber_email_addresses = [var.email_alerte]
    }
  }
}

resource "aws_s3_bucket" "etat" {
  bucket        = "${local.nom}-etat-${local.compte}"
  force_destroy = true
  depends_on    = [aws_budgets_budget.alerte]
}

resource "aws_s3_bucket_versioning" "etat" {
  bucket = aws_s3_bucket.etat.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_public_access_block" "etat" {
  bucket                  = aws_s3_bucket.etat.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_ecr_repository" "images" {
  name                 = local.nom
  image_tag_mutability = "IMMUTABLE"
  force_delete         = true
  depends_on           = [aws_budgets_budget.alerte]
}

resource "aws_ecr_lifecycle_policy" "images" {
  repository = aws_ecr_repository.images.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Garder les 10 dernières images"
      selection = {
        tagStatus   = "any"
        countType   = "imageCountMoreThan"
        countNumber = 10
      }
      action = { type = "expire" }
    }]
  })
}

output "bucket_etat" {
  value = aws_s3_bucket.etat.id
}

output "depot_images" {
  value = aws_ecr_repository.images.repository_url
}
