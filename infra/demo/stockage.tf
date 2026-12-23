resource "aws_s3_bucket" "donnees" {
  bucket        = "${local.nom}-donnees-${local.compte}"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "donnees" {
  bucket                  = aws_s3_bucket.donnees.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Les résultats d'Athena sont des copies : un jour suffit.
resource "aws_s3_bucket_lifecycle_configuration" "donnees" {
  bucket = aws_s3_bucket.donnees.id
  rule {
    id     = "resultats-athena"
    status = "Enabled"
    filter {
      prefix = "athena-resultats/"
    }
    expiration {
      days = 1
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}

resource "aws_s3_object" "reference" {
  for_each     = toset(["sites", "compteurs"])
  bucket       = aws_s3_bucket.donnees.id
  key          = "tables/${each.key}/${each.key}.csv"
  source       = "${path.module}/../../data/reference/${each.key}.csv"
  source_hash  = filemd5("${path.module}/../../data/reference/${each.key}.csv")
  content_type = "text/csv"
}

resource "aws_glue_catalog_database" "energie" {
  name = "suivi_energie_demo"
}

locals {
  tables = jsondecode(file("${path.module}/tables.json"))

  # OpenCSVSerDe accepte les virgules et guillemets des libellés, mais pas les
  # dates ISO ; LazySimpleSerDe fait l'inverse.
  serdes = {
    csv = {
      bibliotheque = "org.apache.hadoop.hive.serde2.OpenCSVSerde"
      parametres   = { separatorChar = ",", quoteChar = "\"" }
    }
    simple = {
      bibliotheque = "org.apache.hadoop.hive.serde2.lazy.LazySimpleSerDe"
      parametres   = { "field.delim" = "," }
    }
  }
}

resource "aws_glue_catalog_table" "tables" {
  for_each      = local.tables
  name          = each.key
  database_name = aws_glue_catalog_database.energie.name
  table_type    = "EXTERNAL_TABLE"

  parameters = {
    EXTERNAL                 = "TRUE"
    classification           = "csv"
    "skip.header.line.count" = "1"
  }

  storage_descriptor {
    location      = "s3://${aws_s3_bucket.donnees.id}/tables/${each.key}/"
    input_format  = "org.apache.hadoop.mapred.TextInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat"

    ser_de_info {
      serialization_library = local.serdes[each.value.serde].bibliotheque
      parameters            = local.serdes[each.value.serde].parametres
    }

    dynamic "columns" {
      for_each = each.value.colonnes
      content {
        name = columns.value[0]
        type = columns.value[1]
      }
    }
  }
}

resource "aws_athena_workgroup" "demo" {
  name          = local.nom
  force_destroy = true

  configuration {
    enforce_workgroup_configuration    = true
    publish_cloudwatch_metrics_enabled = false
    # Garde-fou de coût : 100 Mo lus au plus par requête.
    bytes_scanned_cutoff_per_query = 104857600

    result_configuration {
      output_location = "s3://${aws_s3_bucket.donnees.id}/athena-resultats/"
    }
  }
}
