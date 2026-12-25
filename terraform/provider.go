package main

import (
	"context"
	"errors"
	"net/http"
	"os"

	aether "github.com/myers-byte/Aesther/sdk/go"

	"github.com/hashicorp/terraform-plugin-framework/attr"
	"github.com/hashicorp/terraform-plugin-framework/datasource"
	"github.com/hashicorp/terraform-plugin-framework/diag"
	"github.com/hashicorp/terraform-plugin-framework/provider"
	"github.com/hashicorp/terraform-plugin-framework/provider/schema"
	"github.com/hashicorp/terraform-plugin-framework/resource"
	"github.com/hashicorp/terraform-plugin-framework/types"
)

type aetherProvider struct{}

// New returns the provider.
func New() provider.Provider { return &aetherProvider{} }

func (p *aetherProvider) Metadata(_ context.Context, _ provider.MetadataRequest, answer *provider.MetadataResponse) {
	answer.TypeName = "aether"
}

func (p *aetherProvider) Schema(_ context.Context, _ provider.SchemaRequest, answer *provider.SchemaResponse) {
	answer.Schema = schema.Schema{
		Description: "Machines, networks, secrets, checkpoints and guest links of an AETHER control plane.",
		Attributes: map[string]schema.Attribute{
			"url":   schema.StringAttribute{Optional: true, Description: "The control plane, or AETHER_URL. Usually http://127.0.0.1:8787."},
			"token": schema.StringAttribute{Optional: true, Sensitive: true, Description: "An access key with the operator role (admin for guest links), or AETHER_TOKEN."},
		},
	}
}

func (p *aetherProvider) Configure(ctx context.Context, request provider.ConfigureRequest, answer *provider.ConfigureResponse) {
	var given struct {
		URL   types.String `tfsdk:"url"`
		Token types.String `tfsdk:"token"`
	}
	answer.Diagnostics.Append(request.Config.Get(ctx, &given)...)
	first := func(values ...string) string {
		for _, value := range values {
			if value != "" {
				return value
			}
		}
		return ""
	}
	client := aether.New(first(given.Token.ValueString(), os.Getenv("AETHER_TOKEN"), os.Getenv("AETHER_OPERATOR_TOKEN")))
	client.URL = first(given.URL.ValueString(), os.Getenv("AETHER_URL"), client.URL)
	answer.ResourceData, answer.DataSourceData = client, client
}

func (p *aetherProvider) Resources(context.Context) []func() resource.Resource {
	return []func() resource.Resource{newMachine, newNetwork, newSecret, newCheckpoint, newGuestLink}
}

func (p *aetherProvider) DataSources(context.Context) []func() datasource.DataSource {
	return []func() datasource.DataSource{newHost}
}

// base is what every resource shares.
type base struct {
	name   string
	client *aether.Client
}

func (b *base) Metadata(_ context.Context, _ resource.MetadataRequest, answer *resource.MetadataResponse) {
	answer.TypeName = "aether_" + b.name
}

func (b *base) Configure(_ context.Context, request resource.ConfigureRequest, _ *resource.ConfigureResponse) {
	if client, ok := request.ProviderData.(*aether.Client); ok {
		b.client = client
	}
}

func missing(err error) bool {
	var problem *aether.Error
	return errors.As(err, &problem) && problem.Status == http.StatusNotFound
}

func failed(found *diag.Diagnostics, what string, err error) bool {
	if err != nil {
		found.AddError(what, err.Error())
	}
	return found.HasError()
}

func words(ctx context.Context, list types.List, found *diag.Diagnostics) []string {
	values := []string{}
	if !list.IsNull() && !list.IsUnknown() {
		found.Append(list.ElementsAs(ctx, &values, false)...)
	}
	return values
}

func listOf(values []string) types.List {
	items := make([]attr.Value, len(values))
	for at, value := range values {
		items[at] = types.StringValue(value)
	}
	return types.ListValueMust(types.StringType, items)
}
