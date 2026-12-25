// The Terraform and OpenTofu provider for AETHER.
package main

import (
	"context"
	"flag"
	"log"

	"github.com/hashicorp/terraform-plugin-framework/providerserver"
)

func main() {
	debug := flag.Bool("debug", false, "wait for a debugger")
	flag.Parse()
	options := providerserver.ServeOpts{Address: "registry.terraform.io/myers-byte/aether", Debug: *debug}
	if err := providerserver.Serve(context.Background(), New, options); err != nil {
		log.Fatal(err)
	}
}
