package com.aether.device

import java.security.MessageDigest
import kotlin.math.ceil
import kotlin.math.exp
import kotlin.math.ln
import kotlin.math.ln1p
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.sqrt

/**
 * Tests for physical noise, following NIST SP 800-90B.
 *
 * These are the standard's calculations, not a certificate: only an accredited laboratory can
 * validate an entropy source. Every estimate here is an upper limit on what may be credited.
 */
object EntropyTests {
    private const val FALSE_ALARM = 1.0 / (1 shl 20)

    fun log2(value: Double) = ln(value) / ln(2.0)

    /** The smallest count that a healthy source exceeds with probability below 2^-20 (section 4.4.2). */
    fun proportionCutoff(minEntropy: Double, window: Int): Int {
        val p = 2.0.pow(-minEntropy)
        if (p >= 1.0) return window + 1
        // Add up the binomial's far tail, in logarithms so that nothing rounds to zero.
        var logTerm = window * ln(p)
        var tail = 0.0
        for (matches in window downTo 0) {
            tail += exp(logTerm)
            if (tail > FALSE_ALARM) return matches + 1
            logTerm += ln(matches.toDouble() / (window - matches + 1)) + ln1p(-p) - ln(p)
        }
        return 1
    }

    /** Watches a source while it runs. Once it fails it stays failed until the source is restarted. */
    class Health(claimedMinEntropy: Double, private val window: Int = 512) {
        val repetitionCutoff = 1 + ceil(20 / claimedMinEntropy).toInt()
        val proportionCutoff = proportionCutoff(claimedMinEntropy, window)
        var failure: String? = null
            private set
        var samples = 0L
            private set
        private var last = Int.MIN_VALUE
        private var run = 0
        private var anchor = 0
        private var seen = 0
        private var matches = 0

        fun add(sample: Int): Boolean {
            samples++
            run = if (sample == last) run + 1 else 1
            last = sample
            if (run >= repetitionCutoff) failure = failure ?: "stuck: the same value $run times"
            if (seen == 0) {
                anchor = sample
                matches = 1
            } else if (sample == anchor) {
                matches++
                if (matches >= proportionCutoff) failure = failure ?: "one value fills $matches of $window samples"
            }
            seen = (seen + 1) % window
            return failure == null
        }
    }

    /** Section 6.3.1: how often the most common value appears, at the top of its confidence range. */
    fun mostCommonValue(samples: IntArray): Double {
        require(samples.size >= 2)
        val highest = samples.groupBy { it }.maxOf { it.value.size }.toDouble() / samples.size
        val upper = min(1.0, highest + 2.576 * sqrt(highest * (1 - highest) / (samples.size - 1)))
        return -log2(upper)
    }

    /** Section 6.3.3 on the lowest bit: the likeliest 128-bit path of a two-state chain, per bit. */
    fun markovBit(samples: IntArray): Double {
        require(samples.size >= 2)
        val from = IntArray(2)
        val pair = Array(2) { IntArray(2) }
        for (i in 0 until samples.size - 1) {
            from[samples[i] and 1]++
            pair[samples[i] and 1][samples[i + 1] and 1]++
        }
        val ones = samples.count { it and 1 == 1 }.toDouble() / samples.size
        fun step(a: Int, b: Int) = if (from[a] == 0) 0.0 else pair[a][b].toDouble() / from[a]
        fun lg(p: Double) = if (p <= 0) Double.NEGATIVE_INFINITY else log2(p)
        fun times(count: Int, p: Double) = if (count == 0) 0.0 else count * lg(p)
        val p0 = 1 - ones
        val paths = doubleArrayOf(
            lg(p0) + times(127, step(0, 0)),
            lg(p0) + times(64, step(0, 1)) + times(63, step(1, 0)),
            lg(p0) + lg(step(0, 1)) + times(126, step(1, 1)),
            lg(ones) + lg(step(1, 0)) + times(126, step(0, 0)),
            lg(ones) + times(64, step(1, 0)) + times(63, step(0, 1)),
            lg(ones) + times(127, step(1, 1))
        )
        return min(1.0, -paths.max() / 128)
    }

    /** How well the previous sample predicts the next one; catches slow drift that value counts miss. */
    fun lagPrediction(samples: IntArray, lags: Int = 16): Double {
        var best = 0.0
        for (lag in 1..min(lags, samples.size / 2)) {
            var hits = 0
            for (i in lag until samples.size) if (samples[i] == samples[i - lag]) hits++
            val n = samples.size - lag
            val p = hits.toDouble() / n
            best = max(best, min(1.0, p + 2.576 * sqrt(p * (1 - p) / (n - 1))))
        }
        return if (best <= 0) 8.0 else -log2(best)
    }

    data class Estimate(val perSample: Double, val mostCommon: Double, val lag: Double, val lowBit: Double)

    /** The lowest estimate wins. A predictable lowest bit caps the whole sample. */
    fun estimate(samples: IntArray): Estimate {
        val common = mostCommonValue(samples)
        val lag = lagPrediction(samples)
        val bit = markovBit(samples)
        return Estimate(max(0.0, min(min(common, lag), 8 * bit)), common, lag, bit)
    }

    /**
     * Turn raw noise into 32 random bytes. It asks for twice the noise that the output needs, because
     * the estimate is ours and nobody has checked it (section 3.1.5.1.2 needs 64 bits spare).
     */
    class Conditioner(private val creditPerSample: Double) {
        private val digest = MessageDigest.getInstance("SHA-256")
        private var gathered = 0.0
        val ready get() = gathered >= 512

        fun add(sample: Int) {
            digest.update(byteArrayOf((sample shr 8).toByte(), sample.toByte()))
            gathered += creditPerSample
        }

        /** Combined with the system's own generator, so a bad sensor can never weaken the result. */
        fun finish(system: ByteArray): ByteArray {
            check(ready) { "not enough noise has been gathered" }
            require(system.size == 32)
            val noise = digest.digest()
            gathered = 0.0
            return MessageDigest.getInstance("SHA-256").run {
                update("AETHER sensor entropy v1".toByteArray())
                update(noise)
                digest(system)
            }
        }
    }
}
