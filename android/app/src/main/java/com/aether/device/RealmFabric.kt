package com.aether.device

/**
 * Capability-aware device realm admission.
 *
 * This is a policy and admission layer, not a claim that Android exposes a
 * hypervisor, OCI runtime, or process-isolated container to an ordinary APK.
 */
internal object RealmFabric {
    enum class Backend(val isolation: String) {
        KVM_MICROVM("hardware_virtual_machine"),
        TCG_MICROVM("software_virtual_machine"),
        OCI_CONTAINER("kernel_container"),
        WASM_COMPONENT("wasm_sandbox"),
        NATIVE_CAPSULE("in_process_cooperative")
    }

    data class Evidence(
        val logicalCores: Int,
        val availableMemoryBytes: Long,
        val totalMemoryBytes: Long,
        val thermalStatus: Int,
        val kvmAccessible: Boolean,
        val qemuPackaged: Boolean,
        val qemuKvmEnabled: Boolean,
        val guestImageReady: Boolean,
        val ociRuntimeAvailable: Boolean,
        val wasmRuntimeAvailable: Boolean,
        val nativeCapsuleAvailable: Boolean
    )

    data class Request(
        val realmId: String = "device-compute",
        val requestedWorkers: Int = 4,
        val totalOperations: Long = 1_000_000L,
        val memoryCeilingMiB: Int = 64,
        val allowFallback: Boolean = true
    )

    data class Plan(
        val accepted: Boolean,
        val backend: Backend?,
        val isolation: String,
        val workers: Int,
        val operationsPerWorker: Long,
        val admittedOperations: Long,
        val memoryCeilingMiB: Int,
        val memoryMode: String,
        val gpuRole: String,
        val reason: String?,
        val hostMutation: Boolean = false
    )

    fun plan(request: Request, evidence: Evidence): Plan {
        require(request.realmId.matches(Regex("[A-Za-z0-9._-]{1,48}"))) {
            "realmId must be 1-48 safe identifier characters"
        }
        require(request.requestedWorkers in 1..8) { "requestedWorkers must be 1..8" }
        require(request.totalOperations in 8_000L..2_000_000L) {
            "totalOperations must be 8000..2000000"
        }
        require(request.memoryCeilingMiB in 16..256) { "memoryCeilingMiB must be 16..256" }

        if (evidence.availableMemoryBytes < 128L * 1024L * 1024L) {
            return rejected("Available memory is below the 128 MiB admission reserve.")
        }

        val backend = when {
            evidence.kvmAccessible && evidence.qemuPackaged && evidence.qemuKvmEnabled && evidence.guestImageReady ->
                Backend.KVM_MICROVM
            evidence.qemuPackaged && evidence.guestImageReady -> Backend.TCG_MICROVM
            evidence.ociRuntimeAvailable -> Backend.OCI_CONTAINER
            evidence.wasmRuntimeAvailable -> Backend.WASM_COMPONENT
            evidence.nativeCapsuleAvailable && request.allowFallback -> Backend.NATIVE_CAPSULE
            else -> null
        } ?: return rejected("No permitted execution backend is available; fallback is disabled or runtimes are absent.")

        val freeRatio = (evidence.availableMemoryBytes.toDouble() /
            evidence.totalMemoryBytes.coerceAtLeast(1L).toDouble()).coerceIn(0.0, 1.0)
        val workerBudget = WorkerPolicy.calculate(
            evidence.logicalCores, freeRatio, evidence.thermalStatus
        ).workers
        val workers = minOf(request.requestedWorkers, workerBudget).coerceAtLeast(1)
        val perWorker = request.totalOperations / workers
        val admittedOperations = perWorker * workers
        val memoryCeiling = minOf(
            request.memoryCeilingMiB,
            (evidence.availableMemoryBytes / (8L * 1024L * 1024L)).toInt()
        )
        if (memoryCeiling < 16) return rejected("Memory headroom cannot satisfy the minimum realm envelope.")

        return Plan(
            accepted = true,
            backend = backend,
            isolation = backend.isolation,
            workers = workers,
            operationsPerWorker = perWorker,
            admittedOperations = admittedOperations,
            memoryCeilingMiB = memoryCeiling,
            memoryMode = "admission_ceiling_not_reserved",
            gpuRole = "webgl2_visualisation_only",
            reason = when (backend) {
                Backend.NATIVE_CAPSULE -> "Native bounded capsule selected; Android retains kernel and scheduler authority."
                Backend.KVM_MICROVM -> "KVM microVM prerequisites observed; launch remains a separate backend operation."
                Backend.TCG_MICROVM -> "QEMU TCG guest prerequisites observed; launch remains a separate backend operation."
                Backend.OCI_CONTAINER -> "OCI runtime observed; container launch remains a separate backend operation."
                Backend.WASM_COMPONENT -> "WASM runtime observed; component launch remains a separate backend operation."
            }
        )
    }

    private fun rejected(reason: String) = Plan(
        accepted = false, backend = null, isolation = "none",
        workers = 0, operationsPerWorker = 0, admittedOperations = 0,
        memoryCeilingMiB = 0, memoryMode = "not_admitted",
        gpuRole = "webgl2_visualisation_only", reason = reason
    )
}
