// road2osm - Copyright (C) 2026 Ejderhan Sarp Bayram
// SPDX-License-Identifier: GPL-3.0-only

package org.road2osm.recorder

import java.io.BufferedWriter
import java.io.File
import java.io.OutputStream
import java.util.Locale
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

enum class Vehicle(val id: String) { CAR("car"), CAR_LOADED("car-loaded"), BICYCLE("bicycle") }

enum class Kind(val id: String) {
    BUMP("bump"), POTHOLE("pothole"), ROUGH_ROAD("rough road"), SURFACE_CHANGE("surface change")
}

/** Bir işaret; süreler kaydın başından itibaren saniye. Uzun yerlerde (kötü yol) end sonradan dolar. */
data class Mark(val kind: Kind, val start: Double, var end: Double)

/**
 * Bir kaydın CSV dosyaları. Biçim Sensor Logger ile aynıdır.
 *
 * Ölçümler geldikçe diske yazılır; uygulama kapanırsa klasör kalır ve sonra zip yapılır.
 * startNanos: kaydın başladığı an (elapsedRealtimeNanos), startMillis: aynı anın takvim saati.
 */
class Session(val folder: File, private val startNanos: Long, private val startMillis: Long) {
    private val writers = HashMap<String, BufferedWriter>()
    private var closed = false

    init {
        folder.mkdirs()
    }

    fun seconds(nanos: Long) = (nanos - startNanos) / 1e9

    @Synchronized
    fun metadata(mode: String, vehicle: Vehicle?) {
        File(folder, "Metadata.csv").writeText(
            "version,platform,app,mode,vehicle,recording epoch time\n1,android,road2osm,$mode,${vehicle?.id ?: ""},$startMillis\n"
        )
    }

    /** x, y, z: Sensor Logger gibi z, y, x sırasıyla yazılır. */
    fun motion(name: String, nanos: Long, x: Float, y: Float, z: Float) =
        row("$name.csv", "time,seconds_elapsed,z,y,x", nanos, "$z,$y,$x")

    fun location(nanos: Long, latitude: Double, longitude: Double, accuracy: Float, altitude: Double, speed: Float, bearing: Float) =
        row(
            "Location.csv", "time,seconds_elapsed,horizontalAccuracy,speed,bearing,altitude,longitude,latitude",
            nanos, "$accuracy,$speed,$bearing,$altitude,$longitude,$latitude"
        )

    @Synchronized
    private fun row(file: String, header: String, nanos: Long, values: String) {
        if (closed) return // geç gelen ölçüm biten dosyayı baştan açmasın
        val writer = writers.getOrPut(file) {
            File(folder, file).bufferedWriter().apply { write(header); write("\n") }
        }
        val time = startMillis * 1_000_000 + (nanos - startNanos)
        writer.write("$time,${String.format(Locale.ROOT, "%.6f", seconds(nanos))},$values\n")
    }

    /** İşaretler az olduğundan her değişiklikte dosya baştan yazılır; geri alma da böylece kolaydır. */
    @Synchronized
    fun marks(marks: List<Mark>) {
        val rows = marks.joinToString("") {
            val time = startMillis * 1_000_000 + (it.start * 1e9).toLong()
            String.format(Locale.ROOT, "%d,%.3f,%.3f,%s\n", time, it.start, it.end, it.kind.id)
        }
        val temporary = File(folder, "Marks.tmp")
        temporary.writeText("time,seconds_elapsed,seconds_end,kind\n$rows")
        temporary.renameTo(File(folder, "Marks.csv"))
    }

    @Synchronized
    fun flush() = writers.values.forEach { it.flush() }

    @Synchronized
    fun close() {
        writers.values.forEach { it.close() }
        writers.clear()
        closed = true
    }

    companion object {
        /** Konum hiç gelmediyse kaydın kullanılacak bir yanı yoktur. */
        fun isUseful(folder: File) = File(folder, "Location.csv").length() > 0

        fun zip(folder: File, output: OutputStream) {
            ZipOutputStream(output.buffered()).use { zip ->
                folder.listFiles { file -> file.extension == "csv" }!!.sortedBy { it.name }.forEach { file ->
                    zip.putNextEntry(ZipEntry(file.name))
                    file.inputStream().use { it.copyTo(zip) }
                    zip.closeEntry()
                }
            }
        }
    }
}
