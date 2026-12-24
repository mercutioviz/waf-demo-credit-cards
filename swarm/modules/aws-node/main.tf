terraform {
  required_providers {
    aws = {
      source                = "hashicorp/aws"
      version               = "~> 5.0"
      configuration_aliases = [aws]
    }
  }
}

# A VPC per region, built rather than borrowed.
#
# The obvious shortcut is the account's default VPC, and it was the first
# attempt here. It does not survive contact: eu-west-2 in this account has no
# default VPC at all, and plenty of organisations delete them by policy. That
# failure surfaces as "no matching EC2 VPC found" during plan, which is at
# least loud, but it makes the fleet depend on an account's history rather than
# on anything this configuration states.
#
# Building one also makes all three clouds consistent, since Azure brings its
# own vnet and GCP its own network for the same reason.
data "aws_availability_zones" "available" {
  state = "available"
}

resource "aws_vpc" "node" {
  cidr_block           = "10.0.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = merge(var.tags, { Name = "${var.name_prefix}-${var.region}" })
}

resource "aws_internet_gateway" "node" {
  vpc_id = aws_vpc.node.id
  tags   = merge(var.tags, { Name = "${var.name_prefix}-${var.region}" })
}

resource "aws_subnet" "node" {
  vpc_id                  = aws_vpc.node.id
  cidr_block              = "10.0.1.0/24"
  availability_zone       = data.aws_availability_zones.available.names[0]
  map_public_ip_on_launch = true
  tags                    = merge(var.tags, { Name = "${var.name_prefix}-${var.region}" })
}

resource "aws_route_table" "node" {
  vpc_id = aws_vpc.node.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.node.id
  }

  tags = merge(var.tags, { Name = "${var.name_prefix}-${var.region}" })
}

resource "aws_route_table_association" "node" {
  subnet_id      = aws_subnet.node.id
  route_table_id = aws_route_table.node.id
}

data "aws_ami" "ubuntu" {
  most_recent = true
  owners      = ["099720109477"] # Canonical

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-arm64-server-*"]
  }
}

# Egress only. Nothing reaches these nodes, including us -- there is no SSH
# rule, because a fleet of internet-reachable hosts running attack tooling is
# not something to create for the sake of convenience. Debugging goes through
# the console's serial output.
resource "aws_security_group" "node" {
  name        = "${var.name_prefix}-${var.region}"
  description = "Tier 3 swarm node: egress only"
  vpc_id      = aws_vpc.node.id

  egress {
    description = "All outbound"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = merge(var.tags, { Name = "${var.name_prefix}-${var.region}" })
}

resource "aws_instance" "node" {
  for_each = var.nodes

  ami                         = data.aws_ami.ubuntu.id
  instance_type               = var.instance_type
  subnet_id                   = aws_subnet.node.id
  vpc_security_group_ids      = [aws_security_group.node.id]
  user_data                   = each.value.cloud_init
  user_data_replace_on_change = true

  # Auto-assigned rather than an Elastic IP. EIPs sit at a default of 5 per
  # region and would cap the fleet there for no benefit, since nothing here
  # needs the address to be stable.
  associate_public_ip_address = true

  instance_market_options {
    market_type = "spot"
    spot_options {
      spot_instance_type             = "one-time"
      instance_interruption_behavior = "terminate"
    }
  }

  # Makes the cloud-init shutdown timer a real teardown rather than a stop.
  instance_initiated_shutdown_behavior = "terminate"

  root_block_device {
    volume_size = 8
    volume_type = "gp3"
    encrypted   = true
  }

  metadata_options {
    http_tokens   = "required"
    http_endpoint = "enabled"
  }

  tags = merge(var.tags, {
    Name  = "${var.name_prefix}-${var.region}-${each.key}"
    shard = tostring(each.value.shard)
  })
}
