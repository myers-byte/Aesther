# Terraform provider

Machines, networks, secrets, checkpoints and guest links as Terraform or OpenTofu resources.

| Resource | What it is |
|---|---|
| `aether_machine` | A whole machine. Memory and processors change in place; a new system makes a new machine |
| `aether_network` | A private network and its rules |
| `aether_secret` | Encrypted, handed only to the machines you name. The value is write-only and never in the state |
| `aether_checkpoint` | A saved moment of a running machine |
| `aether_guest_link` | A link that opens one machine or tool until it ends |

[examples/main.tf](examples/main.tf) uses all five. The provider is not in the public registry, so build it and tell Terraform where it is:

```bash
cd terraform && go build -o ~/go/bin/terraform-provider-aether .
cat > ~/.terraformrc <<EOF
provider_installation {
  dev_overrides { "myers-byte/aether" = "$HOME/go/bin" }
  direct {}
}
EOF
export AETHER_URL=http://127.0.0.1:8787 AETHER_TOKEN=aek_…   # Access keys, role operator; admin for guest links
terraform plan && terraform apply
```

`scripts/check-terraform.sh` applies, changes, imports and destroys real resources with OpenTofu, and runs in CI.
