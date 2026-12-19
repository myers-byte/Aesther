package com.aether.device

import org.junit.Assert.*
import org.junit.Test

class RealmJournalTest {
    @Test fun canonicalEventsProduceDeterministicHashHeads() {
        val first = RealmJournal()
        val second = RealmJournal()
        first.record("realm.plan", linkedMapOf("workers" to "2", "backend" to "NATIVE"))
        second.record("realm.plan", linkedMapOf("backend" to "NATIVE", "workers" to "2"))
        assertEquals(first.summary()["head"], second.summary()["head"])
        assertTrue(first.verify())
        assertTrue(second.verify())
    }

    @Test fun eventOrderChangesTheChainHead() {
        val first = RealmJournal()
        val second = RealmJournal()
        first.record("realm.start", mapOf("id" to "r1"))
        first.record("realm.stop", mapOf("id" to "r1"))
        second.record("realm.stop", mapOf("id" to "r1"))
        second.record("realm.start", mapOf("id" to "r1"))
        assertNotEquals(first.summary()["head"], second.summary()["head"])
    }

    @Test fun journalRemainsVerifiableAfterBoundedRetention() {
        val journal = RealmJournal(capacity = 8)
        repeat(40) { journal.record("realm.step", mapOf("index" to it.toString())) }
        assertTrue(journal.verify())
        assertEquals("8", journal.summary()["retainedEvents"])
        assertEquals("40", journal.summary()["sequence"])
    }

    @Test(expected = IllegalArgumentException::class)
    fun oversizedJournalFieldIsRejected() {
        RealmJournal().record("realm.event", mapOf("payload" to "x".repeat(257)))
    }
}
