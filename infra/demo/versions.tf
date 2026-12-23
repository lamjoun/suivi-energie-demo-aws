terraform {
  required_version = ">= 1.15"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.23"
    }
  }

  # Le nom du bucket vient du socle : terraform init -backend-config="bucket=..."
  backend "s3" {
    key          = "demo/terraform.tfstate"
    region       = "eu-west-3"
    use_lockfile = true
  }
}

provider "aws" {
  region = "eu-west-3"

  default_tags {
    tags = { projet = "suivi-energie-demo" }
  }
}

data "aws_caller_identity" "courant" {}

locals {
  nom    = "suivi-energie-demo"
  compte = data.aws_caller_identity.courant.account_id
}
