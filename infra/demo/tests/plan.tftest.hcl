# Plan simulé, sans compte AWS : terraform test
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
}

variables {
  version_image = "test"
}

run "demo" {
  command = plan

  assert {
    condition     = aws_lambda_function_url.api.authorization_type == "AWS_IAM"
    error_message = "L'URL ne doit jamais être publique."
  }
  assert {
    condition = (
      aws_s3_bucket_notification.depot.lambda_function[0].filter_prefix == "depot/" &&
      aws_s3_bucket_notification.depot.lambda_function[0].filter_suffix == ".csv"
    )
    error_message = "La notification doit se limiter aux CSV de depot/."
  }
  assert {
    condition     = aws_s3_bucket.donnees.force_destroy && aws_athena_workgroup.demo.force_destroy
    error_message = "La démo doit pouvoir être détruite."
  }
  assert {
    condition     = length(aws_glue_catalog_table.tables) == 4
    error_message = "Quatre tables sont attendues."
  }
}
