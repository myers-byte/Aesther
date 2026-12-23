package com.aether.device

import android.Manifest
import android.annotation.SuppressLint
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.opengl.EGL14
import android.opengl.EGLConfig
import android.opengl.GLES30
import android.os.BatteryManager
import android.os.Build
import android.os.Environment
import android.os.Handler
import android.os.HandlerThread
import android.os.PowerManager
import android.os.SystemClock
import android.provider.MediaStore
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.nio.ByteBuffer
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.Signature
import java.security.spec.ECGenParameterSpec
import java.util.Locale
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import org.json.JSONArray
import org.json.JSONObject

/**
 * Tests this phone's real hardware and writes a report signed inside its security chip.
 *
 * Each result is "pass", "fail" or "absent". Absent means the phone does not have or does not
 * offer that part; it is never counted as a pass.
 */
class DeviceLab(private val context: Context) {
    private val running = AtomicBoolean(false)
    private val lock = Any()
    private var results = JSONArray()
    private var step = "Ready"
    private var saved: String? = null

    fun status(): String = synchronized(lock) {
        JSONObject().put("running", running.get()).put("step", step).put("results", JSONArray(results.toString()))
            .put("saved", saved ?: JSONObject.NULL).toString()
    }

    fun start(seconds: Int): Boolean {
        if (!running.compareAndSet(false, true)) return false
        synchronized(lock) { results = JSONArray(); saved = null }
        Thread({
            try {
                run(seconds.coerceIn(3, 120))
            } catch (error: Throwable) {
                add("report", "fail", error.toString())
            } finally {
                synchronized(lock) { step = "Finished" }
                running.set(false)
            }
        }, "aether-lab").start()
        return true
    }

    private fun add(name: String, state: String, summary: String, facts: JSONObject = JSONObject()) = synchronized(lock) {
        results.put(JSONObject().put("name", name).put("state", state).put("summary", summary).put("facts", facts))
        Unit
    }

    private fun check(name: String, label: String, test: () -> Unit) {
        synchronized(lock) { step = label }
        try {
            test()
        } catch (error: Throwable) {
            add(name, "fail", error.toString().take(300))
        }
    }

    private fun run(seconds: Int) {
        check("processor", "Checking every processor core") { processor() }
        check("memory", "Checking memory") { memory() }
        check("timing", "Measuring wake-up delays") { timing() }
        check("graphics", "Drawing on the GPU and reading it back") { graphics() }
        check("virtualisation", "Looking for hardware virtualisation") { virtualisation() }
        check("noise", "Listening to sensor noise. Put the phone down") { sensorNoise(seconds) }
        check("microphone", "Listening to microphone circuit noise") { microphone(seconds) }
        check("energy", "Measuring power, at rest and working") { energy(seconds) }
        synchronized(lock) { step = "Signing the report" }
        sign()
    }

    // --- processor, memory, timing --------------------------------------------

    private fun processor() {
        val facts = JSONObject(NativeDevice.verifyCores())
        val cores = facts.getInt("cores")
        val wrong = facts.getInt("wrong")
        add(
            "processor", if (wrong == 0 && cores > 0) "pass" else "fail",
            if (wrong == 0) "$cores cores gave the right answer" else "$wrong of $cores cores gave a wrong answer",
            facts.put("profile", JSONObject(NativeDevice.profile()))
        )
    }

    private fun memory() {
        val facts = JSONObject(NativeDevice.verifyMemory(64))
        val errors = facts.getLong("errors")
        add("memory", if (errors == 0L) "pass" else "fail", "64 MiB written and read back, $errors errors", facts)
    }

    private fun timing() {
        val facts = JSONObject(NativeDevice.wakeDelays(2000))
        add("timing", "pass", "half within ${facts.getLong("p50")} µs, worst ${facts.getLong("worst")} µs. Measured, not guaranteed", facts)
    }

    // --- graphics --------------------------------------------------------------

    private fun graphics() {
        val display = EGL14.eglGetDisplay(EGL14.EGL_DEFAULT_DISPLAY)
        val version = IntArray(2)
        if (!EGL14.eglInitialize(display, version, 0, version, 1)) return add("graphics", "absent", "no GPU display")
        val configs = arrayOfNulls<EGLConfig>(1)
        val count = IntArray(1)
        val wanted = intArrayOf(
            EGL14.EGL_RENDERABLE_TYPE, 0x40, EGL14.EGL_SURFACE_TYPE, EGL14.EGL_PBUFFER_BIT,
            EGL14.EGL_RED_SIZE, 8, EGL14.EGL_GREEN_SIZE, 8, EGL14.EGL_BLUE_SIZE, 8, EGL14.EGL_NONE
        )
        EGL14.eglChooseConfig(display, wanted, 0, configs, 0, 1, count, 0)
        val none = EGL14.EGL_NONE
        val glContext = EGL14.eglCreateContext(display, configs[0], EGL14.EGL_NO_CONTEXT, intArrayOf(0x3098, 3, none), 0)
        val surface = EGL14.eglCreatePbufferSurface(display, configs[0], intArrayOf(0x3057, 256, 0x3056, 256, none), 0)
        if (count[0] == 0 || glContext == EGL14.EGL_NO_CONTEXT || !EGL14.eglMakeCurrent(display, surface, surface, glContext)) {
            return add("graphics", "absent", "OpenGL ES 3 is not available")
        }
        try {
            val vertex = "#version 300 es\nvoid main(){gl_Position=vec4(float((gl_VertexID<<1)&2)*2.0-1.0,float(gl_VertexID&2)*2.0-1.0,0.0,1.0);}"
            // Every pixel is a small sum whose answer the CPU also knows.
            val fragment = """#version 300 es
                precision highp float; precision highp int; out vec4 colour;
                void main(){ ivec2 p=ivec2(gl_FragCoord.xy); int v=p.x*31+p.y*17; for(int i=0;i<200;i++) v=(v*13+7)&65535;
                colour=vec4(float(v&255),float((v>>8)&255),float((p.x^p.y)&255),255.0)/255.0; }"""
            val program = GLES30.glCreateProgram()
            for ((type, source) in listOf(GLES30.GL_VERTEX_SHADER to vertex, GLES30.GL_FRAGMENT_SHADER to fragment)) {
                val shader = GLES30.glCreateShader(type)
                GLES30.glShaderSource(shader, source)
                GLES30.glCompileShader(shader)
                GLES30.glAttachShader(program, shader)
            }
            GLES30.glLinkProgram(program)
            val linked = IntArray(1)
            GLES30.glGetProgramiv(program, GLES30.GL_LINK_STATUS, linked, 0)
            check(linked[0] != 0) { "the GPU driver refused the program: " + GLES30.glGetProgramInfoLog(program) }
            GLES30.glUseProgram(program)
            GLES30.glViewport(0, 0, 256, 256)
            val begun = SystemClock.elapsedRealtimeNanos()
            GLES30.glDrawArrays(GLES30.GL_TRIANGLES, 0, 3)
            val pixels = ByteBuffer.allocateDirect(256 * 256 * 4)
            GLES30.glReadPixels(0, 0, 256, 256, GLES30.GL_RGBA, GLES30.GL_UNSIGNED_BYTE, pixels)
            val micros = (SystemClock.elapsedRealtimeNanos() - begun) / 1000
            var wrong = 0
            var example = ""
            for (y in 0 until 256) for (x in 0 until 256) {
                var v = x * 31 + y * 17
                repeat(200) { v = (v * 13 + 7) and 65535 }
                val at = (y * 256 + x) * 4
                val same = pixels[at].toInt() and 255 == v and 255 &&
                    pixels[at + 1].toInt() and 255 == v shr 8 && pixels[at + 2].toInt() and 255 == x xor y
                if (!same && wrong++ == 0) {
                    val got = (0..3).joinToString(",") { (pixels[at + it].toInt() and 255).toString() }
                    example = "; at $x,$y got $got, expected ${v and 255},${v shr 8},${x xor y}, error ${GLES30.glGetError()}"
                }
            }
            val renderer = GLES30.glGetString(GLES30.GL_RENDERER)
            val facts = JSONObject().put("renderer", renderer).put("version", GLES30.glGetString(GLES30.GL_VERSION))
                .put("wrongPixels", wrong).put("micros", micros)
            add("graphics", if (wrong == 0) "pass" else "fail", "$renderer: 65,536 pixels computed, $wrong wrong$example", facts)
        } finally {
            EGL14.eglMakeCurrent(display, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_CONTEXT)
            EGL14.eglDestroySurface(display, surface)
            EGL14.eglDestroyContext(display, glContext)
        }
    }

    private fun virtualisation() {
        val packages = context.packageManager
        val framework = packages.hasSystemFeature("android.software.virtualization_framework")
        val kvm = java.io.File("/dev/kvm")
        val facts = JSONObject().put("androidVirtualizationFramework", framework)
            .put("kvmExists", kvm.exists()).put("kvmOpen", kvm.canRead() && kvm.canWrite())
        when {
            kvm.canRead() && kvm.canWrite() -> add("virtualisation", "pass", "KVM can be used by apps", facts)
            framework -> add("virtualisation", "pass", "Android offers protected virtual machines", facts)
            else -> add("virtualisation", "absent", "this phone keeps hardware virtualisation closed; guests are emulated", facts)
        }
    }

    // --- physical noise ----------------------------------------------------------

    private fun judge(name: String, label: String, samples: IntArray, extra: JSONObject): Boolean {
        if (samples.size < 1024) {
            add(name, "absent", "$label gave only ${samples.size} samples", extra)
            return false
        }
        val estimate = EntropyTests.estimate(samples)
        extra.put("samples", samples.size).put("minEntropyPerSample", estimate.perSample)
            .put("mostCommonValue", estimate.mostCommon).put("lag", estimate.lag).put("lowestBitMarkov", estimate.lowBit)
            .put("creditedPerSample", 0).put("certified", false)
        if (estimate.perSample < 0.05) {
            add(name, "fail", "$label is too predictable to use", extra)
            return false
        }
        // Claim half of what was measured, then hold the same samples to that claim.
        val health = EntropyTests.Health(estimate.perSample / 2)
        samples.forEach { health.add(it) }
        if (health.failure != null) {
            add(name, "fail", "$label failed its health test: ${health.failure}", extra)
            return false
        }
        val conditioner = EntropyTests.Conditioner(estimate.perSample / 2)
        for (sample in samples) { conditioner.add(sample); if (conditioner.ready) break }
        // Proves the source can fill a seed. The seed itself is thrown away: Android already has a good generator.
        val seed = ByteArray(32).also { SecureRandom().nextBytes(it) }
        extra.put("filled256BitSeed", conditioner.ready && conditioner.finish(seed).size == 32)
        add(name, "pass", String.format(Locale.UK, "%s: %.2f bits of noise per sample, not certified", label, estimate.perSample), extra)
        return true
    }

    private fun sensorNoise(seconds: Int) {
        val manager = context.getSystemService(SensorManager::class.java)
        val types = listOf(
            Sensor.TYPE_ACCELEROMETER_UNCALIBRATED, Sensor.TYPE_ACCELEROMETER, Sensor.TYPE_GYROSCOPE_UNCALIBRATED,
            Sensor.TYPE_GYROSCOPE, Sensor.TYPE_MAGNETIC_FIELD_UNCALIBRATED, Sensor.TYPE_MAGNETIC_FIELD
        )
        val sensors = types.mapNotNull { manager.getDefaultSensor(it) }.distinctBy { it.type and 0xF to it.name }
        if (sensors.isEmpty()) return add("noise", "absent", "no motion or magnetic sensors")
        val thread = HandlerThread("aether-noise").apply { start() }
        val lists = sensors.associateWith { ArrayList<Int>() }
        val listener = object : SensorEventListener {
            override fun onSensorChanged(event: SensorEvent) {
                val list = lists[event.sensor] ?: return
                val unit = event.sensor.resolution.takeIf { it > 0 } ?: 1e-4f
                // One axis, in the sensor's own smallest steps: mostly thermal motion in the chip.
                synchronized(list) { if (list.size < 200_000) list.add(Math.round(event.values[0] / unit) and 0xFF) }
            }
            override fun onAccuracyChanged(sensor: Sensor, accuracy: Int) = Unit
        }
        try {
            sensors.forEach { manager.registerListener(listener, it, SensorManager.SENSOR_DELAY_FASTEST, Handler(thread.looper)) }
            Thread.sleep(seconds * 1000L)
        } finally {
            manager.unregisterListener(listener)
            thread.quitSafely()
        }
        lists.forEach { (sensor, list) ->
            val samples = synchronized(list) { list.toIntArray() }
            val facts = JSONObject().put("sensor", sensor.name).put("vendor", sensor.vendor)
                .put("resolution", sensor.resolution.toDouble()).put("perSecond", samples.size / seconds)
            judge("noise", sensor.name, samples, facts)
        }
    }

    @SuppressLint("MissingPermission")
    private fun microphone(seconds: Int) {
        if (context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            return add("microphone", "absent", "microphone access was not given")
        }
        val rate = 48_000
        val size = AudioRecord.getMinBufferSize(rate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        if (size <= 0) return add("microphone", "absent", "no microphone at 48 kHz")
        val source = MediaRecorder.AudioSource.UNPROCESSED
        val recorder = AudioRecord(source, rate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, size * 4)
        if (recorder.state != AudioRecord.STATE_INITIALIZED) return add("microphone", "absent", "the microphone is not available")
        val samples = IntArray(rate * minOf(seconds, 4))
        var filled = 0
        try {
            recorder.startRecording()
            val block = ShortArray(4096)
            while (filled < samples.size) {
                val got = recorder.read(block, 0, block.size)
                if (got <= 0) break
                // Only the lowest byte is kept, and only in memory, so no speech can be recovered from it.
                for (i in 0 until minOf(got, samples.size - filled)) samples[filled + i] = block[i].toInt() and 0xFF
                filled += minOf(got, samples.size - filled)
            }
        } finally {
            recorder.release()
        }
        judge("microphone", "Microphone circuit", samples.copyOf(filled), JSONObject().put("perSecond", rate))
    }

    // --- energy -------------------------------------------------------------------

    fun reading(): Energy.Reading {
        val battery = context.getSystemService(BatteryManager::class.java)
        val state = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val status = state?.getIntExtra(BatteryManager.EXTRA_STATUS, -1) ?: -1
        return Energy.Reading(
            battery.getLongProperty(BatteryManager.BATTERY_PROPERTY_CURRENT_NOW),
            state?.getIntExtra(BatteryManager.EXTRA_VOLTAGE, 0) ?: 0,
            battery.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY),
            (state?.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) ?: 0) != 0,
            status == BatteryManager.BATTERY_STATUS_CHARGING || status == BatteryManager.BATTERY_STATUS_FULL,
            state?.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, 0) ?: 0,
            context.getSystemService(PowerManager::class.java).currentThermalStatus
        )
    }

    fun energyNow(): String = reading().let {
        JSONObject().put("milliwatts", Energy.milliwatts(it) ?: JSONObject.NULL).put("percent", it.percent)
            .put("plugged", it.plugged).put("celsius", it.decidegrees / 10.0).put("thermalStatus", it.thermalStatus)
            .put("heavyWorkWaits", Energy.mayRunHeavyWork(it) ?: JSONObject.NULL).toString()
    }

    private fun measure(seconds: Int): Energy.Meter {
        val meter = Energy.Meter()
        val end = SystemClock.elapsedRealtime() + seconds * 1000L
        while (SystemClock.elapsedRealtime() < end) {
            Energy.milliwatts(reading())?.let { meter.add(SystemClock.elapsedRealtime(), it) }
            Thread.sleep(250)
        }
        return meter
    }

    private fun energy(seconds: Int) {
        val rest = measure(seconds)
        if (rest.seconds == 0.0) return add("energy", "absent", "this phone does not report its battery current")
        val busy = AtomicBoolean(true)
        val worker = Thread { while (busy.get()) NativeDevice.runCapsule(8, 2_000_000L) }.apply { start() }
        val work = try { measure(seconds) } finally { busy.set(false); worker.join() }
        val atRest = rest.joules / rest.seconds
        val working = if (work.seconds > 0) work.joules / work.seconds else atRest
        val facts = JSONObject().put("restWatts", atRest).put("workWatts", working).put("extraWatts", atRest - working)
            .put("plugged", reading().plugged).put("celsius", reading().decidegrees / 10.0)
        add("energy", "pass", String.format(Locale.UK, "battery %+.2f W at rest, %+.2f W with every core working", atRest, working), facts)
    }

    // --- the signed report ----------------------------------------------------------

    private fun makeKey(challenge: ByteArray, strongBox: Boolean) {
        val spec = KeyGenParameterSpec.Builder(KEY, KeyProperties.PURPOSE_SIGN)
            .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1")).setDigests(KeyProperties.DIGEST_SHA256)
            .setAttestationChallenge(challenge).setIsStrongBoxBacked(strongBox).build()
        KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, "AndroidKeyStore").apply { initialize(spec) }.generateKeyPair()
    }

    private fun sign() {
        val packages = context.packageManager
        val body = JSONObject().put("schema", "aether.device-report.v1").put("made", System.currentTimeMillis() / 1000)
            .put("app", packages.getPackageInfo(context.packageName, 0).versionName)
            .put("device", JSONObject().put("maker", Build.MANUFACTURER).put("model", Build.MODEL).put("chip", if (Build.VERSION.SDK_INT >= 31) Build.SOC_MODEL else Build.HARDWARE)
                .put("android", Build.VERSION.RELEASE).put("api", Build.VERSION.SDK_INT).put("patch", Build.VERSION.SECURITY_PATCH)
                .put("fingerprint", Build.FINGERPRINT).put("abis", JSONArray(Build.SUPPORTED_ABIS)))
            .put("results", synchronized(lock) { JSONArray(results.toString()) }).toString()
        // The security chip puts this digest inside the certificate it issues, which ties the two together.
        val digest = MessageDigest.getInstance("SHA-256").digest(body.toByteArray())
        val strongBox = packages.hasSystemFeature(PackageManager.FEATURE_STRONGBOX_KEYSTORE)
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val file = JSONObject().put("report", body)
        try {
            try { makeKey(digest, strongBox) } catch (error: Exception) { if (strongBox) makeKey(digest, false) else throw error }
            val entry = store.getEntry(KEY, null) as KeyStore.PrivateKeyEntry
            val signature = Signature.getInstance("SHA256withECDSA").run { initSign(entry.privateKey); update(body.toByteArray()); sign() }
            file.put("signature", Base64.encodeToString(signature, Base64.NO_WRAP))
            file.put("certificates", JSONArray(store.getCertificateChain(KEY).map { Base64.encodeToString(it.encoded, Base64.NO_WRAP) }))
            add("security chip", "pass", if (strongBox) "signed in a separate security chip" else "signed in the processor's secure area, if the certificate says so")
        } catch (error: Exception) {
            add("security chip", "fail", "the report is unsigned: $error".take(300))
        } finally {
            if (store.containsAlias(KEY)) store.deleteEntry(KEY)
        }
        val name = "aether-report-${System.currentTimeMillis() / 1000}.json"
        val values = ContentValues().apply {
            put(MediaStore.Downloads.DISPLAY_NAME, name)
            put(MediaStore.Downloads.MIME_TYPE, "application/json")
            put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS)
        }
        val target = checkNotNull(context.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)) { "Downloads is not writable" }
        context.contentResolver.openOutputStream(target)!!.use { it.write(file.toString().toByteArray()) }
        synchronized(lock) { saved = name }
    }

    private companion object { const val KEY = "aether-report" }
}
