"""Read-only CPU ISA feature discovery with cross-core safety intersection."""

import os
import platform
from pathlib import Path

ISA_LABELS = {
    "x86_64": {
        "sse4_2": "SSE4.2",
        "avx": "AVX",
        "avx2": "AVX2",
        "avx_vnni": "AVX-VNNI",
        "avx512f": "AVX-512F",
        "avx512bw": "AVX-512BW",
        "avx512_vnni": "AVX-512 VNNI",
        "amx_tile": "AMX-TILE",
        "amx_int8": "AMX-INT8",
        "amx_bf16": "AMX-BF16",
        "aes": "AES-NI",
        "sha_ni": "SHA-NI",
        "fma": "FMA",
    },
    "aarch64": {
        "asimd": "NEON/ASIMD",
        "asimdhp": "FP16 vector arithmetic",
        "asimddp": "DotProd",
        "sve": "SVE",
        "sve2": "SVE2",
        "sme": "SME",
        "sme2": "SME2",
        "aes": "AES",
        "sha2": "SHA-2",
        "sha3": "SHA-3",
        "crc32": "CRC32",
        "atomics": "LSE atomics",
        "i8mm": "Int8 matrix multiply",
        "bf16": "BFloat16",
    },
    "riscv64": {
        "v": "RISC-V Vector",
        "zba": "Zba",
        "zbb": "Zbb",
        "zbc": "Zbc",
        "zbs": "Zbs",
        "zve32x": "Zve32x",
        "zve64x": "Zve64x",
    },
}


def parse_cpuinfo(text):
    """Return processor-id -> feature-set, plus an optional global feature set."""
    per_cpu = {}
    global_features = set()
    for block in text.split("\n\n"):
        fields = {}
        for line in block.splitlines():
            key, separator, value = line.partition(":")
            if separator:
                fields[key.strip().lower()] = value.strip()
        raw = fields.get("flags") or fields.get("features") or ""
        features = {item.lower() for item in raw.split() if item}
        if not features:
            continue
        processor = fields.get("processor")
        try:
            cpu_id = int(processor) if processor is not None else None
        except ValueError:
            cpu_id = None
        if cpu_id is None:
            global_features.update(features)
        else:
            per_cpu[cpu_id] = features
    return per_cpu, global_features


def snapshot(cpuinfo_path="/proc/cpuinfo", allowed_cpu_ids=None, architecture=None):
    """Report only ISA features common to the selected logical CPUs."""
    try:
        raw = Path(cpuinfo_path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        raw = ""
    per_cpu, global_features = parse_cpuinfo(raw)
    if allowed_cpu_ids is None:
        try:
            allowed_cpu_ids = sorted(os.sched_getaffinity(0))
        except (AttributeError, OSError):
            allowed_cpu_ids = sorted(per_cpu)
    allowed = sorted({int(cpu) for cpu in allowed_cpu_ids})

    selected = {cpu: per_cpu.get(cpu, set()) for cpu in allowed} if allowed else {}
    if not any(selected.values()) and global_features:
        selected = {None: global_features}

    feature_sets = list(selected.values())
    common = set.intersection(*feature_sets) if feature_sets else set()
    heterogeneous = len({tuple(sorted(features)) for features in feature_sets}) > 1
    arch = (architecture or platform.machine()).lower()
    if arch in {"amd64", "x64"}:
        arch = "x86_64"
    if arch in {"arm64"}:
        arch = "aarch64"
    labels = ISA_LABELS.get(arch, {})
    recognized = [{"flag": flag, "name": labels[flag]} for flag in sorted(common) if flag in labels]

    return {
        "source": "procfs-cpuinfo-read-only",
        "architecture": arch,
        "allowed_cpu_ids": allowed,
        "observed_cpu_ids": sorted(cpu for cpu in selected if cpu is not None and cpu in per_cpu),
        "feature_scope": (
            "global_procfs_record" if None in selected else "per_cpu_intersection" if selected else "unavailable"
        ),
        "feature_count_common": len(common),
        "common_features": sorted(common),
        "recognized_isa": recognized,
        "heterogeneous_feature_sets": heterogeneous,
        "per_cpu_feature_counts": (
            {"global": len(selected[None])}
            if None in selected
            else {str(cpu): len(features) for cpu, features in sorted(selected.items())}
        ),
        "dispatch_policy": "common_features_only",
        "execution_dispatch_applied": False,
        "safety": "Feature presence is observed only; no ISA instruction is executed and no optimized kernel is selected.",
    }
