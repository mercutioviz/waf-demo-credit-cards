# Four explicit module calls, one per aliased provider. See the note in
# versions.tf: Terraform cannot for_each a provider, so this is the one cloud
# whose regions are written out longhand.

locals {
  aws_by_region = {
    for region in var.aws_regions : region => {
      for node in local.aws_nodes : tostring(node.ordinal) => {
        shard      = local.shard_of[node.key]
        cloud_init = local.cloud_init[node.key]
      } if node.region == region
    }
  }
}

module "aws_r0" {
  source    = "./modules/aws-node"
  providers = { aws = aws.r0 }

  region        = var.aws_regions[0]
  nodes         = local.aws_by_region[var.aws_regions[0]]
  instance_type = var.aws_instance_type
  name_prefix   = var.name_prefix
  tags          = local.tags
}

module "aws_r1" {
  source    = "./modules/aws-node"
  providers = { aws = aws.r1 }

  region        = var.aws_regions[1]
  nodes         = local.aws_by_region[var.aws_regions[1]]
  instance_type = var.aws_instance_type
  name_prefix   = var.name_prefix
  tags          = local.tags
}

module "aws_r2" {
  source    = "./modules/aws-node"
  providers = { aws = aws.r2 }

  region        = var.aws_regions[2]
  nodes         = local.aws_by_region[var.aws_regions[2]]
  instance_type = var.aws_instance_type
  name_prefix   = var.name_prefix
  tags          = local.tags
}

module "aws_r3" {
  source    = "./modules/aws-node"
  providers = { aws = aws.r3 }

  region        = var.aws_regions[3]
  nodes         = local.aws_by_region[var.aws_regions[3]]
  instance_type = var.aws_instance_type
  name_prefix   = var.name_prefix
  tags          = local.tags
}
