package com.aether.device

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.ClipboardManager
import android.content.ContentValues
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.MediaStore
import android.text.InputType
import android.util.Base64
import android.view.View
import android.view.WindowInsets
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputConnection
import android.view.inputmethod.InputMethodManager
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import androidx.webkit.WebViewAssetLoader
import java.io.ByteArrayInputStream

/** The console of the AETHER that runs in this app, and beside it the page that tests the phone itself. */
class MainActivity : Activity() {
    private lateinit var frame: FrameLayout
    internal lateinit var console: Page
        private set
    private var device: WebView? = null
    private var chosen: ValueCallback<Array<Uri>>? = null
    private var opened = ""
    private val follow: (SystemService.State) -> Unit = { state -> runOnUiThread { show(state) } }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        frame = FrameLayout(this).apply { setBackgroundResource(R.color.ground) }
        console = page(ConsoleClient())
        console.addJavascriptInterface(App(), "AetherApp")
        frame.addView(console)
        setContentView(frame)
        // Keep clear of the status bar, the navigation bar, cut-outs and the keyboard.
        frame.setOnApplyWindowInsetsListener { view, insets ->
            if (Build.VERSION.SDK_INT >= 30) {
                val kinds = WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout() or WindowInsets.Type.ime()
                val edge = insets.getInsets(kinds)
                view.setPadding(edge.left, edge.top, edge.right, edge.bottom)
                WindowInsets.CONSUMED
            } else {
                view.onApplyWindowInsets(insets)
            }
        }
        frame.fitsSystemWindows = Build.VERSION.SDK_INT < 30
        console.loadUrl(START)
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 2)
        }
        SystemService.start(this)
        SystemService.listen(follow)
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun page(client: WebViewClient) = Page().apply {
        setBackgroundColor(getColor(R.color.ground))
        settings.javaScriptEnabled = true
        settings.allowFileAccess = false
        settings.allowContentAccess = false
        settings.javaScriptCanOpenWindowsAutomatically = false
        settings.setSupportMultipleWindows(false)
        settings.mixedContentMode = android.webkit.WebSettings.MIXED_CONTENT_NEVER_ALLOW
        settings.safeBrowsingEnabled = true
        settings.textZoom = (100 * resources.configuration.fontScale).toInt()
        webViewClient = client
        webChromeClient = Chooser()
    }

    /** A keyboard that guesses words sends letters late or twice into a terminal. There it is asked for plain keys. */
    internal inner class Page : WebView(this@MainActivity) {
        @Volatile var plain = false

        override fun onCreateInputConnection(about: EditorInfo): InputConnection? {
            val made = super.onCreateInputConnection(about)
            if (plain) about.inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            return made
        }
    }

    private fun show(state: SystemService.State) {
        if (state.ready) {
            if (opened == state.address + state.cookie) return
            opened = state.address + state.cookie
            val cookies = CookieManager.getInstance()
            cookies.setAcceptCookie(true)
            val load = { console.loadUrl(state.address + "/"); console.clearHistory() }
            if (state.cookie == null) load() else cookies.setCookie(state.address, state.cookie) { load() }
            return
        }
        opened = ""
        if (console.url?.startsWith(ASSETS) != true) console.loadUrl(START)
        tell(state)
    }

    private fun tell(state: SystemService.State) {
        val words = org.json.JSONObject.quote(state.step)
        console.evaluateJavascript("window.say && say($words, ${state.failed}, ${state.step == "Stopped"})", null)
    }

    /** The console may go nowhere but to AETHER on this phone. */
    private inner class ConsoleClient : WebViewClient() {
        private val assets = WebViewAssetLoader.Builder().addPathHandler("/assets/", WebViewAssetLoader.AssetsPathHandler(this@MainActivity)).build()

        private fun ours(url: Uri) = "${url.scheme}://${url.authority}" == SystemService.state.address

        override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? =
            if (ours(request.url)) null else assets.shouldInterceptRequest(request.url) ?: nothing()

        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            if (ours(request.url) || request.url.host == HOST) return false
            if (request.url.scheme == "https" && request.hasGesture()) browse(request.url)
            return true
        }

        override fun onPageFinished(view: WebView, url: String) {
            if (url.startsWith(ASSETS)) tell(SystemService.state)
        }
    }

    /** The page that tests the phone. It never uses the network. */
    private inner class DeviceClient : WebViewClient() {
        private val assets = WebViewAssetLoader.Builder().addPathHandler("/assets/", WebViewAssetLoader.AssetsPathHandler(this@MainActivity)).build()

        override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest) = assets.shouldInterceptRequest(request.url) ?: nothing()

        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            if (request.url.scheme == "aether") closeDevice()
            return request.url.host != HOST
        }
    }

    private fun nothing() = WebResourceResponse("text/plain", "utf-8", ByteArrayInputStream(ByteArray(0)))

    private inner class Chooser : WebChromeClient() {
        override fun onShowFileChooser(view: WebView, answer: ValueCallback<Array<Uri>>, options: FileChooserParams): Boolean {
            chosen?.onReceiveValue(null)
            chosen = answer
            return try {
                @Suppress("DEPRECATION")
                startActivityForResult(options.createIntent(), 3)
                true
            } catch (_: ActivityNotFoundException) {
                chosen = null
                false
            }
        }
    }

    @Deprecated("The replacement needs a library this app does not use")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode == 3) {
            chosen?.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(resultCode, data))
            chosen = null
        }
    }

    private fun browse(url: Uri) = try {
        startActivity(Intent(Intent.ACTION_VIEW, url).addCategory(Intent.CATEGORY_BROWSABLE))
    } catch (_: ActivityNotFoundException) {
    }

    /** What the console can ask of the phone. Only pages of [ConsoleClient] can reach this. */
    private inner class App {
        @JavascriptInterface
        fun device() = runOnUiThread { openDevice() }

        /** Whether what is typed now goes to a terminal. */
        @JavascriptInterface
        fun plain(on: Boolean) = runOnUiThread {
            if (console.plain != on) {
                console.plain = on
                getSystemService(InputMethodManager::class.java).restartInput(console)
            }
        }

        @JavascriptInterface
        fun again() = runOnUiThread { SystemService.start(this@MainActivity) }

        @JavascriptInterface
        fun copy(text: String) = getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("AETHER", text))

        @JavascriptInterface
        fun share(text: String) = runOnUiThread {
            startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text), null))
        }

        /** Put a file into Downloads. */
        @JavascriptInterface
        fun save(name: String, base64: String): Boolean = runCatching {
            val about = ContentValues().apply { put(MediaStore.Downloads.DISPLAY_NAME, name.replace(Regex("[^A-Za-z0-9._-]"), "-")) }
            val place = contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, about)!!
            contentResolver.openOutputStream(place)!!.use { it.write(Base64.decode(base64, Base64.DEFAULT)) }
        }.isSuccess
    }

    @SuppressLint("JavascriptInterface")
    private fun openDevice() {
        if (device != null) return
        device = page(DeviceClient()).apply {
            settings.blockNetworkLoads = true
            addJavascriptInterface(DeviceBridge(this@MainActivity), "AetherDevice")
            loadUrl(ASSETS + "index.html")
        }
        console.visibility = View.GONE
        frame.addView(device)
    }

    private fun closeDevice() {
        device?.let {
            frame.removeView(it)
            it.removeJavascriptInterface("AetherDevice")
            it.destroy()
        }
        device = null
        console.visibility = View.VISIBLE
    }

    @Deprecated("The replacement needs Android 13")
    override fun onBackPressed() {
        if (device != null) closeDevice() else if (console.canGoBack()) console.goBack() else moveTaskToBack(true)
    }

    override fun onDestroy() {
        SystemService.ignore(follow)
        closeDevice()
        frame.removeAllViews()
        console.destroy()
        super.onDestroy()
    }

    private companion object {
        const val HOST = "appassets.androidplatform.net"
        const val ASSETS = "https://$HOST/assets/"
        const val START = ASSETS + "start.html"
    }
}
