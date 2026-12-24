# Roadmap

What exists is in the [feature matrix](FEATURE-MATRIX.md). This is the order for what does not, and what each step waits for. A step is done when its test passes on the hardware named here.

| Phase | Next | Accept when | Needs |
|---|---|---|---|
| 1 Foundation | Disk copy moved out of the checkpoint pause | A 4 GiB guest pauses for under 0.5 s | An NVMe disk |
| | Windows guest tested | It installs, copies and rewinds | Your licence |
| | Plugins; Kubernetes operator; Terraform provider | Their own tests pass in CI | |
| | Benchmarks against other platforms | Published with scripts to repeat them | One dedicated server |
| 2 Confidential | SEV-SNP or TDX guest with attestation | A changed guest is refused its secrets | An EPYC 7003 or newer, or a 5th-generation Xeon |
| | Policy digest inside the attestation | A changed policy fails it | The same |
| 3 Immersive | GPU passthrough, then a streamed desktop | Under 40 ms from input to picture | A second GPU |
| | Headset support | Under 20 ms | A headset |
| 4 Together | Live migration, then failover | A guest moves with under 1 s of silence; no guest ever runs twice | Two computers |
| | Proofs of the microkernel's memory code | Kani passes in CI | |

People are needed too: a second maintainer, and a reviewer who did not build this.
