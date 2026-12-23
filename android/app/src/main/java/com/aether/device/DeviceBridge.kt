package com.aether.device

import android.app.ActivityManager
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.webkit.JavascriptInterface
import org.json.JSONObject

class DeviceBridge(private val context: Context) {
    private companion object {
        const val CONTROL_CENTER_URL = "http://127.0.0.1:8787/"
    }

    private val realmJournal = RealmJournal()
    private val lab = DeviceLab(context)

    /** Test the real hardware. Poll [labStatus] for progress. */
    @JavascriptInterface
    fun startLab(seconds: Int): Boolean = lab.start(seconds)

    @JavascriptInterface
    fun labStatus(): String = lab.status()

    @JavascriptInterface
    fun energyNow(): String = lab.energyNow()

    @JavascriptInterface
    fun allowMicrophone() {
        (context as? android.app.Activity)?.requestPermissions(arrayOf(android.Manifest.permission.RECORD_AUDIO), 1)
    }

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

    /** Hands the fixed loopback address to the browser; this app itself stays offline. */
    @JavascriptInterface
    fun openControlCenter(): String = try {
        context.startActivity(
            Intent(Intent.ACTION_VIEW, Uri.parse(CONTROL_CENTER_URL)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        )
        "opened"
    } catch (error: ActivityNotFoundException) {
        "no browser is installed"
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
    fun planAdaptiveRealm(): String {
        val plan = buildRealmPlan()
        realmJournal.record("realm.plan", mapOf(
            "accepted" to plan.accepted.toString(),
            "backend" to (plan.backend?.name ?: "NONE"),
            "workers" to plan.workers.toString(),
            "operations" to plan.admittedOperations.toString()
        ))
        return realmPlanJson(plan)
            .put("journal", JSONObject(realmJournal.summary()))
            .toString()
    }

    @JavascriptInterface
    fun runAdaptiveRealm(): String {
        val plan = buildRealmPlan()
        val output = realmPlanJson(plan)
        if (!plan.accepted) {
            realmJournal.record("realm.rejected", mapOf("reason" to (plan.reason ?: "not admitted")))
            return output.put("journal", JSONObject(realmJournal.summary())).toString()
        }
        realmJournal.record("realm.start", mapOf(
            "backend" to (plan.backend?.name ?: "NONE"),
            "workers" to plan.workers.toString(),
            "operations" to plan.admittedOperations.toString()
        ))
        return try {
            val execution = JSONObject(
                NativeDevice.runCapsule(plan.workers, plan.operationsPerWorker)
            )
            val ok = execution.optBoolean("ok", true)
            realmJournal.record(if (ok) "realm.completed" else "realm.failed", mapOf(
                "checksum" to execution.optString("checksum", "unavailable"),
                "elapsedMicros" to execution.optString("elapsedMicros", "unavailable")
            ))
            JSONObject()
                .put("realmPlan", output)
                .put("execution", execution)
                .put("status", if (ok) "completed" else "failed")
                .put("journal", JSONObject(realmJournal.summary()))
                .toString()
        } catch (error: Exception) {
            realmJournal.record("realm.failed", mapOf("reason" to (error.message ?: "execution error").take(256)))
            JSONObject()
                .put("realmPlan", output)
                .put("status", "failed")
                .put("reason", error.message ?: "execution error")
                .put("journal", JSONObject(realmJournal.summary()))
                .toString()
        }
    }

    @JavascriptInterface
    fun getRealmJournalStatus(): String = JSONObject(realmJournal.summary()).toString()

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
    external fun verifyCores(): String
    external fun verifyMemory(mebibytes: Int): String
    external fun wakeDelays(count: Int): String
    external fun runCapsule(workers: Int, operationsPerWorker: Long): String
}
