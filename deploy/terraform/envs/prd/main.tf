terraform {
  backend "s3" {
    bucket         = "oncx-prd-ops-terraform-bucket-backend"
    key            = "services/prd/ingest-agent/terraform.tfstate"
    region         = "ap-northeast-2"
    dynamodb_table = "oncx-prd-ops-terraform-dynamodb-backend"
    encrypt        = true
  }

  required_version = ">= 1.6.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Environment = "prd"
      System      = "common"
      Component   = "appupdate"
      ManagedBy   = "terraform"
      Repository  = "ingest-agent"
    }
  }
}

data "terraform_remote_state" "oidc" {
  backend = "s3"
  config = {
    bucket = "oncx-prd-ops-terraform-bucket-backend"
    key    = "aws-iac/common/github-oidc/terraform.tfstate"
    region = "ap-northeast-2"
  }
}

locals {
  role_name = "oncx-prd-common-appupdate-role-ingestagent"
}

data "aws_iam_policy_document" "github_actions_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [data.terraform_remote_state.oidc.outputs.oidc_provider_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = "StringLike"
      variable = "token.actions.githubusercontent.com:sub"
      # GitHub 환경 prd의 보호 규칙(v* 태그만, 검토자 승인)을 거친 작업만 역할을 받는다.
      values   = ["repo:${var.github_org}/${var.github_repo}:environment:prd"]
    }
  }
}

resource "aws_iam_role" "github_actions" {
  name               = local.role_name
  assume_role_policy = data.aws_iam_policy_document.github_actions_assume_role.json

  tags = {
    Name = local.role_name
  }
}

data "aws_iam_policy_document" "s3_upload" {
  statement {
    sid     = "PutAppArtifacts"
    effect  = "Allow"
    actions = ["s3:PutObject"]
    resources = ["arn:aws:s3:::${var.s3_bucket}/ingest-agent/*"]
  }
}

resource "aws_iam_role_policy" "s3_upload" {
  name   = "oncx-prd-common-appupdate-policy-ingestagent"
  role   = aws_iam_role.github_actions.id
  policy = data.aws_iam_policy_document.s3_upload.json
}
