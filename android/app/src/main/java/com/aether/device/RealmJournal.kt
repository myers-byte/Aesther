package com.aether.device

import java.security.MessageDigest
import java.util.ArrayDeque

/**
 * Bounded, deterministic, in-memory ECHO journal for device realm decisions.
 * It never writes to shared storage or changes Android host state.
 */
internal class RealmJournal(private val capacity: Int = 128) {
    data class Entry(
        val sequence: Long,
        val kind: String,
        val payload: String,
        val previousHash: String,
        val digest: String
    )

    private val entries = ArrayDeque<Entry>()
    private var anchorHash = GENESIS
    private var anchorSequence = 0L
    private var sequence = 0L
    private var currentHead = GENESIS

    init { require(capacity in 8..4096) }

    @Synchronized
    fun record(kind: String, fields: Map<String, String>): String {
        require(kind.matches(Regex("[a-zA-Z0-9._-]{1,48}"))) { "invalid journal event kind" }
        require(fields.size <= 16) { "too many journal fields" }
        require(fields.all { it.key.length in 1..48 && it.value.length <= 256 }) {
            "journal field exceeds bounded contract"
        }
        val canonical = fields.toSortedMap().entries.joinToString("|") {
            escape(it.key) + "=" + escape(it.value)
        }
        val next = sequence + 1
        val digest = sha256("$currentHead|$next|$kind|$canonical")
        entries.addLast(Entry(next, kind, canonical, currentHead, digest))
        sequence = next
        currentHead = digest
        while (entries.size > capacity) {
            val removed = entries.removeFirst()
            anchorHash = removed.digest
            anchorSequence = removed.sequence
        }
        return currentHead
    }

    @Synchronized
    fun verify(): Boolean {
        var previous = anchorHash
        var expectedSequence = anchorSequence
        for (entry in entries) {
            expectedSequence += 1
            if (entry.sequence != expectedSequence || entry.previousHash != previous) return false
            val calculated = sha256("${entry.previousHash}|${entry.sequence}|${entry.kind}|${entry.payload}")
            if (calculated != entry.digest) return false
            previous = entry.digest
        }
        return previous == currentHead && expectedSequence == sequence
    }

    @Synchronized
    fun summary(): Map<String, String> = mapOf(
        "sequence" to sequence.toString(),
        "retainedEvents" to entries.size.toString(),
        "head" to currentHead,
        "verified" to verify().toString(),
        "mode" to "bounded_in_memory_hash_chain"
    )

    private fun escape(value: String): String = value
        .replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("\n", "\\n")
        .replace("\r", "\\r")

    private fun sha256(value: String): String =
        MessageDigest.getInstance("SHA-256")
            .digest(value.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }

    companion object {
        private const val GENESIS = "0000000000000000000000000000000000000000000000000000000000000000"
    }
}
