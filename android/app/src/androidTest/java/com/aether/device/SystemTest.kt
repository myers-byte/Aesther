package com.aether.device

import android.content.ContentValues
import android.content.Intent
import android.graphics.Bitmap
import android.os.SystemClock
import android.provider.MediaStore
import android.text.InputType
import android.util.Log
import android.view.InputDevice
import android.view.MotionEvent
import android.view.WindowInsets
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputConnection
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONArray
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.util.concurrent.CompletableFuture
import java.util.concurrent.TimeUnit

/** Opens the app as a person does and uses the system in it: the microkernel, then a real Linux machine. */
@RunWith(AndroidJUnit4::class)
class SystemTest {
    private val tools = InstrumentationRegistry.getInstrumentation()
    private val context = tools.targetContext
    private lateinit var activity: MainActivity

    private fun page(script: String): String {
        val answer = CompletableFuture<String>()
        tools.runOnMainSync { activity.console.evaluateJavascript("(()=>{try{return String($script)}catch(e){return 'error: '+e.message}})()") { answer.complete(it) } }
        return JSONArray("[${answer.get(30, TimeUnit.SECONDS)}]").optString(0)
    }

    private fun until(what: String, seconds: Int, look: () -> Boolean) {
        val begun = System.currentTimeMillis()
        while (!look()) {
            if (System.currentTimeMillis() - begun > seconds * 1000L) {
                picture("failed")
                val log = listOf("aether.log", "data/labs/microkernel/qemu.log", "data/labs/microkernel/console.log").joinToString("\n") { name ->
                    name + ": " + File(context.filesDir, name).takeIf { it.exists() }?.readText()?.takeLast(1500)?.replace(Regex("[^\\n -~]"), " ")
                }
                fail("never happened: $what\n${SystemService.state}\n${page("document.body.innerText").take(3000)}\n$log")
            }
            Thread.sleep(400)
        }
        Log.i("AetherLab", "ok after ${(System.currentTimeMillis() - begun) / 1000} s: $what")
    }

    private fun press(name: String) {
        val find = "[...document.querySelectorAll('button')].find(b=>b.offsetParent&&b.textContent.trim()==='$name')"
        until("a button called $name", 40) { page("!!$find") == "true" }
        page("$find.click()")
    }

    private fun fill(name: String, value: String) =
        page("(()=>{const at=document.querySelector('#page [name=$name]');at.value='$value';at.dispatchEvent(new Event('input',{bubbles:true}));at.dispatchEvent(new Event('change',{bubbles:true}));return 1})()")

    private fun terminal() = page("document.querySelector('.xterm-rows').innerText.replaceAll('\\u00a0',' ')")

    private fun type(text: String) {
        if (page("document.activeElement.className") != "xterm-helper-textarea" || !keyboardIsUp()) {
            tap(".xterm-screen")
            until("the keyboard on the screen", 20) { keyboardIsUp() }
            Thread.sleep(1500) // it slides in, and takes no keys until it is there
        }
        tools.sendStringSync(text + "\n")
    }

    private fun keyboardIsUp(): Boolean {
        val answer = CompletableFuture<Boolean>()
        tools.runOnMainSync { answer.complete(activity.window.decorView.rootWindowInsets.isVisible(WindowInsets.Type.ime())) }
        return answer.get(5, TimeUnit.SECONDS)
    }

    /** Touch the middle of something on the page, as a finger does. */
    private fun tap(what: String) {
        page("document.querySelector('$what').scrollIntoView({block:'center'})")
        Thread.sleep(300)
        val at = JSONArray(page("JSON.stringify((r=>[r.x+r.width/2,r.y+r.height/2])(document.querySelector('$what').getBoundingClientRect()))"))
        val corner = IntArray(2)
        tools.runOnMainSync { activity.console.getLocationOnScreen(corner) }
        val scale = context.resources.displayMetrics.density
        val (x, y) = listOf(0, 1).map { corner[it] + at.getDouble(it).toFloat() * scale }
        val begun = SystemClock.uptimeMillis()
        for ((action, later) in listOf(MotionEvent.ACTION_DOWN to 0L, MotionEvent.ACTION_UP to 60L)) {
            val touch = MotionEvent.obtain(begun, begun + later, action, x, y, 0).apply { source = InputDevice.SOURCE_TOUCHSCREEN }
            assertTrue(tools.uiAutomation.injectInputEvent(touch, true))
            touch.recycle()
        }
    }

    private fun picture(name: String) {
        val shot = tools.uiAutomation.takeScreenshot() ?: return
        val about = ContentValues().apply { put(MediaStore.Downloads.DISPLAY_NAME, "aether-screen-$name.png") }
        context.contentResolver.openOutputStream(context.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, about)!!)!!
            .use { shot.compress(Bitmap.CompressFormat.PNG, 90, it) }
    }

    @Test fun theWholeSystemRunsInThisApp() {
        tools.uiAutomation.grantRuntimePermission(context.packageName, "android.permission.POST_NOTIFICATIONS")
        activity = tools.startActivitySync(Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) as MainActivity
        until("the system started", 180) { SystemService.state.ready || SystemService.state.failed }
        assertFalse(SystemService.state.step, SystemService.state.failed)
        until("the console opened, signed in", 60) { page("!!document.querySelector('.frame #page h1')") == "true" }
        Thread.sleep(1500)
        picture("1-start")

        page("location.hash='#/microkernel'")
        until("its page", 30) { page("document.querySelector('#page h1').textContent") == "Microkernel" }
        press("Start it")
        until("the microkernel's shell", 120) { terminal().contains("aether>") }
        type("write note.txt hello from the phone")
        type("cat note.txt")
        until("its answer to the keyboard", 30) { Regex("\\n\\s*hello from the phone").containsMatchIn(terminal()) }
        // The keyboard on the screen does not press keys: it hands over text.
        until("a keyboard that does not guess words", 10) { activity.console.plain }
        val about = EditorInfo()
        val hands = CompletableFuture<InputConnection?>()
        tools.runOnMainSync { hands.complete(activity.console.onCreateInputConnection(about)) }
        assertEquals(InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD, about.inputType and InputType.TYPE_MASK_VARIATION)
        val keyboard = hands.get(5, TimeUnit.SECONDS)!!
        for (letter in "write other.txt from the screen") {
            keyboard.commitText(letter.toString(), 1)
            Thread.sleep(30)
        }
        type("")
        type("cat other.txt")
        until("its answer to the keyboard on the screen", 30) { Regex("\\n\\s*from the screen").containsMatchIn(terminal()) }
        picture("2-microkernel")
        press("Turn it off")

        if (InstrumentationRegistry.getArguments().getString("linux") != "true") return
        page("location.hash='#/machines/new'")
        until("the form", 30) { page("!!document.querySelector('#page [name=os]')") == "true" }
        assertEquals("alpine", page("document.querySelector('#page [name=os]').value"))
        fill("name", "web")
        fill("cpus", "1")
        press("Make the machine")
        until("Linux was downloaded and turned on", 600) {
            val said = page("document.querySelector('#page').innerText")
            assertFalse(said.take(900), said.contains("could not be made"))
            page("location.hash") == "#/machines/web"
        }
        until("a root shell in Linux", 900) {
            type("id -un")
            Thread.sleep(1500)
            Regex("\\nroot").containsMatchIn(terminal())
        }
        // Names are looked up through the phone's own network.
        type("wget -q -O /dev/null https://example.com && echo net-\$((40+2))")
        until("the internet inside Linux", 90) { terminal().contains("net-42") }
        type("uname -sm")
        until("the kernel's own name", 30) { Regex("\\nLinux \\w+").containsMatchIn(terminal()) }
        picture("3-linux")
    }
}
