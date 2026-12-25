package com.aether.device

import android.content.Context
import android.net.ConnectivityManager
import android.os.Build
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.system.Os
import android.util.Base64
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.Inet4Address
import java.net.InetAddress
import java.net.ServerSocket
import java.net.URL
import java.security.KeyStore
import java.security.SecureRandom
import java.util.zip.ZipInputStream
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** The whole of AETHER inside this app: unpack it, start it, and sign the phone's owner in. */
class AetherSystem(private val context: Context) {
    private val home = context.filesDir
    private val libraries = File(context.applicationInfo.nativeLibraryDir)
    private val kept = context.getSharedPreferences("system", Context.MODE_PRIVATE)
    val data = File(home, "data")
    val log = File(home, "aether.log")
    var port = 0
        private set
    val address get() = "http://127.0.0.1:$port"

    /** Unpack the parts that are not programs. Only a new version of the app does it again. */
    fun prepare(say: (String) -> Unit) {
        val stamp = context.packageManager.getPackageInfo(context.packageName, 0).lastUpdateTime.toString()
        val marker = File(home, "unpacked")
        if (!marker.exists() || marker.readText() != stamp) {
            say("Unpacking the system")
            marker.delete()
            File(home, "system").deleteRecursively()
            File(home, "aether").deleteRecursively()
            unpack("system-${Build.SUPPORTED_ABIS.first { it == "arm64-v8a" || it == "x86_64" }}.zip", File(home, "system"))
            unpack("aether.zip", home)
        }
        // Android puts the programs in a folder whose name changes with each install, so the links are made anew.
        val details = JSONObject(File(home, "system/runtime.json").readText())
        val python = "system/lib/${details.getString("python")}/lib-dynload"
        link(details.getJSONObject("programs"), File(home, "bin"))
        link(details.getJSONObject("extensions"), File(home, python))
        File(home, "tmp").mkdirs()
        data.mkdirs()
        marker.writeText(stamp)
    }

    private fun link(names: JSONObject, folder: File) {
        folder.deleteRecursively()
        folder.mkdirs()
        for (name in names.keys()) Os.symlink(File(libraries, names.getString(name)).path, File(folder, name).path)
    }

    private fun unpack(asset: String, target: File) {
        val root = target.canonicalFile.toPath()
        ZipInputStream(context.assets.open(asset).buffered(1 shl 16)).use { archive ->
            generateSequence { archive.nextEntry }.filterNot { it.isDirectory }.forEach { entry ->
                val file = File(target, entry.name).canonicalFile
                if (!file.toPath().startsWith(root)) throw IOException("$asset is damaged")
                file.parentFile!!.mkdirs()
                file.outputStream().use { archive.copyTo(it, 1 shl 16) }
            }
        }
    }

    fun start(): Process {
        port = listOf(8787, 0).firstNotNullOf { wanted ->
            runCatching { ServerSocket(wanted, 1, InetAddress.getByName("127.0.0.1")).use { it.localPort } }.getOrNull()
        }
        val system = File(home, "system")
        val aether = File(home, "aether")
        if (log.length() > 4_000_000) log.renameTo(File(home, "aether.log.1"))
        val builder = ProcessBuilder(File(home, "bin/python3").path, "-u", "-m", "aether.api")
            .directory(home).redirectErrorStream(true).redirectOutput(ProcessBuilder.Redirect.appendTo(log))
        builder.environment().apply {
            keys.filter { it.startsWith("LD_") || it.startsWith("PYTHON") }.forEach { remove(it) }
            putAll(
                mapOf(
                    "PATH" to "${home.path}/bin:/system/bin",
                    "LD_LIBRARY_PATH" to libraries.path,
                    "HOME" to home.path,
                    "TMPDIR" to "${home.path}/tmp",
                    "PYTHONHOME" to system.path,
                    "PYTHONPATH" to "${aether.path}/src",
                    "PYTHONDONTWRITEBYTECODE" to "1",
                    "SSL_CERT_FILE" to "${system.path}/etc/cert.pem",
                    "OPENSSL_CONF" to "${system.path}/etc/openssl.cnf",
                    "AETHER_QEMU_DATA" to "${system.path}/share/qemu",
                    "AETHER_ARM_FIRMWARE" to "${system.path}/share/qemu/edk2-aarch64-code.fd",
                    "AETHER_DATA_DIR" to data.path,
                    "AETHER_BUILD_DIR" to "${data.path}/build",
                    "AETHER_DISK" to "${data.path}/default.qcow2",
                    "AETHER_UI_FILE" to "${aether.path}/ui/index.html",
                    "AETHER_STOCHASTICA_DIR" to "${aether.path}/stochastica",
                    "STOCHASTICA_RUNTIME_PERIOD_S" to "1.0", // ten times less often than on a server, for the battery
                    "AETHER_API_PORT" to port.toString(),
                ),
            )
        }
        return builder.start()
    }

    /** Machines ask QEMU for names, and QEMU asks the servers in this file. They change with the network. */
    fun nameServers() {
        val network = context.getSystemService(ConnectivityManager::class.java)
        val known = network.getLinkProperties(network.activeNetwork)?.dnsServers.orEmpty().filterNot { it.isLinkLocalAddress }
        // Networks with only IPv6 name servers still carry IPv4, which the machines' own network needs.
        val servers = known.map { it.hostAddress } + if (known.none { it is Inet4Address }) listOf("1.1.1.1") else emptyList()
        val words = servers.joinToString("") { "nameserver $it\n" }
        val file = File(home, "resolv.conf")
        if (file.exists() && file.readText() == words) return
        File(home, "resolv.new").apply { writeText(words) }.renameTo(file)
    }

    fun answers(): Boolean = runCatching { request("api/me").first == 200 }.getOrDefault(false)

    /**
     * Whoever holds the unlocked phone is its owner, so the app makes the first account and signs in by itself.
     * The password is made here and never leaves the app's private storage. Returns the cookie for the console.
     */
    fun signIn(): String? {
        val code = File(data, "setup-code")
        if (code.exists()) {
            val password = ByteArray(24).also { SecureRandom().nextBytes(it) }.joinToString("") { "%02x".format(it) }
            // Kept first: an account whose password was lost could not be opened again.
            check(kept.edit().putString("owner", encrypt(password)).commit()) { "The phone's storage is full" }
            val (status, _, cookie) = request("api/setup", JSONObject().put("code", code.readText().trim()).put("name", OWNER).put("password", password))
            if (status == 200) return cookie
        }
        val password = kept.getString("owner", null)?.let { decrypt(it) } ?: return null
        val (status, _, cookie) = request("api/sign-in", JSONObject().put("name", OWNER).put("password", password))
        return cookie.takeIf { status == 200 } // changed by the owner, who then signs in by hand
    }

    /** The key never leaves the phone's security hardware, so a copy of the app's files opens nothing. */
    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(OWNER, null) as SecretKey?)?.let { return it }
        val about = KeyGenParameterSpec.Builder(OWNER, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).setKeySize(256)
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").apply { init(about.build()) }.generateKey()
    }

    private fun encrypt(words: String): String {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.ENCRYPT_MODE, key()) }
        return Base64.encodeToString(cipher.iv + cipher.doFinal(words.toByteArray()), Base64.NO_WRAP)
    }

    /** Null if the phone lost its key. The owner can then sign in by hand. */
    private fun decrypt(words: String): String? = runCatching {
        val data = Base64.decode(words, Base64.NO_WRAP)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, data, 0, 12)) }
        cipher.doFinal(data, 12, data.size - 12).decodeToString()
    }.getOrNull()

    /** Status, answer and session cookie. */
    fun request(path: String, body: JSONObject? = null, cookie: String? = null): Triple<Int, String, String?> {
        val link = URL("$address/$path").openConnection() as HttpURLConnection
        try {
            link.connectTimeout = 3000
            link.readTimeout = 60_000
            link.setRequestProperty("Origin", address)
            cookie?.let { link.setRequestProperty("Cookie", it.substringBefore(';')) }
            if (body != null) {
                link.requestMethod = "POST"
                link.doOutput = true
                link.setRequestProperty("Content-Type", "application/json")
                link.outputStream.use { it.write(body.toString().toByteArray()) }
            }
            val status = link.responseCode
            val stream = if (status < 400) link.inputStream else link.errorStream
            return Triple(status, stream?.use { it.readBytes().decodeToString() } ?: "", link.getHeaderField("Set-Cookie"))
        } finally {
            link.disconnect()
        }
    }

    /** The process numbers of the machines that run now. They belong to this app, so it may see them. */
    fun machines(): List<Int> = (File("/proc").list() ?: emptyArray()).mapNotNull { it.toIntOrNull() }.filter { pid ->
        runCatching { File("/proc/$pid/cmdline").readText().substringBefore('\u0000').contains("qemu-system") }.getOrDefault(false)
    }

    companion object {
        const val OWNER = "owner"
    }
}
