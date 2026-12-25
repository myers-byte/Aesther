"""Every technology asked of AETHER, with a label that says what has been shown. docs/FEATURE-MATRIX.md is made from it.

HW: seen working on the real hardware it is for. TEST: an automated test runs the real thing. PARTIAL: some of it
works; the text says what is missing. UNVERIFIED: written, but nobody has run it where it matters. SPEC: not built.
"""

LABELS = {
    "HW": "VERIFIED-HW",
    "TEST": "VERIFIED-TEST",
    "PARTIAL": "PARTIAL",
    "UNVERIFIED": "UNVERIFIED",
    "SPEC": "SPEC-ONLY",
}
SERVER = "needs a server with this hardware"

# (area, technology, label, what was shown or what is missing)
PROGRAM = [
    # --- the machine over time ---
    (
        "Time",
        "Ask in plain words what happened to a guest",
        "PARTIAL",
        "Search over the guides and each guest's history is tested and always works; a written answer needs a local model",
    ),
    (
        "Time",
        "Second-by-second trace ring for each guest",
        "TEST",
        "Processor, memory and disk of every guest, once a second for ten minutes; tests/test_services.py",
    ),
    (
        "Time",
        "Checkpoint pause under half a second",
        "PARTIAL",
        "0.4 to 9 seconds measured on KVM with 2 GiB guests: memory and disk are copied while it is paused",
    ),
    (
        "Time",
        "Branch, fork, rewind and promote a whole running machine",
        "TEST",
        "scripts/timeline-acceptance.py; eleven operating systems in operating-systems.yml",
    ),
    (
        "Time",
        "Merge and cherry-pick between branches",
        "SPEC",
        "Two running memories cannot be merged safely in general. Promote takes one branch whole",
    ),
    (
        "Time",
        "Signed, tamper-evident history of every guest",
        "TEST",
        "One ledger holds the audit trail, guest history, lineage, policies and usage; tests/test_ledger.py",
    ),
    (
        "Time",
        "Public transparency log for that history",
        "PARTIAL",
        "Signed heads can be kept elsewhere and prove a rewrite; no public log receives them",
    ),
    (
        "Time",
        "Timelines across hosts",
        "PARTIAL",
        "Checkpoints move between paired machines; not tried with a live guest on two physical computers",
    ),
    (
        "Time",
        "Lineage: what came from which image, and where it is",
        "TEST",
        "/api/lineage; also answers for erased guests, on one host",
    ),
    (
        "Time",
        "Flight recorder for each guest",
        "PARTIAL",
        "/api/vms/ID/history lists actions, refusals, healing and unusual load; no trace of what ran inside",
    ),
    (
        "Time",
        "Bit-exact record and replay",
        "SPEC",
        "QEMU can do it only for emulated single-CPU guests; not connected",
    ),
    ("Time", "Time-travel disk with a point every second", "PARTIAL", "Checkpoints as often as every 30 seconds"),
    ("Time", "Guests that heal themselves", "TEST", "A real kernel crash is healed without a reboot"),
    (
        "Time",
        "Find when something broke; compare attempts in parallel copies",
        "TEST",
        "vm_when_broken and trials, up to four copies",
    ),
    (
        "Time",
        "Fuzz a machine with a thousand forks",
        "PARTIAL",
        "Trials fork four at a time; the fleet limit is 64 guests",
    ),
    # --- confidential computing ---
    (
        "Trust",
        "Secure Boot with your own keys",
        "PARTIAL",
        "The trusted image is signed by a key made for it; enrolling yours is manual",
    ),
    (
        "Trust",
        "Disk keys the host never sees",
        "SPEC",
        "Follows from confidential guests; needs a server with this hardware",
    ),
    (
        "Trust",
        "Keys that rotate by themselves",
        "PARTIAL",
        "The ledger's keys and the key for secrets are replaced with one press; not on a schedule",
    ),
    (
        "Trust",
        "Integrity watch over AETHER's own files",
        "TEST",
        "A changed program file raises an alert; tests/test_services.py",
    ),
    ("Trust", "AMD SEV-SNP and Intel TDX guests", "SPEC", SERVER),
    ("Trust", "Arm CCA realms", "SPEC", "needs Armv9 hardware that is not yet common"),
    ("Trust", "NVIDIA confidential computing", "SPEC", "needs an H100-class GPU and a confidential CPU"),
    ("Trust", "Apple Virtualization.framework and Secure Enclave", "SPEC", "needs a Mac; AETHER runs on Linux"),
    (
        "Trust",
        "Measured boot and TPM 2.0 attestation",
        "TEST",
        "With a virtual TPM; `aether attest quote` on a physical TPM is UNVERIFIED",
    ),
    (
        "Trust",
        "Secure Boot",
        "TEST",
        "Standard keys. The trusted image uses its own signing key; key rotation is manual",
    ),
    (
        "Trust",
        "Post-quantum signatures (ML-DSA)",
        "TEST",
        "The ledger is signed with Ed25519 and ML-DSA-65 together where OpenSSL is 3.5 or later",
    ),
    (
        "Trust",
        "Post-quantum key exchange (ML-KEM)",
        "TEST",
        "Paired machines agree keys with X25519MLKEM768 where OpenSSL is 3.5 or later",
    ),
    ("Trust", "Post-quantum identity inside a TPM", "SPEC", "The TPM 2.0 emulator has no ML-DSA keys"),
    (
        "Trust",
        "Policies checked before start and while running",
        "TEST",
        "Judged by the real process; tests/test_warden.py, spec/Policy.tla, scripts/chaos-acceptance.py",
    ),
    (
        "Trust",
        "Policy sealed into a hardware attestation",
        "PARTIAL",
        "Its digest is sealed in the signed ledger, not in a TPM quote",
    ),
    (
        "Trust",
        "HIPAA, PCI-DSS, SOC 2, GDPR and FedRAMP compliance",
        "SPEC",
        "Software cannot be compliant by itself; auditors assess an organisation",
    ),
    (
        "Trust",
        "Secrets broker, KMS, Vault and HSM",
        "PARTIAL",
        "Secrets are kept encrypted and handed only to the guests you name; no Vault, cloud KMS or HSM",
    ),
    ("Trust", "SPIFFE identities for guests", "SPEC", "Paired machines use pinned certificates"),
    (
        "Trust",
        "Roles, tenants and quotas",
        "PARTIAL",
        "Accounts as viewer, operator or admin, keys for programs, and guest links that open only what you choose, all tested. No tenants",
    ),
    # --- hardware ---
    (
        "Hardware",
        "Power, heat and carbon readings inside the guest, and eco mode",
        "SPEC",
        "The host shows usage; the guest cannot see it",
    ),
    (
        "Hardware",
        "eBPF view of what processes ask of the kernel",
        "TEST",
        "`aether watch`, on the host; tests/test_observe.py",
    ),
    ("Hardware", "GPU and PCI passthrough", "UNVERIFIED", "tests/test_hostctl.py uses stand-ins"),
    ("Hardware", "SR-IOV and NVIDIA MIG", "UNVERIFIED", "tests/test_hostctl.py uses stand-ins"),
    ("Hardware", "NVIDIA vGPU and CUDA MPS", "SPEC", "needs licensed drivers and a data-centre GPU"),
    (
        "Hardware",
        "NPU sharing (AMD, Intel, Apple, Qualcomm)",
        "SPEC",
        "no vendor offers a way to divide one between guests",
    ),
    ("Hardware", "FPGA, DPU, IPU and SmartNIC offload", "SPEC", SERVER),
    ("Hardware", "CXL memory pools and persistent memory", "SPEC", SERVER),
    ("Hardware", "NVMe-oF and zoned storage", "SPEC", "needs a storage network"),
    (
        "Hardware",
        "Nested virtualisation",
        "PARTIAL",
        "Works where the host allows it, as GitHub's machines do; not hardened",
    ),
    ("Hardware", "Device hot-plug", "PARTIAL", "CPUs, memory, disk size and network cable; not PCI devices"),
    (
        "Hardware",
        "Energy and usage of each guest",
        "PARTIAL",
        "Processor time is tested; energy needs a processor with counters, and was tested with stand-ins",
    ),
    (
        "Hardware",
        "Carbon- and heat-aware placement",
        "SPEC",
        "Emissions are shown if you give the figure for your supply; nothing is moved for it",
    ),
    # --- AI ---
    ("AI", "Copilot inside the guest", "SPEC", ""),
    (
        "AI",
        "Guests that resize or move themselves",
        "PARTIAL",
        "Memory follows need within the limits you set; nothing moves by itself",
    ),
    (
        "AI",
        "Fixing every descendant of a vulnerable image",
        "PARTIAL",
        "Updates are tried in a copy of one guest and kept for you to promote; one guest at a time",
    ),
    (
        "AI",
        "Describe a machine in words, get a machine file",
        "PARTIAL",
        "The draft is checked and never applied by itself; tested with a scripted model",
    ),
    (
        "AI",
        "Local AI offered to a guest as a device",
        "PARTIAL",
        "A per-guest gate reachable without a network, with a daily limit; not yet called from inside a real guest in CI",
    ),
    (
        "AI",
        "Firewall between a guest and the model",
        "TEST",
        "Stops common secrets both ways; tests/test_modelgate.py. Encoded secrets get through",
    ),
    (
        "AI",
        "A sandbox for each agent action",
        "TEST",
        "branch_command runs each command in a disposable copy without a network",
    ),
    (
        "AI",
        "Agents that rewind their own machine",
        "TEST",
        "Through jobs with the agent token; dangerous kinds wait for the operator",
    ),
    (
        "AI",
        "Notice unusual behaviour",
        "PARTIAL",
        "Learns each guest's usual processor load only. A hint, never a reason to trust",
    ),
    (
        "AI",
        "Neural attestation",
        "SPEC",
        "Guessing whether a machine is honest from its behaviour would weaken attestation, not strengthen it",
    ),
    (
        "AI",
        "Hardening from CVE feeds",
        "TEST",
        "Installed packages are looked up in the public OSV database; scripts/services-acceptance.py uses the live one",
    ),
    (
        "AI",
        "Vector database, retrieval and federated inference",
        "PARTIAL",
        "Retrieval by words over the guides and history; no vectors and no shared inference",
    ),
    # --- storage ---
    (
        "Storage",
        "Content-addressed images shared by guests",
        "TEST",
        "Stored once under their SHA-256; guests keep only differences",
    ),
    ("Storage", "Verified disk (Merkle tree)", "TEST", "The trusted AetherOS image uses dm-verity"),
    ("Storage", "Incremental backup", "TEST", "Changed blocks, while running"),
    (
        "Storage",
        "Backups that ransomware cannot change",
        "TEST",
        "Copies in S3 storage locked against deletion; scripts/services-acceptance.py tries to delete one from a real S3 server",
    ),
    (
        "Storage",
        "Ceph, ZFS, LVM, iSCSI, NFS and S3 backends",
        "PARTIAL",
        "S3 for backups. Running disks are files on the host only",
    ),
    (
        "Storage",
        "Import QCOW2, VMDK, VHDX, VHD, VDI, raw, ISO and OVA",
        "TEST",
        "Hostile disks are refused; tests/test_images.py. One disk per OVA",
    ),
    # --- network ---
    (
        "Network",
        "Say what the network should do and have it built",
        "TEST",
        "Rules such as 'web may reach db on postgres'; everything else is dropped; tests/test_networks.py",
    ),
    ("Network", "Isolated guests and a kernel fence", "TEST", "restrict and eBPF"),
    (
        "Network",
        "Encrypted mesh between guests",
        "SPEC",
        "Private networks join guests on one host, where nothing crosses a wire",
    ),
    ("Network", "Open vSwitch, VXLAN, DPDK, P4 and Envoy", "SPEC", "needs a network design and hardware to measure"),
    ("Network", "Zero-copy memory between guests", "SPEC", ""),
    ("Network", "QUIC transport", "SPEC", "Paired machines use TLS 1.3 over TCP"),
    # --- machines together ---
    (
        "Together",
        "Federation between organisations",
        "SPEC",
        "Pairing trusts one machine completely, so pair only your own",
    ),
    (
        "Together",
        "Guests as artifacts in an OCI registry",
        "TEST",
        "Sent to and fetched from a real registry; scripts/services-acceptance.py",
    ),
    (
        "Together",
        "Several guests or layers in one file",
        "TEST",
        "A stack: machines, their order, network and rules; tests/test_services.py",
    ),
    (
        "Together",
        "Paired machines share work, Intel, AMD and ARM64 mixed",
        "TEST",
        "scripts/federation-acceptance.sh; the ARM64 one is emulated",
    ),
    ("Together", "Live migration", "PARTIAL", "Checkpoint and send; the original keeps running"),
    ("Together", "Follow-the-VM across laptop, phone and headset", "SPEC", "needs live migration and the devices"),
    (
        "Together",
        "High availability with quorum and fencing",
        "SPEC",
        "Jobs move when a machine disappears; guests do not",
    ),
    ("Together", "Peer-to-peer image distribution", "PARTIAL", "Content-addressed pieces between two paired machines"),
    (
        "Together",
        "Wallets and billing",
        "PARTIAL",
        "Processor budgets are enforced and totals written to the ledger; no money",
    ),
    # --- systems ---
    ("Systems", "Talos, AMI and Docker images", "SPEC", "Not imported"),
    ("Systems", "Consoles and media centres with controllers", "SPEC", "Controllers are not passed through"),
    (
        "Systems",
        "Debian, Ubuntu, Arch, Alpine and FreeBSD",
        "TEST",
        "operating-systems.yml installs, copies and rewinds each on KVM",
    ),
    (
        "Systems",
        "Fedora, openSUSE, Rocky, AlmaLinux and CentOS Stream",
        "TEST",
        "Install, copy, rewind, and commands and builds in copies, with SELinux on; operating-systems.yml",
    ),
    (
        "Systems",
        "OpenBSD, NixOS and other installers",
        "UNVERIFIED",
        "Discs download and attach; you run the installer yourself",
    ),
    (
        "Systems",
        "Windows 10, 11 and Server",
        "UNVERIFIED",
        "Compatible hardware, TPM and Secure Boot are ready. You bring the disc and licence",
    ),
    ("Systems", "RHEL, ChromeOS Flex, Android and hobby systems", "UNVERIFIED", "You bring the disc"),
    ("Systems", "macOS", "SPEC", "Apple's licence allows it only on Apple computers"),
    ("Systems", "Machine files: one small file for a whole guest", "TEST", "Same file, same digest; safe to repeat"),
    ("Systems", "Clipboard, resizing, sound and USB sharing", "SPEC", "The browser screen has keyboard and mouse only"),
    # --- immersive ---
    ("Media", "C2PA marks on generated media", "SPEC", ""),
    (
        "Media",
        "Several people in one session, each identified",
        "TEST",
        "Consoles are shared, show who is there and record who typed; tests/test_console.py",
    ),
    ("Media", "VR and AR headsets", "SPEC", "needs a headset"),
    ("Media", "Games: frame-deadline scheduling, GPU time slices, encoder passthrough", "SPEC", "needs a GPU"),
    ("Media", "Anti-cheat attestation", "SPEC", "No game's anti-cheat accepts one from us"),
    ("Media", "Film, generative media, live collaboration", "SPEC", "needs GPUs and studio equipment"),
    (
        "Media",
        "Brain-computer interfaces",
        "SPEC",
        "No standard exists to build on, so any interface would be invented",
    ),
    # --- engineering ---
    (
        "Engineering",
        "Service targets, alerts and runbooks",
        "TEST",
        "Alerts say what to do and can be sent to a web address; tests/test_services.py",
    ),
    (
        "Engineering",
        "Formal models, checked by machine",
        "TEST",
        "Three TLA+ models in spec/, each also shown to fail without its safeguard",
    ),
    (
        "Engineering",
        "Proofs of the Rust kernel, and user-written properties",
        "SPEC",
        "Policies are fixed rules, not a proof language",
    ),
    (
        "Engineering",
        "Fault injection",
        "TEST",
        "scripts/chaos-acceptance.py kills, freezes, fills and corrupts a live system",
    ),
    (
        "Engineering",
        "Fuzzing",
        "PARTIAL",
        "Certificates, job requests, received machines, machine files, policies, attestation, ledger proofs and guest replies; not QMP, and not with AFL++ or libFuzzer",
    ),
    ("Engineering", "72-hour soak test", "PARTIAL", "One hour in CI, which allows six at most"),
    (
        "Engineering",
        "API description (OpenAPI 3.1)",
        "TEST",
        "Made from the running routes; answers are not described in detail",
    ),
    (
        "Engineering",
        "Libraries for Python, TypeScript, Go and Rust; Ansible module",
        "TEST",
        "scripts/check-sdks.sh runs each against a live server",
    ),
    (
        "Engineering",
        "Terraform provider and Kubernetes operator",
        "TEST",
        "Applied, changed and destroyed with OpenTofu; the operator runs against a real API server, through a failover",
    ),
    (
        "Engineering",
        "Plugins from other people",
        "TEST",
        "Programs in any language that add job types; refused if others can write to them",
    ),
    (
        "Engineering",
        "Signed releases, SBOM and SLSA provenance",
        "PARTIAL",
        "GitHub build provenance (Sigstore), Level 2. Your keys are still needed; builds are not bit-for-bit reproducible",
    ),
    (
        "Engineering",
        "OpenTelemetry tracing",
        "PARTIAL",
        "From a request through its job, sent as OTLP; no trace of what runs inside a guest",
    ),
    (
        "Engineering",
        "Benchmarks against Proxmox, Firecracker, Cloud Hypervisor, Incus and KubeVirt",
        "SPEC",
        "Our own measurements only; a fair comparison needs one dedicated machine",
    ),
    (
        "Engineering",
        "Five reference computers",
        "SPEC",
        "No physical computer has been recorded yet; docs/PHONE-TEST.md starts it",
    ),
    ("People", "Paid bug bounty", "SPEC", "SECURITY.md says how to report"),
    (
        "People",
        "Independent audit and penetration test",
        "SPEC",
        "Someone else must do it; docs/SECURITY-REVIEW.md is their guide",
    ),
    (
        "People",
        "Several maintainers, long-term releases, users and a forum",
        "SPEC",
        "GOVERNANCE.md says how it would work; it has one owner",
    ),
    (
        "People",
        "Moving from Proxmox, ESXi, Incus or KubeVirt",
        "PARTIAL",
        "docs/MIGRATE.md; disks import, settings do not",
    ),
    (
        "People",
        "A console with a working page for each part, on a phone and a desktop",
        "TEST",
        "Every page opened in a real browser on two sizes, and a machine made, used, copied and erased; tests/browser/console.mjs",
    ),
    (
        "People",
        "Give a guest one machine or tool with a link",
        "TEST",
        "It ends when you say, and open consoles are cut; tests/test_console.py",
    ),
    (
        "Engineering",
        "Forty-three programming languages, from assembly to Prolog",
        "TEST",
        "Each installed and run in a fresh Debian; scripts/check-languages.sh",
    ),
    (
        "Engineering",
        "Client libraries for C, C++, Common Lisp, Go, Python, Rust and TypeScript",
        "TEST",
        "Each used against a live server; scripts/check-sdks.sh",
    ),
    (
        "Systems",
        "The microkernel as a usable system",
        "TEST",
        "Shell, files that survive a power cut, TCP/IP, a web server and WebAssembly programs, on four emulated processors; tests/test_microkernel_live.py",
    ),
    (
        "Systems",
        "The whole system in one phone app",
        "TEST",
        "Started, signed in, and the microkernel and a real Linux used, on an emulated Android 14 with an Intel processor; not yet on a physical ARM64 phone",
    ),
]


def program():
    counts = {}
    for _, _, label, _ in PROGRAM:
        counts[LABELS[label]] = counts.get(LABELS[label], 0) + 1
    areas = list(dict.fromkeys(item[0] for item in PROGRAM))
    ordered = sorted(PROGRAM, key=lambda item: areas.index(item[0]))
    items = [{"area": a, "name": n, "label": LABELS[label], "evidence": e} for a, n, label, e in ordered]
    return {"items": items, "counts": counts}


def document():
    found = program()
    lines = [
        "# Feature matrix",
        "",
        "Every technology asked of AETHER, and what has been shown. Made from `src/aether/program.py`; a test keeps them equal.",
        "",
        "| Label | Meaning | Count |",
        "|---|---|---|",
    ]
    meaning = {
        "HW": "Seen working on the real hardware it is for",
        "TEST": "An automated test runs the real thing",
        "PARTIAL": "Some of it works; the table says what is missing",
        "UNVERIFIED": "Written, but nobody has run it where it matters",
        "SPEC": "Not built",
    }
    lines += [f"| {name} | {meaning[key]} | {found['counts'].get(name, 0)} |" for key, name in LABELS.items()]
    area = None
    for item in found["items"]:
        if item["area"] != area:
            area = item["area"]
            lines += [
                "",
                f"## {area}",
                "",
                "| Technology | Label | What was shown, or what is missing |",
                "|---|---|---|",
            ]
        lines.append(f"| {item['name']} | {item['label']} | {item['evidence']} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(document(), end="")
