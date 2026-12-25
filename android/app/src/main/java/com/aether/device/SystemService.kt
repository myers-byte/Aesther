package com.aether.device

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.system.Os
import android.system.OsConstants
import kotlin.concurrent.thread

/** Keeps AETHER and its machines running while the owner uses other apps. */
class SystemService : Service() {
    /** Where starting has got to. [cookie] signs the console in; [ready] means that it can be opened. */
    data class State(val step: String, val ready: Boolean = false, val failed: Boolean = false, val address: String = "", val cookie: String? = null)

    private var process: Process? = null
    private var worker: Thread? = null
    @Volatile private var stopping = false

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == STOP) {
            end()
            return START_NOT_STICKY
        }
        val type = if (Build.VERSION.SDK_INT >= 34) ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0
        startForeground(1, notification(), type)
        if (worker?.isAlive != true) worker = thread(name = "aether-system") { run() }
        return START_STICKY
    }

    private fun notification(): Notification {
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel("system", "AETHER is running", NotificationManager.IMPORTANCE_LOW))
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val stop = PendingIntent.getService(this, 1, Intent(this, SystemService::class.java).setAction(STOP), PendingIntent.FLAG_IMMUTABLE)
        return Notification.Builder(this, "system").setSmallIcon(R.drawable.mark).setContentTitle("AETHER is running")
            .setContentText("Your machines keep working while you use other apps.").setContentIntent(open).setOngoing(true)
            .addAction(Notification.Action.Builder(null, "Stop everything", stop).build()).build()
    }

    private fun run() {
        val system = AetherSystem(this)
        try {
            show(State("Starting"))
            system.prepare { show(State(it)) }
            var quick = 0
            while (!stopping) {
                system.nameServers()
                val begun = System.currentTimeMillis()
                show(State("Starting the control plane"))
                val running = system.start().also { process = it }
                while (running.isAlive && !system.answers()) Thread.sleep(150)
                if (running.isAlive) show(State("Ready", ready = true, address = system.address, cookie = system.signIn()))
                watch(running, system)
                if (stopping) break
                // It ended by itself. Try again, unless it cannot even start.
                quick = if (System.currentTimeMillis() - begun < 20_000) quick + 1 else 0
                if (quick >= 3) error("it stopped three times. " + system.log.readText().takeLast(600))
                Thread.sleep(1000)
            }
        } catch (error: Exception) {
            if (!stopping) show(State("AETHER could not start: ${error.message}", failed = true))
        }
    }

    /** Wait for the end. While a machine runs, keep the processor awake with the screen off. */
    private fun watch(running: Process, system: AetherSystem) {
        val awake = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "aether:machines")
        try {
            while (running.isAlive && !stopping) {
                system.nameServers()
                val busy = system.machines().isNotEmpty()
                if (busy && !awake.isHeld) awake.acquire(12 * 3600_000L) else if (!busy && awake.isHeld) awake.release()
                running.waitFor(5, java.util.concurrent.TimeUnit.SECONDS)
            }
        } finally {
            if (awake.isHeld) awake.release()
        }
    }

    private fun end() {
        stopping = true
        thread {
            val system = AetherSystem(this)
            process?.destroy()
            process?.waitFor(15, java.util.concurrent.TimeUnit.SECONDS)
            system.machines().forEach { runCatching { Os.kill(it, OsConstants.SIGTERM) } }
            show(State("Stopped"))
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
        }
    }

    override fun onDestroy() {
        stopping = true
        process?.destroy()
        super.onDestroy()
    }

    companion object {
        private const val STOP = "com.aether.device.STOP"
        private val listeners = java.util.concurrent.CopyOnWriteArraySet<(State) -> Unit>()

        @Volatile var state = State("Stopped")
            private set

        private fun show(next: State) {
            state = next
            listeners.forEach { it(next) }
        }

        fun listen(listener: (State) -> Unit) {
            listeners.add(listener)
            listener(state)
        }

        fun ignore(listener: (State) -> Unit) = listeners.remove(listener)

        fun start(context: Context) {
            context.startForegroundService(Intent(context, SystemService::class.java))
        }
    }
}
