// road2osm - Copyright (C) 2026 Ejderhan Sarp Bayram
// SPDX-License-Identifier: GPL-3.0-only
package org.road2osm.recorder

import java.io.File
import java.io.FileInputStream
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test

/** Telefonun puanları bilgisayarınkiyle aynı mı? Dosyaları make_fixture.py üretir. */
class ScoreTest {
    private fun open(name: String) = javaClass.getResourceAsStream("/$name")!!

    @Test
    fun scoresMatchTheDesktop() {
        val drive = Drive.read(open("synthetic.zip"))
        val lines = open("expected.txt").bufferedReader().readLines()
        assertEquals(lines[0].toDouble(), drive.length, 0.01)
        for (size in listOf(25, 100)) {
            val expected = lines.drop(1).map { it.split(" ") }.filter { it[0].toInt() == size }
            val found = drive.segments(size.toDouble())
            assertEquals(expected.map { it[1].toInt() }, found.map { it.index })
            for ((row, segment) in expected.zip(found)) {
                val name = "$size m, ${segment.index}"
                assertEquals(name, row[2].toDouble(), segment.score, 0.0001)
                assertEquals(name, row[3].toDouble(), segment.speed, 0.001)
                if (row[4] == "nan") assertTrue(name, segment.tilt.isNaN()) else assertEquals(name, row[4].toDouble(), segment.tilt, 0.001)
                assertEquals(name, row[5] == "1", segment.turning)
            }
        }
    }

    @Test
    fun longRecordingIsFast() {
        val file = File(System.getProperty("java.io.tmpdir"), "road2osm-long.zip")
        assumeTrue(file.exists())
        val start = System.nanoTime()
        val drive = FileInputStream(file).use { Drive.read(it) }
        println("LONG ${drive.length} m, ${drive.segments(25.0).size} segments, ${(System.nanoTime() - start) / 1_000_000} ms")
    }

    @Test(expected = AnalysisError::class)
    fun markFilesAreRefused() {
        val folder = File.createTempFile("marks", "").apply { delete(); mkdirs() }
        File(folder, "Location.csv").writeText("time,seconds_elapsed,horizontalAccuracy,longitude,latitude\n0,0,4,-40,40\n0,1,4,-40,40.001\n")
        val bytes = java.io.ByteArrayOutputStream().also { Session.zip(folder, it) }.toByteArray()
        folder.deleteRecursively()
        Drive.read(bytes.inputStream())
    }
}
