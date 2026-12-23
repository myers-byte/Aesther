package com.aether.device

import java.security.SecureRandom
import org.junit.Assert.*
import org.junit.Test

class EntropyTestsTest {
    private val random = SecureRandom()
    private fun noise(count: Int, values: Int) = IntArray(count) { random.nextInt(values) }

    @Test fun cutoffsMatchTheStandard() {
        // SP 800-90B section 4.4.2, table 2: window 512
        assertEquals(410, EntropyTests.proportionCutoff(0.5, 512))
        assertEquals(311, EntropyTests.proportionCutoff(1.0, 512))
        assertEquals(177, EntropyTests.proportionCutoff(2.0, 512))
        assertEquals(62, EntropyTests.proportionCutoff(4.0, 512))
        assertEquals(13, EntropyTests.proportionCutoff(8.0, 512))
        assertEquals(21, EntropyTests.Health(1.0).repetitionCutoff)
    }

    @Test fun healthyNoisePassesAndBrokenSensorsFail() {
        val healthy = EntropyTests.Health(4.0)
        noise(200_000, 256).forEach { healthy.add(it) }
        assertNull(healthy.failure)
        val stuck = EntropyTests.Health(1.0)
        repeat(30) { stuck.add(7) }
        assertTrue(stuck.failure!!.startsWith("stuck"))
        val biased = EntropyTests.Health(4.0)
        repeat(2000) { biased.add(if (it % 3 == 0) it else 5) }
        assertNotNull(biased.failure)
        repeat(1000) { biased.add(random.nextInt()) }
        assertNotNull("a failed source stays failed", biased.failure)
    }

    @Test fun estimatesFollowTheTruth() {
        assertEquals(4.0, EntropyTests.estimate(noise(50_000, 16)).perSample, 0.15)
        assertEquals(0.0, EntropyTests.estimate(IntArray(5000) { 3 }).perSample, 1e-9)
        // A counter uses every value equally often, but its lowest bit is perfectly predictable.
        assertTrue(EntropyTests.estimate(IntArray(50_000) { it and 255 }).perSample < 0.1)
        // A signal that hardly moves is caught by comparing neighbours.
        var level = 100
        val drift = IntArray(50_000) { if (random.nextInt(20) == 0) level += random.nextInt(3) - 1; level }
        assertTrue(EntropyTests.estimate(drift).perSample < 0.3)
    }

    @Test fun outputNeedsEnoughNoiseAndChangesWithIt() {
        val system = ByteArray(32)
        val short = EntropyTests.Conditioner(1.0)
        repeat(511) { short.add(it) }
        assertThrows(IllegalStateException::class.java) { short.finish(system) }
        fun make(last: Int) = EntropyTests.Conditioner(1.0).run {
            repeat(511) { add(it) }
            add(last)
            finish(system)
        }
        assertArrayEquals(make(1), make(1))
        assertFalse(make(1).contentEquals(make(2)))
    }
}
