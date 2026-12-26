// road2osm - Copyright (C) 2026 Ejderhan Sarp Bayram
// SPDX-License-Identifier: GPL-3.0-only

package org.road2osm.recorder

import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.Locale
import java.util.zip.ZipInputStream
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class SessionTest {
    private lateinit var folder: File
    private val start = 5_000_000_000L
    private val language = Locale.getDefault()

    @Before
    fun before() {
        // Türkçede ondalık ayırıcı virgüldür; CSV dosyası bundan etkilenmemeli.
        Locale.setDefault(Locale.forLanguageTag("tr"))
        folder = File.createTempFile("session", "").apply { delete() }
    }

    @After
    fun after() {
        Locale.setDefault(language)
        folder.deleteRecursively()
    }

    private fun session() = Session(folder, start, 1_700_000_000_000L)
    private fun lines(name: String) = File(folder, name).readLines()

    @Test
    fun columnsFollowSensorLogger() {
        session().apply {
            motion("Gravity", start + 1_500_000_000L, 1f, 2f, 9.5f)
            location(start + 2_000_000_000L, 40.5, -40.25, 3.5f, 12.0, 8.25f, 90f)
            close()
        }
        assertEquals(listOf("time,seconds_elapsed,z,y,x", "1700000001500000000,1.500000,9.5,2.0,1.0"), lines("Gravity.csv"))
        assertEquals("1700000002000000000,2.000000,3.5,8.25,90.0,12.0,-40.25,40.5", lines("Location.csv")[1])
    }

    @Test
    fun marksCanBeUndone() {
        val session = session()
        session.marks(listOf(Mark(Kind.BUMP, 1.25, 1.25), Mark(Kind.ROUGH_ROAD, 2.0, 9.5)))
        assertEquals("1700000001250000000,1.250,1.250,bump", lines("Marks.csv")[1])
        assertEquals("1700000002000000000,2.000,9.500,rough road", lines("Marks.csv")[2])
        session.marks(emptyList())
        assertEquals(1, lines("Marks.csv").size)
    }

    @Test
    fun zipHoldsEveryFile() {
        val session = session()
        assertFalse(Session.isUseful(folder))
        session.metadata("record", Vehicle.CAR_LOADED)
        session.location(start, 40.0, -40.0, 3f, 0.0, 0f, 0f)
        session.close()
        assertTrue(Session.isUseful(folder))
        val bytes = ByteArrayOutputStream().also { Session.zip(folder, it) }.toByteArray()
        val names = ZipInputStream(ByteArrayInputStream(bytes)).use { zip -> generateSequence { zip.nextEntry }.map { it.name }.toList() }
        assertEquals(listOf("Location.csv", "Metadata.csv"), names)
        assertTrue(lines("Metadata.csv")[1].contains("record,car-loaded"))
    }
}
