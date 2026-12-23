package com.aether.device

/** Battery arithmetic, and the rule for when heavy work may run. Pure, so it is tested off the phone. */
object Energy {
    data class Reading(
        val microamps: Long, // as Android reports it; the sign differs between makers
        val millivolts: Int,
        val percent: Int,
        val plugged: Boolean,
        val charging: Boolean,
        val decidegrees: Int,
        val thermalStatus: Int
    )

    /** Power through the battery in milliwatts. Positive means the battery is filling. Null if not reported. */
    fun milliwatts(reading: Reading): Double? {
        if (reading.microamps == Long.MIN_VALUE || reading.microamps == 0L || reading.millivolts <= 0) return null
        // Some phones report milliamps in the microamp field. No phone idles below 1 mA with its screen on.
        val amps = kotlin.math.abs(reading.microamps).let { if (it < 10_000) it / 1e3 else it / 1e6 }
        val watts = amps * reading.millivolts / 1000.0
        return (if (reading.charging) watts else -watts) * 1000
    }

    /** Heavy work waits for power that would otherwise go to waste, and never for a hot phone. */
    fun mayRunHeavyWork(reading: Reading): String? = when {
        reading.thermalStatus >= 2 || reading.decidegrees >= 420 -> "the phone is warm"
        !reading.plugged -> "the phone is running on its battery"
        reading.percent < 80 -> "the battery is still filling"
        else -> null
    }

    /** Adds power over time. Gaps longer than ten seconds are left out instead of guessed. */
    class Meter {
        private var last: Pair<Long, Double>? = null
        var joules = 0.0
            private set
        var seconds = 0.0
            private set

        fun add(millis: Long, milliwatts: Double) {
            last?.let { (then, power) ->
                val gap = (millis - then) / 1000.0
                if (gap > 0 && gap <= 10) {
                    joules += (power + milliwatts) / 2 / 1000 * gap
                    seconds += gap
                }
            }
            last = millis to milliwatts
        }
    }
}
