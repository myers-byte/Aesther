package com.aether.device

import android.app.ActivityManager
import android.content.Context
import android.os.Build
import android.webkit.JavascriptInterface
import org.json.JSONObject

class DeviceBridge(private val context: Context) {
    @JavascriptInterface
    fun getDeviceProfile(): String {
        val memory = ActivityManager.MemoryInfo()
        (context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager).getMemoryInfo(memory)
        return JSONObject()
            .put("product", Build.PRODUCT)
            .put("device", Build.DEVICE)
            .put("model", Build.MODEL)
            .put("manufacturer", Build.MANUFACTURER)
            .put("androidRelease", Build.VERSION.RELEASE)
            .put("api", Build.VERSION.SDK_INT)
            .put("abis", Build.SUPPORTED_ABIS.joinToString(","))
            .put("logicalCores", Runtime.getRuntime().availableProcessors())
            .put("totalMemoryBytes", memory.totalMem)
            .put("availableMemoryBytes", memory.availMem)
            .put("lowMemory", memory.lowMemory)
            .put("native", JSONObject(NativeDevice.profile()))
            .toString()
    }

    @JavascriptInterface
    fun runCpuSelfTest(): String = NativeDevice.selfTest()

    @JavascriptInterface
    fun runDeviceCapsule(): String {
        val policy = JSONObject(runtimePolicy())
        return NativeDevice.runCapsule(policy.getInt("workerCeiling"), 250_000L)
    }


    private fun buildRealmPlan(): RealmFabric.Plan {
        val memory = ActivityManager.MemoryInfo()
        (context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager).getMemoryInfo(memory)
        val thermal = if (Build.VERSION.SDK_INT >= 29) {
            context.getSystemService(android.os.PowerManager::class.java).currentThermalStatus
        } else 0
        val native = JSONObject(NativeDevice.profile())
        return RealmFabric.plan(
            RealmFabric.Request(),
            RealmFabric.Evidence(
                logicalCores = Runtime.getRuntime().availableProcessors(),
                availableMemoryBytes = memory.availMem,
                totalMemoryBytes = memory.totalMem,
                thermalStatus = thermal,
                kvmAccessible = native.optBoolean("kvmDeviceAccessible", false),
                // The APK does not bundle QEMU, an OCI runtime, or a WASM engine.
                qemuPackaged = false,
                qemuKvmEnabled = false,
                guestImageReady = false,
                ociRuntimeAvailable = false,
                wasmRuntimeAvailable = false,
                nativeCapsuleAvailable = true
            )
        )
    }

    private fun realmPlanJson(plan: RealmFabric.Plan): JSONObject = JSONObject()
        .put("accepted", plan.accepted)
        .put("backend", plan.backend?.name ?: "NONE")
        .put("isolation", plan.isolation)
        .put("workers", plan.workers)
        .put("operationsPerWorker", plan.operationsPerWorker)
        .put("admittedOperations", plan.admittedOperations)
        .put("memoryCeilingMiB", plan.memoryCeilingMiB)
        .put("memoryMode", plan.memoryMode)
        .put("gpuRole", plan.gpuRole)
        .put("hostMutation", plan.hostMutation)
        .put("reason", plan.reason ?: JSONObject.NULL)

    @JavascriptInterface
    fun planAdaptiveRealm(): String = realmPlanJson(buildRealmPlan()).toString()

    @JavascriptInterface
    fun runAdaptiveRealm(): String {
        val plan = buildRealmPlan()
        val output = realmPlanJson(plan)
        if (!plan.accepted) return output.toString()
        val execution = JSONObject(
            NativeDevice.runCapsule(plan.workers, plan.operationsPerWorker)
        )
        return JSONObject()
            .put("realmPlan", output)
            .put("execution", execution)
            .put("status", if (execution.optBoolean("ok", true)) "completed" else "failed")
            .toString()
    }

    @JavascriptInterface
    fun runtimePolicy(): String {
        val memory = ActivityManager.MemoryInfo()
        (context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager).getMemoryInfo(memory)
        val cores = Runtime.getRuntime().availableProcessors().coerceAtLeast(1)
        val freeRatio = memory.availMem.toDouble() / memory.totalMem.coerceAtLeast(1L)
        val thermal = if (Build.VERSION.SDK_INT >= 29) {
            context.getSystemService(android.os.PowerManager::class.java).currentThermalStatus
        } else 0
        val budget = WorkerPolicy.calculate(cores, freeRatio, thermal)
        return JSONObject()
            .put("workerCeiling", budget.workers)
            .put("thermalStatus", thermal)
            .put("availableMemoryRatio", freeRatio)
            .put("policy", "adaptive-cooperative-no-cpuset-no-root")
            .toString()
    }
}

internal object NativeDevice {
    init { System.loadLibrary("aether_device") }
    external fun profile(): String
    external fun selfTest(): String
    external fun runCapsule(workers: Int, operationsPerWorker: Long): String
}
