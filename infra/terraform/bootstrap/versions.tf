terraform {
  required_version = ">= 1.11.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.69"
    }
  }

  # Lần đầu chạy với state local; sau đó chuyển state vào bucket vừa tạo:
  #   terraform init -migrate-state -backend-config=../backend.hcl -backend-config="key=bootstrap/terraform.tfstate"
  # (bỏ comment khối backend dưới trước khi chạy lệnh trên). Xem docs/deployment/aws/bootstrap.md.
  # backend "s3" {}
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project   = "cai"
      Stack     = "bootstrap"
      ManagedBy = "terraform"
    }
  }
}
