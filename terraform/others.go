package main

import (
	"context"
	"net/http"

	aether "github.com/myers-byte/Aesther/sdk/go"

	"github.com/hashicorp/terraform-plugin-framework/datasource"
	hostschema "github.com/hashicorp/terraform-plugin-framework/datasource/schema"
	"github.com/hashicorp/terraform-plugin-framework/path"
	"github.com/hashicorp/terraform-plugin-framework/resource"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/int64planmodifier"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/planmodifier"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/stringplanmodifier"
	"github.com/hashicorp/terraform-plugin-framework/types"
)

var again = []planmodifier.String{stringplanmodifier.RequiresReplace()}

// --- networks --------------------------------------------------------------

type network struct{ base }

func newNetwork() resource.Resource { return &network{base{name: "network"}} }

type networkModel struct {
	Name   types.String `tfsdk:"name"`
	Rules  types.List   `tfsdk:"rules"`
	Subnet types.String `tfsdk:"subnet"`
}

func (r *network) Schema(_ context.Context, _ resource.SchemaRequest, answer *resource.SchemaResponse) {
	answer.Schema = schema.Schema{
		Description: "A private network. Nothing passes unless a rule allows it.",
		Attributes: map[string]schema.Attribute{
			"name":   schema.StringAttribute{Required: true, PlanModifiers: again},
			"rules":  schema.ListAttribute{ElementType: types.StringType, Required: true, Description: "For example \"web may reach db on tcp/5432\"."},
			"subnet": schema.StringAttribute{Computed: true, PlanModifiers: []planmodifier.String{stringplanmodifier.UseStateForUnknown()}},
		},
	}
}

type shownNetwork struct {
	Name, Subnet string
	Rules        []string
}

func (r *network) set(ctx context.Context, want *networkModel, rules []string) error {
	var now shownNetwork
	err := r.client.Do(ctx, http.MethodPost, "/api/networks/set", map[string]any{"name": want.Name.ValueString(), "rules": rules}, &now)
	want.Subnet = types.StringValue(now.Subnet)
	return err
}

func (r *network) Create(ctx context.Context, request resource.CreateRequest, answer *resource.CreateResponse) {
	var want networkModel
	answer.Diagnostics.Append(request.Plan.Get(ctx, &want)...)
	rules := words(ctx, want.Rules, &answer.Diagnostics)
	if answer.Diagnostics.HasError() || failed(&answer.Diagnostics, "The network could not be made", r.set(ctx, &want, rules)) {
		return
	}
	answer.Diagnostics.Append(answer.State.Set(ctx, want)...)
}

func (r *network) Read(ctx context.Context, request resource.ReadRequest, answer *resource.ReadResponse) {
	var have networkModel
	answer.Diagnostics.Append(request.State.Get(ctx, &have)...)
	var all struct{ Networks []shownNetwork }
	if failed(&answer.Diagnostics, "The networks could not be read", r.client.Do(ctx, http.MethodGet, "/api/networks", nil, &all)) {
		return
	}
	for _, now := range all.Networks {
		if now.Name == have.Name.ValueString() {
			have.Rules, have.Subnet = listOf(now.Rules), types.StringValue(now.Subnet)
			answer.Diagnostics.Append(answer.State.Set(ctx, have)...)
			return
		}
	}
	answer.State.RemoveResource(ctx)
}

func (r *network) Update(ctx context.Context, request resource.UpdateRequest, answer *resource.UpdateResponse) {
	var want networkModel
	answer.Diagnostics.Append(request.Plan.Get(ctx, &want)...)
	rules := words(ctx, want.Rules, &answer.Diagnostics)
	if answer.Diagnostics.HasError() || failed(&answer.Diagnostics, "The rules could not be changed", r.set(ctx, &want, rules)) {
		return
	}
	answer.Diagnostics.Append(answer.State.Set(ctx, want)...)
}

func (r *network) Delete(ctx context.Context, request resource.DeleteRequest, answer *resource.DeleteResponse) {
	var name types.String
	answer.Diagnostics.Append(request.State.GetAttribute(ctx, path.Root("name"), &name)...)
	body := map[string]any{"name": name.ValueString(), "confirmation": "REMOVE:" + name.ValueString()}
	failed(&answer.Diagnostics, "The network could not be removed", r.client.Do(ctx, http.MethodPost, "/api/networks/remove", body, nil))
}

func (r *network) ImportState(ctx context.Context, request resource.ImportStateRequest, answer *resource.ImportStateResponse) {
	resource.ImportStatePassthroughID(ctx, path.Root("name"), request, answer)
}

// --- secrets ---------------------------------------------------------------

type secret struct{ base }

func newSecret() resource.Resource { return &secret{base{name: "secret"}} }

type secretModel struct {
	Name    types.String `tfsdk:"name"`
	Value   types.String `tfsdk:"value"`
	Version types.Int64  `tfsdk:"value_version"`
	Guests  types.List   `tfsdk:"guests"`
}

func (r *secret) Schema(_ context.Context, _ resource.SchemaRequest, answer *resource.SchemaResponse) {
	answer.Schema = schema.Schema{
		Description: "A secret that only the machines you name can read.",
		Attributes: map[string]schema.Attribute{
			"name": schema.StringAttribute{Required: true, PlanModifiers: again},
			"value": schema.StringAttribute{
				Required: true, Sensitive: true, WriteOnly: true,
				Description: "Never kept in the state. Raise value_version to store a new one.",
			},
			"value_version": schema.Int64Attribute{Required: true},
			"guests":        schema.ListAttribute{ElementType: types.StringType, Required: true},
		},
	}
}

func (r *secret) put(ctx context.Context, want secretModel, value types.String, guests []string) error {
	body := map[string]any{"name": want.Name.ValueString(), "guests": guests}
	if !value.IsNull() {
		body["value"] = value.ValueString()
	}
	return r.client.Do(ctx, http.MethodPost, "/api/secrets/put", body, nil)
}

func (r *secret) Create(ctx context.Context, request resource.CreateRequest, answer *resource.CreateResponse) {
	var want, written secretModel
	answer.Diagnostics.Append(request.Plan.Get(ctx, &want)...)
	answer.Diagnostics.Append(request.Config.Get(ctx, &written)...)
	guests := words(ctx, want.Guests, &answer.Diagnostics)
	if answer.Diagnostics.HasError() || failed(&answer.Diagnostics, "The secret could not be stored", r.put(ctx, want, written.Value, guests)) {
		return
	}
	answer.Diagnostics.Append(answer.State.Set(ctx, want)...)
}

func (r *secret) Read(ctx context.Context, request resource.ReadRequest, answer *resource.ReadResponse) {
	var have secretModel
	answer.Diagnostics.Append(request.State.Get(ctx, &have)...)
	var all struct {
		Secrets []struct {
			Name   string
			Guests []string
		}
	}
	if failed(&answer.Diagnostics, "The secrets could not be read", r.client.Do(ctx, http.MethodGet, "/api/secrets", nil, &all)) {
		return
	}
	for _, now := range all.Secrets {
		if now.Name == have.Name.ValueString() {
			if !sameSet(words(ctx, have.Guests, &answer.Diagnostics), now.Guests) {
				have.Guests = listOf(now.Guests)
			}
			answer.Diagnostics.Append(answer.State.Set(ctx, have)...)
			return
		}
	}
	answer.State.RemoveResource(ctx)
}

func sameSet(a, b []string) bool {
	seen := map[string]bool{}
	for _, value := range a {
		seen[value] = true
	}
	for _, value := range b {
		if !seen[value] {
			return false
		}
	}
	return len(seen) == len(b)
}

func (r *secret) Update(ctx context.Context, request resource.UpdateRequest, answer *resource.UpdateResponse) {
	var want, have, written secretModel
	answer.Diagnostics.Append(request.Plan.Get(ctx, &want)...)
	answer.Diagnostics.Append(request.State.Get(ctx, &have)...)
	answer.Diagnostics.Append(request.Config.Get(ctx, &written)...)
	guests, value := words(ctx, want.Guests, &answer.Diagnostics), types.StringNull()
	if !want.Version.Equal(have.Version) {
		value = written.Value
	}
	if answer.Diagnostics.HasError() || failed(&answer.Diagnostics, "The secret could not be changed", r.put(ctx, want, value, guests)) {
		return
	}
	answer.Diagnostics.Append(answer.State.Set(ctx, want)...)
}

func (r *secret) Delete(ctx context.Context, request resource.DeleteRequest, answer *resource.DeleteResponse) {
	var name types.String
	answer.Diagnostics.Append(request.State.GetAttribute(ctx, path.Root("name"), &name)...)
	failed(&answer.Diagnostics, "The secret could not be deleted", r.client.Do(ctx, http.MethodPost, "/api/secrets/delete", map[string]any{"name": name.ValueString()}, nil))
}

// --- checkpoints -------------------------------------------------------------

type checkpoint struct{ base }

func newCheckpoint() resource.Resource { return &checkpoint{base{name: "checkpoint"}} }

type checkpointModel struct {
	Name    types.String `tfsdk:"name"`
	Machine types.String `tfsdk:"machine"`
	Digest  types.String `tfsdk:"digest"`
}

func (r *checkpoint) Schema(_ context.Context, _ resource.SchemaRequest, answer *resource.SchemaResponse) {
	answer.Schema = schema.Schema{
		Description: "A saved moment of a running machine, with its memory and disk.",
		Attributes: map[string]schema.Attribute{
			"name":    schema.StringAttribute{Required: true, PlanModifiers: again},
			"machine": schema.StringAttribute{Required: true, PlanModifiers: again},
			"digest":  schema.StringAttribute{Computed: true, PlanModifiers: []planmodifier.String{stringplanmodifier.UseStateForUnknown()}},
		},
	}
}

func (r *checkpoint) Create(ctx context.Context, request resource.CreateRequest, answer *resource.CreateResponse) {
	var want checkpointModel
	answer.Diagnostics.Append(request.Plan.Get(ctx, &want)...)
	var made struct{ Digest string }
	payload := map[string]any{"vm": want.Machine.ValueString(), "name": want.Name.ValueString()}
	if answer.Diagnostics.HasError() || failed(&answer.Diagnostics, "The checkpoint could not be made", r.client.RunJob(ctx, "vm_checkpoint", payload, &made)) {
		return
	}
	want.Digest = types.StringValue(made.Digest)
	answer.Diagnostics.Append(answer.State.Set(ctx, want)...)
}

func (r *checkpoint) Read(ctx context.Context, request resource.ReadRequest, answer *resource.ReadResponse) {
	var have checkpointModel
	answer.Diagnostics.Append(request.State.Get(ctx, &have)...)
	var all struct {
		Checkpoints []struct{ Name, Source, Digest string }
	}
	if failed(&answer.Diagnostics, "The checkpoints could not be read", r.client.Do(ctx, http.MethodGet, "/api/timelines", nil, &all)) {
		return
	}
	for _, now := range all.Checkpoints {
		if now.Name == have.Name.ValueString() {
			have.Machine, have.Digest = types.StringValue(now.Source), types.StringValue(now.Digest)
			answer.Diagnostics.Append(answer.State.Set(ctx, have)...)
			return
		}
	}
	answer.State.RemoveResource(ctx)
}

func (r *checkpoint) Update(context.Context, resource.UpdateRequest, *resource.UpdateResponse) {}

func (r *checkpoint) Delete(ctx context.Context, request resource.DeleteRequest, answer *resource.DeleteResponse) {
	var name types.String
	answer.Diagnostics.Append(request.State.GetAttribute(ctx, path.Root("name"), &name)...)
	body := map[string]any{"checkpoint": name.ValueString(), "confirmation": "DELETE:" + name.ValueString()}
	failed(&answer.Diagnostics, "The checkpoint could not be deleted", r.client.Do(ctx, http.MethodPost, "/api/timelines/delete", body, nil))
}

// --- guest links ---------------------------------------------------------------

type guestLink struct{ base }

func newGuestLink() resource.Resource { return &guestLink{base{name: "guest_link"}} }

type linkModel struct {
	ID     types.String `tfsdk:"id"`
	Label  types.String `tfsdk:"label"`
	Kind   types.String `tfsdk:"kind"`
	Item   types.String `tfsdk:"item"`
	Rights types.List   `tfsdk:"rights"`
	Hours  types.Int64  `tfsdk:"hours"`
	People types.Int64  `tfsdk:"people"`
	Path   types.String `tfsdk:"path"`
}

func (r *guestLink) Schema(_ context.Context, _ resource.SchemaRequest, answer *resource.SchemaResponse) {
	whole := []planmodifier.Int64{int64planmodifier.RequiresReplace()}
	same := []planmodifier.String{stringplanmodifier.UseStateForUnknown()}
	answer.Schema = schema.Schema{
		Description: "A link that opens one machine or tool to people without an account. Needs a key with the admin role.",
		Attributes: map[string]schema.Attribute{
			"id":     schema.StringAttribute{Computed: true, PlanModifiers: same},
			"label":  schema.StringAttribute{Required: true, PlanModifiers: again},
			"kind":   schema.StringAttribute{Required: true, PlanModifiers: again, Description: "vm, lab, studio or ai."},
			"item":   schema.StringAttribute{Optional: true, PlanModifiers: again, Description: "The machine or lab."},
			"rights": schema.ListAttribute{ElementType: types.StringType, Required: true, Description: "watch, use, power, copy."},
			"hours":  schema.Int64Attribute{Required: true, PlanModifiers: whole},
			"people": schema.Int64Attribute{Required: true, PlanModifiers: whole},
			"path":   schema.StringAttribute{Computed: true, Sensitive: true, PlanModifiers: same, Description: "Add this to the address your guests use."},
		},
	}
}

func (r *guestLink) Create(ctx context.Context, request resource.CreateRequest, answer *resource.CreateResponse) {
	var want linkModel
	answer.Diagnostics.Append(request.Plan.Get(ctx, &want)...)
	item := map[string]any{"kind": want.Kind.ValueString(), "id": want.Item.ValueString(), "rights": words(ctx, want.Rights, &answer.Diagnostics)}
	body := map[string]any{"label": want.Label.ValueString(), "items": []any{item}, "hours": want.Hours.ValueInt64(), "people": want.People.ValueInt64()}
	var made struct{ ID, Path string }
	if answer.Diagnostics.HasError() || failed(&answer.Diagnostics, "The link could not be made", r.client.Do(ctx, http.MethodPost, "/api/links/add", body, &made)) {
		return
	}
	want.ID, want.Path = types.StringValue(made.ID), types.StringValue(made.Path)
	answer.Diagnostics.Append(answer.State.Set(ctx, want)...)
}

func (r *guestLink) Read(ctx context.Context, request resource.ReadRequest, answer *resource.ReadResponse) {
	var id types.String
	answer.Diagnostics.Append(request.State.GetAttribute(ctx, path.Root("id"), &id)...)
	var all struct {
		Links []struct {
			ID   string
			Open bool
		}
	}
	if failed(&answer.Diagnostics, "The links could not be read", r.client.Do(ctx, http.MethodGet, "/api/access", nil, &all)) {
		return
	}
	for _, now := range all.Links {
		if now.ID == id.ValueString() && now.Open {
			return
		}
	}
	answer.State.RemoveResource(ctx) // it ended, so the next apply makes a new one
}

func (r *guestLink) Update(ctx context.Context, request resource.UpdateRequest, answer *resource.UpdateResponse) {
	answer.Diagnostics.AddError("A link cannot be changed", "Make a new one.")
}

func (r *guestLink) Delete(ctx context.Context, request resource.DeleteRequest, answer *resource.DeleteResponse) {
	var id types.String
	answer.Diagnostics.Append(request.State.GetAttribute(ctx, path.Root("id"), &id)...)
	failed(&answer.Diagnostics, "The link could not be closed", r.client.Do(ctx, http.MethodPost, "/api/links/close", map[string]any{"id": id.ValueString()}, nil))
}

// --- the computer itself --------------------------------------------------------

type host struct{ client *aether.Client }

func newHost() datasource.DataSource { return &host{} }

func (h *host) Metadata(_ context.Context, _ datasource.MetadataRequest, answer *datasource.MetadataResponse) {
	answer.TypeName = "aether_host"
}

func (h *host) Configure(_ context.Context, request datasource.ConfigureRequest, _ *datasource.ConfigureResponse) {
	if client, ok := request.ProviderData.(*aether.Client); ok {
		h.client = client
	}
}

type hostModel struct {
	Version types.String `tfsdk:"version"`
	KVM     types.Bool   `tfsdk:"kvm"`
	Threads types.Int64  `tfsdk:"threads"`
}

func (h *host) Schema(_ context.Context, _ datasource.SchemaRequest, answer *datasource.SchemaResponse) {
	answer.Schema = hostschema.Schema{
		Description: "The computer AETHER runs on.",
		Attributes: map[string]hostschema.Attribute{
			"version": hostschema.StringAttribute{Computed: true},
			"kvm":     hostschema.BoolAttribute{Computed: true, Description: "Whether machines run at full speed."},
			"threads": hostschema.Int64Attribute{Computed: true},
		},
	}
}

func (h *host) Read(ctx context.Context, _ datasource.ReadRequest, answer *datasource.ReadResponse) {
	var system struct{ Version string }
	var now struct {
		Threads      int64 `json:"cpu_count"`
		Capabilities struct{ KVM bool }
	}
	if failed(&answer.Diagnostics, "The control plane did not answer", h.client.Do(ctx, http.MethodGet, "/api/system", nil, &system)) ||
		failed(&answer.Diagnostics, "The computer could not be read", h.client.Do(ctx, http.MethodGet, "/api/host", nil, &now)) {
		return
	}
	found := hostModel{types.StringValue(system.Version), types.BoolValue(now.Capabilities.KVM), types.Int64Value(now.Threads)}
	answer.Diagnostics.Append(answer.State.Set(ctx, found)...)
}
