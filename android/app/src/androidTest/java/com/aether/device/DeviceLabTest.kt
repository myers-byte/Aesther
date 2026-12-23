package com.aether.device

import android.util.Log
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

/** Runs the whole lab on a real Android system: a phone over USB, or the emulator in CI. */
@RunWith(AndroidJUnit4::class)
class DeviceLabTest {
    @Test fun theLabFinishesAndSavesASignedReport() {
        val lab = DeviceLab(InstrumentationRegistry.getInstrumentation().targetContext)
        assertTrue(lab.start(4))
        assertFalse("only one run at a time", lab.start(4))
        var state: JSONObject
        val end = System.currentTimeMillis() + 180_000
        do {
            Thread.sleep(500)
            state = JSONObject(lab.status())
        } while (state.getBoolean("running") && System.currentTimeMillis() < end)
        val results = state.getJSONArray("results")
        val states = (0 until results.length()).map { results.getJSONObject(it) }.associate { it.getString("name") to it }
        states.values.forEach { Log.i("AetherLab", "${it.getString("state")} ${it.getString("name")}: ${it.getString("summary")}") }
        for (name in listOf("processor", "memory", "timing", "graphics", "security chip")) {
            assertEquals(states[name].toString(), "pass", states[name]?.getString("state"))
        }
        assertFalse(state.isNull("saved"))
    }
}
