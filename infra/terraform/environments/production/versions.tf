terraform {
  required_version = ">= 1.11.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.69"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.7"
    }
  }

  # Bucket/khóa ở ../../backend.hcl (tạo từ backend.hcl.example sau bootstrap):
  #   terraform init -backend-config=../../backend.hcl -backend-config="key=production/terraform.tfstate"
  backend "s3" {}
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project     = "cai"
      Environment = "production"
      ManagedBy   = "terraform"
    }
  }
}
