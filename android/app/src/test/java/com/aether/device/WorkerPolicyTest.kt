package com.aether.device

import org.junit.Assert.assertEquals
import org.junit.Test

class WorkerPolicyTest {
    @Test fun normalThermalsUseHalfLogicalCores() {
        assertEquals(4, WorkerPolicy.calculate(8, 0.60, 0).workers)
    }

    @Test fun constrainedMemoryCapsWorkers() {
        assertEquals(1, WorkerPolicy.calculate(8, 0.10, 0).workers)
    }

    @Test fun elevatedThermalsReduceWorkers() {
        assertEquals(2, WorkerPolicy.calculate(8, 0.60, 2).workers)
    }

    @Test fun criticalThermalsAlwaysUseSingleWorker() {
        assertEquals(1, WorkerPolicy.calculate(8, 0.60, 4).workers)
    }

    @Test fun invalidCoreCountStillProvidesOneWorker() {
        assertEquals(1, WorkerPolicy.calculate(0, 0.60, 0).workers)
    }
}
