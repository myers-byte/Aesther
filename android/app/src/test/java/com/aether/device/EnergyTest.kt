package com.aether.device

import org.junit.Assert.*
import org.junit.Test

class EnergyTest {
    private val base = Energy.Reading(500_000, 4000, 90, true, true, 300, 0)

    @Test fun powerUsesBothReportingStyles() {
        assertEquals(2000.0, Energy.milliwatts(base)!!, 0.01)
        assertEquals(-2000.0, Energy.milliwatts(base.copy(microamps = -500_000, charging = false))!!, 0.01)
        assertEquals(-2000.0, Energy.milliwatts(base.copy(microamps = 500, charging = false))!!, 0.01) // milliamps
        assertNull(Energy.milliwatts(base.copy(microamps = Long.MIN_VALUE)))
    }

    @Test fun heavyWorkWaitsForSparePower() {
        assertNull(Energy.mayRunHeavyWork(base))
        assertNotNull(Energy.mayRunHeavyWork(base.copy(plugged = false)))
        assertNotNull(Energy.mayRunHeavyWork(base.copy(percent = 79)))
        assertNotNull(Energy.mayRunHeavyWork(base.copy(thermalStatus = 2)))
        assertNotNull(Energy.mayRunHeavyWork(base.copy(decidegrees = 420)))
    }

    @Test fun meterAddsPowerAndSkipsGaps() {
        val meter = Energy.Meter()
        meter.add(0, 1000.0)
        meter.add(2000, 3000.0)
        assertEquals(4.0, meter.joules, 1e-9)
        meter.add(60_000, 3000.0)
        assertEquals(4.0, meter.joules, 1e-9)
        assertEquals(2.0, meter.seconds, 1e-9)
    }
}
