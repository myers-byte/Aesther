package main

import (
	"context"
	"encoding/json"
	"net/http"
	"reflect"
	"time"

	"github.com/hashicorp/terraform-plugin-framework/diag"
	"github.com/hashicorp/terraform-plugin-framework/path"
	"github.com/hashicorp/terraform-plugin-framework/resource"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/booldefault"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/int64default"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/int64planmodifier"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/listplanmodifier"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/planmodifier"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/stringplanmodifier"
	"github.com/hashicorp/terraform-plugin-framework/types"
)

type machine struct{ base }

func newMachine() resource.Resource { return &machine{base{name: "machine"}} }

type machineModel struct {
	Name     types.String `tfsdk:"name"`
	OS       types.String `tfsdk:"os"`
	Image    types.String `tfsdk:"image"`
	Memory   types.Int64  `tfsdk:"memory_mib"`
	CPUs     types.Int64  `tfsdk:"cpus"`
	Disk     types.Int64  `tfsdk:"disk_gib"`
	SSHKey   types.String `tfsdk:"ssh_key"`
	Packages types.List   `tfsdk:"packages"`
	Run      types.List   `tfsdk:"run"`
	Features types.String `tfsdk:"features"`
	Policy   types.String `tfsdk:"policy"`
	Running  types.Bool   `tfsdk:"running"`
	Digest   types.String `tfsdk:"digest"`
	From     types.String `tfsdk:"made_from"`
}

func (r *machine) Schema(_ context.Context, _ resource.SchemaRequest, answer *resource.SchemaResponse) {
	text := func(about string, again bool) schema.StringAttribute {
		found := schema.StringAttribute{Optional: true, Description: about}
		if again {
			found.PlanModifiers = []planmodifier.String{stringplanmodifier.RequiresReplace()}
		}
		return found
	}
	list := func(about string) schema.ListAttribute {
		return schema.ListAttribute{
			ElementType: types.StringType, Optional: true, Description: about,
			PlanModifiers: []planmodifier.List{listplanmodifier.RequiresReplace()},
		}
	}
	number := func(about string, usual int64) schema.Int64Attribute {
		return schema.Int64Attribute{Optional: true, Computed: true, Default: int64default.StaticInt64(usual), Description: about}
	}
	disk := number("Size of its disk.", 20)
	disk.PlanModifiers = []planmodifier.Int64{int64planmodifier.RequiresReplace()}
	kept := func(about string) schema.StringAttribute {
		return schema.StringAttribute{Computed: true, Description: about}
	}
	answer.Schema = schema.Schema{
		Description: "A virtual machine. Changing its system, disk or first-start commands makes a new one.",
		Attributes: map[string]schema.Attribute{
			"name": schema.StringAttribute{
				Required: true, Description: "Lower-case letters, digits and dashes.",
				PlanModifiers: []planmodifier.String{stringplanmodifier.RequiresReplace()},
			},
			"os":         text("A system from the catalogue, such as debian. Give this or image.", true),
			"image":      text("A stored image, sha256:….", true),
			"memory_mib": number("Memory in MiB.", 2048),
			"cpus":       number("Processors.", 2),
			"disk_gib":   disk,
			"ssh_key":    text("A public key that may sign in.", true),
			"packages":   list("Packages installed at the first start."),
			"run":        list("Shell commands run once, at the first start."),
			"features":   text("Guest features, as jsonencode({…}).", false),
			"policy":     text("A policy: sealed, offline, sandbox, or jsonencode({…}).", false),
			"running": schema.BoolAttribute{
				Optional: true, Computed: true, Default: booldefault.StaticBool(true), Description: "Whether it runs.",
			},
			"digest":    kept("The fingerprint of this description and its image."),
			"made_from": kept("The image its disk started as."),
		},
	}
}

func (r *machine) describe(ctx context.Context, want machineModel, found *diag.Diagnostics) map[string]any {
	spec := map[string]any{
		"name": want.Name.ValueString(), "memory_mib": want.Memory.ValueInt64(), "cpus": want.CPUs.ValueInt64(),
		"disk_gib": want.Disk.ValueInt64(), "packages": words(ctx, want.Packages, found), "run": words(ctx, want.Run, found),
		"ssh_key": want.SSHKey.ValueString(),
	}
	for name, value := range map[string]types.String{"os": want.OS, "image": want.Image} {
		if !value.IsNull() {
			spec[name] = value.ValueString()
		}
	}
	for name, value := range map[string]types.String{"features": want.Features, "policy": want.Policy} {
		if value.IsNull() {
			continue
		}
		var given any
		if err := json.Unmarshal([]byte(value.ValueString()), &given); err != nil {
			if name == "features" {
				found.AddAttributeError(path.Root(name), "This is not JSON", err.Error())
			}
			given = value.ValueString() // the name of a ready-made policy
		}
		spec[name] = given
	}
	return spec
}

func (r *machine) apply(ctx context.Context, want *machineModel, found *diag.Diagnostics) {
	spec := r.describe(ctx, *want, found)
	if found.HasError() {
		return
	}
	ctx, cancel := context.WithTimeout(ctx, time.Hour)
	defer cancel()
	var made struct{ Digest, Image string }
	if failed(found, "The machine could not be made", r.client.RunJob(ctx, "machine_up", map[string]any{"machine": spec}, &made)) {
		return
	}
	if !want.Running.ValueBool() && failed(found, "The machine could not be stopped", r.client.Guest(ctx, want.Name.ValueString(), "stop", nil, nil)) {
		return
	}
	want.Digest, want.From = types.StringValue(made.Digest), types.StringValue(made.Image)
}

func (r *machine) Create(ctx context.Context, request resource.CreateRequest, answer *resource.CreateResponse) {
	var want machineModel
	if answer.Diagnostics.Append(request.Plan.Get(ctx, &want)...); answer.Diagnostics.HasError() {
		return
	}
	var kept struct{ Machines map[string]any }
	if failed(&answer.Diagnostics, "The control plane did not answer", r.client.Do(ctx, http.MethodGet, "/api/machines", nil, &kept)) {
		return
	}
	if _, taken := kept.Machines[want.Name.ValueString()]; taken {
		answer.Diagnostics.AddError("The name is taken", "Import the machine, or choose another name.")
		return
	}
	r.apply(ctx, &want, &answer.Diagnostics)
	if !answer.Diagnostics.HasError() {
		answer.Diagnostics.Append(answer.State.Set(ctx, want)...)
	}
}

func (r *machine) Read(ctx context.Context, request resource.ReadRequest, answer *resource.ReadResponse) {
	var have machineModel
	if answer.Diagnostics.Append(request.State.Get(ctx, &have)...); answer.Diagnostics.HasError() {
		return
	}
	var kept struct {
		Machines map[string]struct {
			Image string
			Spec  struct {
				OS, Image     *string
				Memory        int64  `json:"memory_mib"`
				Disk          int64  `json:"disk_gib"`
				SSHKey        string `json:"ssh_key"`
				CPUs          int64
				Packages, Run []string
				Features      map[string]any
				Policy        any
			}
		}
	}
	if failed(&answer.Diagnostics, "The machines could not be read", r.client.Do(ctx, http.MethodGet, "/api/machines", nil, &kept)) {
		return
	}
	now, there := kept.Machines[have.Name.ValueString()]
	if !there {
		answer.State.RemoveResource(ctx)
		return
	}
	guests, err := r.client.Guests(ctx)
	if failed(&answer.Diagnostics, "The machines could not be read", err) {
		return
	}
	for _, guest := range guests {
		if guest.ID == have.Name.ValueString() {
			have.Running = types.BoolValue(guest.Status != "stopped")
		}
	}
	spec := now.Spec
	have.OS, have.Image, have.From = types.StringPointerValue(spec.OS), types.StringPointerValue(spec.Image), types.StringValue(now.Image)
	have.Memory, have.CPUs, have.Disk = types.Int64Value(spec.Memory), types.Int64Value(spec.CPUs), types.Int64Value(spec.Disk)
	if spec.SSHKey != "" || !have.SSHKey.IsNull() {
		have.SSHKey = types.StringValue(spec.SSHKey)
	}
	// An empty list and none at all mean the same, so what was written stays as it was written.
	if len(spec.Packages) > 0 || !have.Packages.IsNull() {
		have.Packages = listOf(spec.Packages)
	}
	if len(spec.Run) > 0 || !have.Run.IsNull() {
		have.Run = listOf(spec.Run)
	}
	have.Features = sameJSON(have.Features, spec.Features, len(spec.Features) == 0)
	have.Policy = sameJSON(have.Policy, spec.Policy, spec.Policy == nil)
	answer.Diagnostics.Append(answer.State.Set(ctx, have)...)
}

// sameJSON keeps the text as it was written if it still means the same.
func sameJSON(written types.String, now any, empty bool) types.String {
	var before any
	if err := json.Unmarshal([]byte(written.ValueString()), &before); err != nil {
		before = written.ValueString()
	}
	text, _ := json.Marshal(now)
	var plain any
	_ = json.Unmarshal(text, &plain)
	if reflect.DeepEqual(before, plain) || (empty && written.IsNull()) {
		return written
	}
	if name, ready := plain.(string); ready {
		return types.StringValue(name)
	}
	if _, named := before.(string); named && !written.IsNull() {
		return written // a ready-made policy is stored as the rules it stands for
	}
	if empty {
		return types.StringNull()
	}
	return types.StringValue(string(text))
}

func (r *machine) Update(ctx context.Context, request resource.UpdateRequest, answer *resource.UpdateResponse) {
	var want machineModel
	if answer.Diagnostics.Append(request.Plan.Get(ctx, &want)...); answer.Diagnostics.HasError() {
		return
	}
	// Sizes and features take effect at a start.
	if failed(&answer.Diagnostics, "The machine could not be stopped", r.client.Guest(ctx, want.Name.ValueString(), "stop", nil, nil)) {
		return
	}
	r.apply(ctx, &want, &answer.Diagnostics)
	if !answer.Diagnostics.HasError() {
		answer.Diagnostics.Append(answer.State.Set(ctx, want)...)
	}
}

func (r *machine) Delete(ctx context.Context, request resource.DeleteRequest, answer *resource.DeleteResponse) {
	var name types.String
	answer.Diagnostics.Append(request.State.GetAttribute(ctx, path.Root("name"), &name)...)
	err := r.client.Guest(ctx, name.ValueString(), "stop", nil, nil)
	if err == nil {
		err = r.client.Guest(ctx, name.ValueString(), "erase", map[string]any{"confirmation": "ERASE:" + name.ValueString()}, nil)
	}
	if !missing(err) {
		failed(&answer.Diagnostics, "The machine could not be erased", err)
	}
}

func (r *machine) ImportState(ctx context.Context, request resource.ImportStateRequest, answer *resource.ImportStateResponse) {
	resource.ImportStatePassthroughID(ctx, path.Root("name"), request, answer)
}
