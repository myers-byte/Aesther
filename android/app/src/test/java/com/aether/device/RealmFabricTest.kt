package com.aether.device

import org.junit.Assert.*
import org.junit.Test

class RealmFabricTest {
    private fun evidence(
        available: Long = 2L * 1024 * 1024 * 1024,
        total: Long = 6L * 1024 * 1024 * 1024,
        thermal: Int = 0,
        kvm: Boolean = false,
        qemu: Boolean = false,
        qemuKvm: Boolean = false,
        guest: Boolean = false,
        oci: Boolean = false,
        wasm: Boolean = false,
        native: Boolean = true
    ) = RealmFabric.Evidence(
        logicalCores = 8,
        availableMemoryBytes = available,
        totalMemoryBytes = total,
        thermalStatus = thermal,
        kvmAccessible = kvm,
        qemuPackaged = qemu,
        qemuKvmEnabled = qemuKvm,
        guestImageReady = guest,
        ociRuntimeAvailable = oci,
        wasmRuntimeAvailable = wasm,
        nativeCapsuleAvailable = native
    )

    @Test fun androidFallbackIsExplicitlyAnInProcessCapsule() {
        val plan = RealmFabric.plan(RealmFabric.Request(), evidence())
        assertTrue(plan.accepted)
        assertEquals(RealmFabric.Backend.NATIVE_CAPSULE, plan.backend)
        assertEquals("in_process_cooperative", plan.isolation)
        assertEquals("admission_ceiling_not_reserved", plan.memoryMode)
        assertFalse(plan.hostMutation)
    }

    @Test fun kvmRequiresDeviceAccessQemuAndGuestImage() {
        val incomplete = RealmFabric.plan(
            RealmFabric.Request(), evidence(kvm = true, qemu = true, qemuKvm = true, guest = false)
        )
        assertEquals(RealmFabric.Backend.NATIVE_CAPSULE, incomplete.backend)
        val ready = RealmFabric.plan(
            RealmFabric.Request(), evidence(kvm = true, qemu = true, qemuKvm = true, guest = true)
        )
        assertEquals(RealmFabric.Backend.KVM_MICROVM, ready.backend)
    }

    @Test fun genericQemuBuildCannotClaimHardwareAcceleration() {\n        val plan = RealmFabric.plan(RealmFabric.Request(), evidence(kvm = true, qemu = true, guest = true))\n        assertEquals(RealmFabric.Backend.TCG_MICROVM, plan.backend)\n    }\n\n    @Test fun qemuWithoutKvmUsesTcgOnlyWhenGuestImageExists() {
        val plan = RealmFabric.plan(
            RealmFabric.Request(), evidence(qemu = true, guest = true)
        )
        assertEquals(RealmFabric.Backend.TCG_MICROVM, plan.backend)
    }

    @Test fun strongerAvailableRuntimePrecedesNativeFallback() {
        val plan = RealmFabric.plan(
            RealmFabric.Request(), evidence(oci = true, wasm = true)
        )
        assertEquals(RealmFabric.Backend.OCI_CONTAINER, plan.backend)
    }

    @Test fun criticalThermalStateReducesNativeWorkToOneWorker() {
        val plan = RealmFabric.plan(RealmFabric.Request(), evidence(thermal = 4))
        assertEquals(1, plan.workers)
        assertEquals(1_000_000L, plan.admittedOperations)
    }

    @Test fun lowMemoryFailsClosed() {
        val plan = RealmFabric.plan(
            RealmFabric.Request(),
            evidence(available = 96L * 1024 * 1024)
        )
        assertFalse(plan.accepted)
        assertEquals("none", plan.isolation)
    }

    @Test fun disabledFallbackDoesNotPretendNativeCapsuleIsVirtualMachine() {
        val plan = RealmFabric.plan(
            RealmFabric.Request(allowFallback = false), evidence()
        )
        assertFalse(plan.accepted)
        assertNull(plan.backend)
    }

    @Test(expected = IllegalArgumentException::class)
    fun unsafeRealmIdentifierIsRejected() {
        RealmFabric.plan(RealmFabric.Request(realmId = "../host"), evidence())
    }
}
