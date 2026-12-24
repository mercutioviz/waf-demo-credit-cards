# A GCP VPC is global and its subnets are regional, so one network covers every
# region. It is a custom network rather than the project's default precisely
# because the default carries permissive allow rules -- default-allow-ssh among
# them -- that would apply to these nodes. A custom network with no ingress
# rules denies inbound outright while leaving egress open.

locals {
  gcp_node_map   = { for node in local.gcp_nodes : node.key => node }
  gcp_region_map = { for index, region in var.gcp_regions : region => index }
}

resource "google_compute_network" "swarm" {
  name                    = "${var.name_prefix}-net"
  auto_create_subnetworks = false
}

resource "google_compute_subnetwork" "node" {
  for_each = local.gcp_region_map

  name          = "${var.name_prefix}-${each.key}"
  region        = each.key
  network       = google_compute_network.swarm.id
  ip_cidr_range = "10.${each.value + 40}.0.0/24"
}

resource "google_compute_instance" "node" {
  for_each = local.gcp_node_map

  name         = "${var.name_prefix}-${replace(each.key, "_", "-")}"
  machine_type = var.gcp_machine_type
  zone         = each.value.zone
  labels       = merge(local.tags, { shard = tostring(local.shard_of[each.key]) })

  scheduling {
    provisioning_model = "SPOT"
    preemptible        = true
    automatic_restart  = false
    # The node shuts itself down on its own timer; nothing should bring it back.
    instance_termination_action = "DELETE"
  }

  boot_disk {
    initialize_params {
      image = "ubuntu-os-cloud/ubuntu-2404-lts-amd64"
      size  = 10
      type  = "pd-standard"
    }
  }

  network_interface {
    subnetwork = google_compute_subnetwork.node[each.value.region].id

    # Empty block means an ephemeral external address, which is what we want:
    # a reserved one would be another resource to leak if teardown is missed.
    access_config {}
  }

  # No service account attached. These nodes call no Google API, so there is
  # nothing for one to authorise -- and that is why the Terraform principal
  # does not need roles/iam.serviceAccountUser.
  metadata = {
    user-data = local.cloud_init[each.key]
  }
}
