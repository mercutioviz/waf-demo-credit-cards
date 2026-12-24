terraform {
  required_version = ">= 1.5"

  required_providers {
    aws     = { source = "hashicorp/aws", version = "~> 5.0" }
    azurerm = { source = "hashicorp/azurerm", version = "~> 4.0" }
    google  = { source = "hashicorp/google", version = "~> 6.0" }

    # Only to satisfy Azure's insistence on an admin credential for a VM that
    # will never accept a connection. See azure.tf.
    tls = { source = "hashicorp/tls", version = "~> 4.0" }
  }
}

# Only AWS needs a provider instance per region. Azure takes `location` and GCP
# takes `zone` as a resource attribute, so a single provider of each reaches
# every region and their nodes for_each cleanly. AWS puts the region on the
# provider, and Terraform cannot for_each a provider, so the four instances are
# written out longhand and the module is called once per alias.
#
# Changing the number of AWS regions therefore means editing this file as well
# as the variable. That is the whole cost of the asymmetry, and it is the
# reason aws_regions validates its own length.
provider "aws" {
  alias  = "r0"
  region = var.aws_regions[0]
}

provider "aws" {
  alias  = "r1"
  region = var.aws_regions[1]
}

provider "aws" {
  alias  = "r2"
  region = var.aws_regions[2]
}

provider "aws" {
  alias  = "r3"
  region = var.aws_regions[3]
}

provider "azurerm" {
  features {}
  resource_provider_registrations = "none"
}

provider "google" {}
