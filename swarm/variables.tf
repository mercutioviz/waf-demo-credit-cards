variable "target" {
  description = "Base URL of the checkout under attack, e.g. https://secure.pay.democuda.org"
  type        = string
}

variable "lab_secret" {
  description = "Must match the target lab's LAB_SECRET, or every card returns code 05"
  type        = string
  sensitive   = true
}

variable "lab_domains" {
  description = "Target allowlist enforced by labcards.guard_target() on every node"
  type        = string
  default     = ".democuda.org"
}

variable "card_count" {
  description = "Size of the WHOLE dump. Each node tests card_count / total nodes."
  type        = number
  default     = 480
}

variable "seed" {
  description = "Shared RNG seed. Every node must use the same one or the slices overlap."
  type        = number
  default     = 11
}

variable "rate" {
  description = "Requests per second PER NODE. Aggregate is this times the node count."
  type        = number
  default     = 0.2
}

variable "cards_per_session" {
  description = "Cards per cookie jar before a node rotates its identity"
  type        = number
  default     = 5
}

variable "ttl_minutes" {
  description = "Minutes until a node shuts itself down. Stops the attack, not the bill."
  type        = number
  default     = 90

  validation {
    condition     = var.ttl_minutes >= 5 && var.ttl_minutes <= 1440
    error_message = "ttl_minutes must be between 5 and 1440."
  }
}

variable "repo_url" {
  description = "Public clone URL the nodes pull the attack scripts from"
  type        = string
  default     = "https://github.com/mercutioviz/waf-demo-credit-cards.git"
}

variable "name_prefix" {
  description = "Prefix on every resource name, so a shared account stays legible"
  type        = string
  default     = "waf-cc-swarm"
}

variable "nodes_per_region" {
  description = "Nodes in each region of each cloud. Three clouds x four regions x this."
  type        = number
  default     = 2

  validation {
    condition     = var.nodes_per_region >= 1 && var.nodes_per_region <= 3
    error_message = "nodes_per_region must be 1-3; above 3 exceeds the zone letters a-c."
  }
}

# --- AWS --------------------------------------------------------------------

variable "aws_regions" {
  description = "Exactly four, because versions.tf declares four aliased providers"
  type        = list(string)
  default     = ["us-east-1", "eu-west-2", "ap-southeast-1", "sa-east-1"]

  validation {
    condition     = length(var.aws_regions) == 4
    error_message = "aws_regions must hold exactly four regions; add a provider alias in versions.tf to change that."
  }
}

variable "aws_instance_type" {
  description = "Graviton, and not available in every region. Check before adding one."
  type        = string
  default     = "t4g.nano"
}

# --- Azure ------------------------------------------------------------------

variable "azure_regions" {
  type    = list(string)
  default = ["eastus", "westeurope", "southeastasia", "brazilsouth"]
}

variable "azure_resource_group" {
  description = "Pre-existing group the principal is scoped to. Terraform never creates it."
  type        = string
}

variable "azure_vm_size" {
  type    = string
  default = "Standard_B1s"
}

# --- GCP --------------------------------------------------------------------

variable "gcp_regions" {
  type    = list(string)
  default = ["us-central1", "europe-west2", "asia-northeast1", "australia-southeast1"]
}

variable "gcp_machine_type" {
  type    = string
  default = "e2-micro"
}

variable "tls_insecure" {
  description = <<-DESC
    Pass --insecure to the nodes, for a lab running TLS_MODE=internal where
    Caddy issues from its own local CA. Unnecessary for a real certificate,
    and the failure without it is all-or-nothing: every node fails TLS and the
    fleet reports error:conn across the board.
  DESC
  type        = bool
  default     = false
}
