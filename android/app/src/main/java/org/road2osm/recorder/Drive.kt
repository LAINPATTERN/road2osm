// road2osm - Copyright (C) 2026 Ejderhan Sarp Bayram
// SPDX-License-Identifier: GPL-3.0-only
package org.road2osm.recorder

import java.io.BufferedReader
import java.io.InputStream
import java.util.zip.ZipInputStream
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.sin
import kotlin.math.sqrt

class AnalysisError(message: String) : Exception(message)

/** Bir parçanın puanı; alanlar bilgisayardaki roughness.Score ile aynıdır. */
class Segment(val index: Int, val score: Double, val speed: Double, val tilt: Double, val turning: Boolean)

/**
 * Bir kaydın incelemesi: road2osm/route.py ve roughness.py dosyalarının telefondaki karşılığı.
 *
 * Sabitler ve adımlar oradakiyle aynı kalmalıdır; ScoreTest ikisini aynı kayıtta karşılaştırır.
 * Rota, kaydın kendi GPS çizgisidir.
 */
class Drive private constructor(track: Track) {
    private val t = track.t
    private val route = Route(track)
    private val at = route.positions(track)
    private val shake: DoubleArray
    private val usable: BooleanArray
    private val lean: DoubleArray
    private val leanStart: Double
    val length = route.length

    /** Her metredeki en büyük dikey ivme (m/s²); ölçülmediyse NaN. */
    val peaks = FloatArray(ceil(length).toInt()) { Float.NaN }

    init {
        val touched = handled(track)
        val speed = speeds()
        usable = BooleanArray(t.size) { speed[it] >= MIN_SPEED_KMH && !touched[it] }
        shake = bandPass(t, vertical(track))
        for (i in t.indices) if (!at[i].isNaN() && !touched[i]) {
            val k = at[i].toInt()
            val value = abs(shake[i]).toFloat()
            if (peaks[k].isNaN() || value > peaks[k]) peaks[k] = value
        }
        val tilt = tilt(track)
        leanStart = tilt.first
        lean = tilt.second
    }

    /** Rotanın verilen metresindeki yer; x doğu, y kuzey, metre. */
    fun place(metre: Double) = route.place(metre)

    fun segments(size: Double): List<Segment> {
        val count = ceil(length / size).toInt()
        val squares = DoubleArray(count)
        val samples = IntArray(count)
        val seconds = DoubleArray(count)
        val metres = DoubleArray(count)
        for (i in t.indices) {
            if (!usable[i]) continue
            val k = (at[i] / size).toInt()
            squares[k] += shake[i] * shake[i]
            samples[k]++
            if (i > 0 && usable[i - 1] && (at[i - 1] / size).toInt() == k) {
                seconds[k] += t[i] - t[i - 1]
                metres[k] += at[i] - at[i - 1]
            }
        }
        return (0 until count).mapNotNull { k ->
            val start = k * size
            val end = min(start + size, length)
            if (samples[k] < 2 || seconds[k] <= 0 || metres[k] < MIN_COVERAGE * (end - start)) return@mapNotNull null
            val speed = metres[k] / seconds[k] * 3.6
            val score = sqrt(squares[k] / samples[k]) * (REFERENCE_KMH / speed).pow(SPEED_EXPONENT)
            var all = 0
            var straight = 0
            var sum = 0.0
            for (j in max(0, ceil((start - leanStart) / TILT_STEP_M).toInt()) until lean.size) {
                if (leanStart + j * TILT_STEP_M >= end) break
                all++
                if (!lean[j].isNaN()) { straight++; sum += lean[j] * lean[j] }
            }
            val turning = all > 0 && straight < all / 2.0
            Segment(k, score, speed, if (straight > 0 && !turning) sqrt(sum / straight) else Double.NaN, turning)
        }
    }

    private fun speeds(): DoubleArray {
        val known = t.indices.filter { !at[it].isNaN() }.toIntArray()
        if (known.isEmpty()) return DoubleArray(t.size) { Double.NaN }
        val time = DoubleArray(known.size) { t[known[it]] }
        val place = DoubleArray(known.size) { at[known[it]] }
        fun edge(shift: Double) = DoubleArray(t.size) { (t[it] + shift).coerceIn(time.first(), time.last()) }
        val early = edge(-SPEED_WINDOW_S / 2)
        val late = edge(SPEED_WINDOW_S / 2)
        val from = interpolate(early, time, place)
        val to = interpolate(late, time, place)
        return DoubleArray(t.size) {
            if (at[it].isNaN()) Double.NaN else (to[it] - from[it]) / max(late[it] - early[it], 1e-9) * 3.6
        }
    }

    private fun handled(track: Track): BooleanArray {
        val width = max(1, Math.round(HANDLED_WINDOW_S / step(t)).toInt())
        val sums = track.gyro.map { prefix(it) }
        val times = t.indices.filter { i ->
            val last = min(t.size, i + (width - 1) / 2 + 1)
            val first = max(0, i + (width - 1) / 2 - width + 1)
            sqrt(sums.sumOf { val mean = (it[last] - it[first]) / width; mean * mean }) > HANDLED_RAD_S
        }.map { t[it] }.toDoubleArray()
        if (times.isEmpty()) return BooleanArray(t.size)
        return BooleanArray(t.size) {
            val after = search(times, t[it])
            val next = abs(t[it] - times[after.coerceAtMost(times.size - 1)])
            val previous = abs(t[it] - times[(after - 1).coerceIn(0, times.size - 1)])
            min(next, previous) <= HANDLED_MARGIN_S
        }
    }

    private fun vertical(track: Track) = DoubleArray(t.size) { i ->
        val size = sqrt(track.gravity.sumOf { it[i] * it[i] })
        if (size < 1) throw AnalysisError("gravity")
        (0..2).sumOf { track.acc[it][i] * track.gravity[it][i] } / size
    }

    /** Başlangıç metresi ve her TILT_STEP_M'deki eğim (derece); keskin dönüşte NaN. */
    private fun tilt(track: Track): Pair<Double, DoubleArray> {
        val angle = Array(4) { DoubleArray(t.size) } // üç eksen ve yön
        val sum = DoubleArray(4)
        for (i in t.indices) {
            if (usable[i]) {
                val size = sqrt(track.gravity.sumOf { it[i] * it[i] })
                val yaw = (0..2).sumOf { track.gyro[it][i] * track.gravity[it][i] / size }
                val dt = when (i) {
                    0 -> t[1] - t[0]
                    t.size - 1 -> t[i] - t[i - 1]
                    else -> (t[i + 1] - t[i - 1]) / 2
                }
                for (a in 0..2) sum[a] += (track.gyro[a][i] - yaw * track.gravity[a][i] / size) * dt
                sum[3] += yaw * dt
            }
            for (a in 0..3) angle[a][i] = Math.toDegrees(sum[a])
        }
        val kept = ArrayList<Int>()
        for (i in t.indices) if (usable[i] && (kept.isEmpty() || at[i] > at[kept.last()])) kept += i
        if (kept.size < 2) return 0.0 to DoubleArray(0)
        val place = DoubleArray(kept.size) { at[kept[it]] }
        val grid = DoubleArray(ceil((place.last() - place.first()) / TILT_STEP_M).toInt()) { place.first() + it * TILT_STEP_M }
        val half = Math.round(TILT_WINDOW_M / TILT_STEP_M).toInt() / 2
        if (grid.size < 2 * half + 1) return 0.0 to DoubleArray(0)
        val along = angle.map { column -> interpolate(grid, place, DoubleArray(kept.size) { column[kept[it]] }) }
        val sums = along.map { prefix(it) }
        return place.first() to DoubleArray(grid.size) { i ->
            val first = max(0, i - half)
            val last = min(grid.size - 1, i + half)
            if (abs(along[3][last] - along[3][first]) > SHARP_TURN_DEG) Double.NaN
            else sqrt((0..2).sumOf { a ->
                val off = along[a][i] - (sums[a][last + 1] - sums[a][first]) / (last + 1 - first)
                off * off
            })
        }
    }

    companion object {
        private const val REFERENCE_KMH = 30.0
        private const val SPEED_EXPONENT = 0.85
        private const val LOW_HZ = 1.0
        private const val HIGH_HZ = 20.0
        private const val MIN_SPEED_KMH = 2.0
        private const val SPEED_WINDOW_S = 5.0
        private const val TILT_WINDOW_M = 20.0
        private const val TILT_STEP_M = 0.25
        private const val SHARP_TURN_DEG = 45.0
        private const val MIN_COVERAGE = 0.5
        private const val HANDLED_RAD_S = 1.5
        private const val HANDLED_WINDOW_S = 0.5
        private const val HANDLED_MARGIN_S = 1.0

        /** Kaydın zip dosyasını okuyup hesaplar; uzun sürer, ana iş parçacığında çağrılmamalıdır. */
        fun read(zip: InputStream): Drive = Drive(Track.read(zip))

        private fun step(t: DoubleArray) = median(DoubleArray(t.size - 1) { t[it + 1] - t[it] })

        /** LOW_HZ-HIGH_HZ dışını siler. */
        private fun bandPass(t: DoubleArray, values: DoubleArray): DoubleArray {
            val step = step(t)
            val count = ceil((t.last() + step - t.first()) / step).toInt()
            val grid = DoubleArray(count) { t.first() + it * step }
            val real = interpolate(grid, t, values)
            val imaginary = DoubleArray(count)
            anyLengthFourier(real, imaginary)
            for (k in 0 until count) {
                val frequency = min(k, count - k) / (count * step)
                // Ters dönüşüm, eşleniğin düz dönüşümüdür; sonuç gerçek olduğundan sanal kısım gerekmez.
                val keep = if (frequency < LOW_HZ || frequency > HIGH_HZ) 0.0 else 1.0 / count
                real[k] *= keep
                imaginary[k] *= -keep
            }
            anyLengthFourier(real, imaginary)
            return interpolate(t, grid, real)
        }
    }
}

/** Zip içindeki ölçümler; bütün hareket sensörleri ivmenin zamanlarına taşınmıştır. */
class Track(
    val gpsT: DoubleArray, val latitude: DoubleArray, val longitude: DoubleArray, val accuracy: DoubleArray,
    val t: DoubleArray, val acc: List<DoubleArray>, val gravity: List<DoubleArray>, val gyro: List<DoubleArray>,
) {
    companion object {
        private val AXES = listOf("x", "y", "z")

        fun read(input: InputStream): Track {
            val tables = HashMap<String, List<DoubleArray>>()
            ZipInputStream(input.buffered()).use { zip ->
                while (true) {
                    val entry = zip.nextEntry ?: break
                    val name = entry.name.substringAfterLast('/')
                    val columns = when (name) {
                        "Location.csv" -> listOf("latitude", "longitude", "horizontalAccuracy")
                        "Accelerometer.csv", "Gravity.csv", "Gyroscope.csv" -> AXES
                        else -> continue
                    }
                    tables[name] = table(zip.bufferedReader(), columns)
                }
            }
            fun get(name: String) = tables[name] ?: throw AnalysisError(name)
            val gps = get("Location.csv")
            val acc = get("Accelerometer.csv")
            fun moved(name: String) = get(name).let { other -> (1..3).map { interpolate(acc[0], other[0], other[it]) } }
            return Track(gps[0], gps[1], gps[2], gps[3], acc[0], acc.drop(1), moved("Gravity.csv"), moved("Gyroscope.csv"))
        }

        /** seconds_elapsed ve istenen sütunlar; süreye göre sıralı, tekrarsız. */
        private fun table(reader: BufferedReader, columns: List<String>): List<DoubleArray> {
            val header = (reader.readLine() ?: throw AnalysisError("empty")).removePrefix("\uFEFF").split(",")
            val wanted = (listOf("seconds_elapsed") + columns).map { header.indexOf(it) }
            if (wanted.any { it < 0 }) throw AnalysisError("columns")
            val target = IntArray(header.size) { wanted.indexOf(it) }
            var rows = Array(wanted.size) { DoubleArray(4096) }
            var count = 0
            while (true) {
                val line = reader.readLine() ?: break
                if (count == rows[0].size) rows = Array(rows.size) { rows[it].copyOf(count * 2) }
                var begin = 0
                var good = 0
                for (column in header.indices) {
                    var end = line.indexOf(',', begin)
                    if (end < 0) end = line.length
                    if (target[column] >= 0) {
                        val value = line.substring(begin, end).toDoubleOrNull()
                        if (value != null && value.isFinite()) { rows[target[column]][count] = value; good++ }
                    }
                    begin = end + 1
                    if (begin > line.length) break
                }
                // Eksi süreler kayıttan önceki, önbellekteki değerlerdir.
                if (good == wanted.size && rows[0][count] >= 0) count++
            }
            val time = rows[0]
            val sorted = (1 until count).all { time[it] >= time[it - 1] }
            val order = if (sorted) (0 until count).toList() else (0 until count).sortedBy { time[it] }
            val kept = order.filterIndexed { i, row -> i == 0 || time[row] > time[order[i - 1]] }
            if (kept.size < 2) throw AnalysisError("empty")
            return rows.map { column -> DoubleArray(kept.size) { column[kept[it]] } }
        }
    }
}

private class Route(track: Track) {
    private val latitude0: Double
    private val longitude0: Double
    private val x: DoubleArray
    private val y: DoubleArray
    private val starts: DoubleArray
    val length: Double

    init {
        val good = track.gpsT.indices.filter { track.accuracy[it] <= MAX_ACCURACY_M }
        if (good.size < 2) throw AnalysisError("gps")
        latitude0 = track.latitude[good[0]]
        longitude0 = track.longitude[good[0]]
        val kept = ArrayList<Pair<Double, Double>>()
        for (i in good) {
            val point = plane(track.latitude[i], track.longitude[i])
            if (kept.isEmpty() || hypot(point.first - kept.last().first, point.second - kept.last().second) >= SPACING_M) kept += point
        }
        if (kept.size < 2) throw AnalysisError("still")
        x = DoubleArray(kept.size) { kept[it].first }
        y = DoubleArray(kept.size) { kept[it].second }
        starts = DoubleArray(kept.size)
        for (i in 1 until kept.size) starts[i] = starts[i - 1] + hypot(x[i] - x[i - 1], y[i] - y[i - 1])
        length = starts.last()
    }

    private fun plane(latitude: Double, longitude: Double) = Pair(
        Math.toRadians(longitude - longitude0) * cos(Math.toRadians(latitude0)) * EARTH_RADIUS_M,
        Math.toRadians(latitude - latitude0) * EARTH_RADIUS_M
    )

    fun place(metre: Double): Pair<Double, Double> {
        val k = (search(starts, metre) - 1).coerceIn(0, starts.size - 2)
        val part = (metre - starts[k]) / (starts[k + 1] - starts[k])
        return Pair(x[k] + part * (x[k + 1] - x[k]), y[k] + part * (y[k + 1] - y[k]))
    }

    private fun locate(track: Track): DoubleArray {
        val result = DoubleArray(track.gpsT.size) { Double.NaN }
        val position = DoubleArray(x.size - 1)
        val offset = DoubleArray(x.size - 1)
        var last = Double.NaN
        var lastT = 0.0
        for (i in result.indices) {
            if (track.accuracy[i] > MAX_ACCURACY_M) continue
            val (px, py) = plane(track.latitude[i], track.longitude[i])
            var low = Double.NEGATIVE_INFINITY
            var high = Double.POSITIVE_INFINITY
            if (!last.isNaN()) {
                low = last - BACKTRACK_M
                high = last + MAX_SPEED_MS * (track.gpsT[i] - lastT) + BACKTRACK_M
            }
            var best = -1
            for (k in position.indices) {
                val size = starts[k + 1] - starts[k]
                val dx = (x[k + 1] - x[k]) / size
                val dy = (y[k + 1] - y[k]) / size
                val along = ((px - x[k]) * dx + (py - y[k]) * dy).coerceIn(0.0, size)
                position[k] = starts[k] + along
                offset[k] = hypot(px - x[k] - along * dx, py - y[k] - along * dy)
                if (offset[k] > MAX_OFFSET_M || position[k] < low || position[k] > high) offset[k] = Double.POSITIVE_INFINITY
                else if (best < 0 || offset[k] < offset[best]) best = k
            }
            if (best < 0) continue
            // Döngüsel rotada başlangıç ile bitiş üst üstedir: ilkinde baştakini seç.
            if (last.isNaN()) best = offset.indices.first { offset[it] <= offset[best] + 10 }
            last = if (last.isNaN()) position[best] else max(last, position[best])
            lastT = track.gpsT[i]
            result[i] = last
        }
        return result
    }

    fun positions(track: Track): DoubleArray {
        val located = locate(track)
        val ok = located.indices.filter { !located[it].isNaN() }
        if (ok.size < 2) return DoubleArray(track.t.size) { Double.NaN }
        val time = DoubleArray(ok.size) { track.gpsT[ok[it]] }
        val at = interpolate(track.t, time, DoubleArray(ok.size) { located[ok[it]] })
        for (i in at.indices) {
            val now = track.t[i]
            val after = searchLeft(time, now).coerceIn(1, time.size - 1)
            val known = now >= time.first() && now <= time.last() && time[after] - time[after - 1] <= MAX_GAP_S
            if (!known || at[i] <= 0 || at[i] >= length - 1e-6) at[i] = Double.NaN
        }
        return at
    }

    private companion object {
        const val MAX_ACCURACY_M = 20.0
        const val SPACING_M = 20.0
        const val MAX_OFFSET_M = 30.0
        const val MAX_SPEED_MS = 40.0
        const val BACKTRACK_M = 20.0
        const val MAX_GAP_S = 5.0
        const val EARTH_RADIUS_M = 6_371_000.0
    }
}

/* ---------- sayısal yardımcılar ---------- */

/** value'dan büyük ilk elemanın sırası. */
internal fun search(sorted: DoubleArray, value: Double): Int {
    var low = 0
    var high = sorted.size
    while (low < high) { val middle = (low + high) / 2; if (sorted[middle] <= value) low = middle + 1 else high = middle }
    return low
}

/** value'dan küçük olmayan ilk elemanın sırası. */
internal fun searchLeft(sorted: DoubleArray, value: Double): Int {
    var low = 0
    var high = sorted.size
    while (low < high) { val middle = (low + high) / 2; if (sorted[middle] < value) low = middle + 1 else high = middle }
    return low
}

/** Doğrusal ara değer; `at` da `from` da artan sırada olmalıdır. Uçların dışında uç değer kalır. */
internal fun interpolate(at: DoubleArray, from: DoubleArray, values: DoubleArray): DoubleArray {
    var k = 0
    return DoubleArray(at.size) {
        val now = at[it]
        while (k < from.size - 2 && from[k + 1] < now) k++
        when {
            now <= from.first() -> values.first()
            now >= from.last() -> values[from.size - 1]
            else -> values[k] + (now - from[k]) / (from[k + 1] - from[k]) * (values[k + 1] - values[k])
        }
    }
}

private fun prefix(values: DoubleArray): DoubleArray {
    val sums = DoubleArray(values.size + 1)
    for (i in values.indices) sums[i + 1] = sums[i] + values[i]
    return sums
}

private fun median(values: DoubleArray): Double {
    values.sort()
    val half = values.size / 2
    return if (values.size % 2 == 1) values[half] else (values[half - 1] + values[half]) / 2
}

/** Her uzunlukta düz Fourier dönüşümü (Bluestein); bilgisayardaki numpy.fft ile aynı sonucu verir. */
internal fun anyLengthFourier(real: DoubleArray, imaginary: DoubleArray) {
    val count = real.size
    var size = 1
    while (size < 2 * count - 1) size *= 2
    // k² çok büyür; açı için yalnızca 2·count ile kalanı gerekir.
    val angles = DoubleArray(count) { k -> PI * ((k.toLong() * k) % (2L * count)) / count }
    val cosines = DoubleArray(count) { cos(angles[it]) }
    val sines = DoubleArray(count) { sin(angles[it]) }
    val a = DoubleArray(size)
    val ai = DoubleArray(size)
    val b = DoubleArray(size)
    val bi = DoubleArray(size)
    for (k in 0 until count) {
        a[k] = real[k] * cosines[k] + imaginary[k] * sines[k]
        ai[k] = imaginary[k] * cosines[k] - real[k] * sines[k]
        b[k] = cosines[k]
        bi[k] = sines[k]
        if (k > 0) { b[size - k] = cosines[k]; bi[size - k] = sines[k] }
    }
    fourier(a, ai, false)
    fourier(b, bi, false)
    for (k in 0 until size) {
        val re = a[k] * b[k] - ai[k] * bi[k]
        ai[k] = a[k] * bi[k] + ai[k] * b[k]
        a[k] = re
    }
    fourier(a, ai, true)
    for (k in 0 until count) {
        real[k] = a[k] * cosines[k] + ai[k] * sines[k]
        imaginary[k] = ai[k] * cosines[k] - a[k] * sines[k]
    }
}

/** Yerinde hızlı Fourier dönüşümü; uzunluk ikinin kuvveti olmalıdır. */
internal fun fourier(real: DoubleArray, imaginary: DoubleArray, inverse: Boolean) {
    val size = real.size
    var j = 0
    for (i in 1 until size) {
        var bit = size shr 1
        while (j and bit != 0) { j = j xor bit; bit = bit shr 1 }
        j = j or bit
        if (i < j) {
            real[i] = real[j].also { real[j] = real[i] }
            imaginary[i] = imaginary[j].also { imaginary[j] = imaginary[i] }
        }
    }
    var span = 2
    while (span <= size) {
        val half = span / 2
        val angle = (if (inverse) 2 else -2) * PI / span
        val cosines = DoubleArray(half) { cos(angle * it) }
        val sines = DoubleArray(half) { sin(angle * it) }
        for (start in 0 until size step span) for (k in 0 until half) {
            val a = start + k
            val b = a + half
            val re = real[b] * cosines[k] - imaginary[b] * sines[k]
            val im = real[b] * sines[k] + imaginary[b] * cosines[k]
            real[b] = real[a] - re; imaginary[b] = imaginary[a] - im
            real[a] += re; imaginary[a] += im
        }
        span *= 2
    }
    if (inverse) for (i in 0 until size) { real[i] /= size; imaginary[i] /= size }
}
