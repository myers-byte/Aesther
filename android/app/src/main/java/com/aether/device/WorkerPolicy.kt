package com.aether.device

internal data class WorkerBudget(val workers: Int, val thermalStatus: Int, val freeMemoryRatio: Double)

internal object WorkerPolicy {
    fun calculate(cores: Int, freeRatio: Double, thermal: Int): WorkerBudget {
        val safeCores = cores.coerceAtLeast(1)
        val safeRatio = freeRatio.coerceIn(0.0, 1.0)
        val count = when {
            thermal >= 4 || safeRatio < 0.12 -> 1
            thermal >= 2 || safeRatio < 0.22 -> (safeCores / 4).coerceAtLeast(1)
            else -> (safeCores / 2).coerceAtLeast(1)
        }
        return WorkerBudget(count, thermal.coerceAtLeast(0), safeRatio)
    }
}
