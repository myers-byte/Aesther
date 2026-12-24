terraform {
  required_providers {
    aether = { source = "myers-byte/aether" }
  }
}

provider "aether" {} # reads AETHER_URL and AETHER_TOKEN

resource "aether_network" "shop" {
  name  = "shop"
  rules = ["web may reach db on tcp/5432"]
}

resource "aether_secret" "password" {
  name          = "db-password"
  value         = var.password
  value_version = 1
  guests        = ["db"]
}

resource "aether_machine" "db" {
  name       = "db"
  os         = "debian"
  memory_mib = 2048
  packages   = ["postgresql"]
  features   = jsonencode({ private_network = aether_network.shop.name })
}

resource "aether_checkpoint" "fresh" {
  name       = "db-fresh"
  machine    = aether_machine.db.name
}

resource "aether_guest_link" "trainee" {
  label  = "For the trainee"
  kind   = "vm"
  item   = aether_machine.db.name
  rights = ["watch", "use"]
  hours  = 8
  people = 1
}

variable "password" {
  type      = string
  sensitive = true
}

output "trainee" {
  value     = aether_guest_link.trainee.path
  sensitive = true
}
