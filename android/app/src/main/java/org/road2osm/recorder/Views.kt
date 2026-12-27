// road2osm - Copyright (C) 2026 Ejderhan Sarp Bayram
// SPDX-License-Identifier: GPL-3.0-only
package org.road2osm.recorder

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.drawable.Drawable
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View
import android.widget.TextView
import java.util.Locale
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.hypot
import kotlin.math.log10
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow

/** Bir temanın renkleri. ramp: düşükten yükseğe; düşük değer zemine yaklaşır. */
class Look(
    val page: Int, val surface: Int, val ink: Int, val faint: Int, val line: Int,
    val strong: Int, val onStrong: Int, val strongLine: Int, val data: Int, val ramp: List<Int>,
)

private fun hex(vararg colors: String) = colors.map { Color.parseColor(it) }

val LIGHT = hex("#f4f4f2", "#ffffff", "#191919", "#5f5f5f", "#dcdcd8", "#257de0").let {
    Look(it[0], it[1], it[2], it[3], it[4], it[2], it[1], it[2], it[5], hex("#b6d5f8", "#84b9f3", "#519ced", "#257de0", "#1b64be", "#0e3d7e"))
}

/** Zemin tam siyah: OLED ekranda o pikseller kapanır. Gece göz almaması için büyük beyaz alan da yok. */
val OLED = hex("#000000", "#efefef", "#a8a8a8", "#2c2c2c", "#262626", "#338ced").let {
    Look(it[0], it[0], it[1], it[2], it[3], it[4], it[1], it[1], it[5], hex("#0e3d7e", "#1b64be", "#257de0", "#519ced", "#84b9f3", "#cce3fd"))
}

enum class Metric(val title: Int, val top: Double, val least: Double) {
    SCORE(R.string.score, 1.25, 0.5), TILT(R.string.tilt, 2.5, 1.0), SPEED(R.string.speed, 50.0, 20.0);

    fun of(segment: Segment) = when (this) { SCORE -> segment.score; TILT -> segment.tilt; SPEED -> segment.speed }

    fun text(segment: Segment, turn: String) = when (this) {
        SCORE -> String.format(Locale.getDefault(), "%.2f", segment.score)
        TILT -> if (segment.turning) turn else if (segment.tilt.isNaN()) "–" else String.format(Locale.getDefault(), "%.1f°", segment.tilt)
        SPEED -> String.format(Locale.getDefault(), "%.0f", segment.speed)
    }
}

/** Yazısının üstünde simge olan düğme; ikisi birlikte ortalanır. */
class PictureButton(context: Context, val picture: Drawable?) : TextView(context) {
    override fun onDraw(canvas: Canvas) {
        val picture = picture ?: return super.onDraw(canvas)
        val words = if (text.isEmpty()) 0 else layout.height
        val gap = if (words == 0) 0 else (8 * resources.displayMetrics.density).toInt()
        val top = (height - words - gap - picture.intrinsicHeight) / 2
        val left = (width - picture.intrinsicWidth) / 2
        picture.setBounds(left, top, left + picture.intrinsicWidth, top + picture.intrinsicHeight)
        picture.draw(canvas)
        canvas.save()
        canvas.translate(0f, (picture.intrinsicHeight + gap) / 2f)
        super.onDraw(canvas)
        canvas.restore()
    }
}

/** Rotanın biçimi, parçaların değerine göre renkli. Uygulamanın interneti olmadığından altında harita yoktur. */
class RouteView(context: Context, private val drive: Drive, private val look: Look) : View(context) {
    private val dp = resources.displayMetrics.density
    private val pen = Paint(Paint.ANTI_ALIAS_FLAG)
    private var segments = emptyMap<Int, Segment>()
    private var size = 25.0
    private val step = 10.0
    private val places = List(ceil(drive.length / step).toInt() + 1) { drive.place(min(it * step, drive.length)) }
    private var points = emptyList<Pair<Float, Float>>()
    var onPick: (Double?) -> Unit = {}
    var metric = Metric.SCORE
        set(value) { field = value; invalidate() }
    var cursor: Double? = null
        set(value) { field = value; invalidate() }

    fun show(segments: List<Segment>, size: Double) {
        this.segments = segments.associateBy { it.index }
        this.size = size
        invalidate()
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        val pad = 18 * dp
        val left = places.minOf { it.first }
        val bottom = places.minOf { it.second }
        val wide = places.maxOf { it.first } - left
        val tall = places.maxOf { it.second } - bottom
        val scale = min((w - 2 * pad) / max(wide, 1.0), (h - 2 * pad - 16 * dp) / max(tall, 1.0))
        val x0 = (w - wide * scale) / 2
        val y0 = (h - 16 * dp + tall * scale) / 2
        points = places.map { Pair((x0 + (it.first - left) * scale).toFloat(), (y0 - (it.second - bottom) * scale).toFloat()) }
    }

    override fun onDraw(canvas: Canvas) {
        if (points.isEmpty()) return
        pen.style = Paint.Style.STROKE
        pen.strokeCap = Paint.Cap.ROUND
        pen.strokeWidth = 5 * dp
        for (i in 0 until points.size - 1) {
            val value = segments[(i * step / size).toInt()]?.let { metric.of(it) } ?: Double.NaN
            pen.color = if (value.isNaN()) look.faint else look.ramp[(value / metric.top * look.ramp.size).toInt().coerceIn(0, look.ramp.size - 1)]
            canvas.drawLine(points[i].first, points[i].second, points[i + 1].first, points[i + 1].second, pen)
        }
        // Başlangıç: içi boş nokta
        ring(canvas, points.first(), 5 * dp, look.page, look.ink)
        cursor?.let { ring(canvas, points[(it / step).toInt().coerceIn(0, points.size - 1)], 8 * dp, look.ink, look.page) }
        legend(canvas)
    }

    private fun ring(canvas: Canvas, at: Pair<Float, Float>, radius: Float, fill: Int, line: Int) {
        pen.style = Paint.Style.FILL
        pen.color = fill
        canvas.drawCircle(at.first, at.second, radius, pen)
        pen.style = Paint.Style.STROKE
        pen.strokeWidth = 2.5f * dp
        pen.color = line
        canvas.drawCircle(at.first, at.second, radius, pen)
    }

    private fun legend(canvas: Canvas) {
        pen.style = Paint.Style.FILL
        pen.textSize = 11 * dp
        val y = height - 6 * dp
        pen.color = look.faint
        canvas.drawText("0", 2 * dp, y, pen)
        look.ramp.forEachIndexed { i, color ->
            pen.color = color
            canvas.drawRect((14 + i * 16) * dp, y - 7 * dp, (30 + i * 16) * dp, y - 2 * dp, pen)
        }
        pen.color = look.faint
        val top = if (metric == Metric.SPEED) "%.0f+" else if (metric == Metric.TILT) "%.1f°+" else "%.2f+"
        canvas.drawText(String.format(Locale.getDefault(), top, metric.top), (18 + look.ramp.size * 16) * dp, y, pen)
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        if (event.actionMasked != MotionEvent.ACTION_DOWN && event.actionMasked != MotionEvent.ACTION_MOVE) return true
        val near = points.indices.minByOrNull { hypot(points[it].first - event.x, points[it].second - event.y) } ?: return true
        val far = hypot(points[near].first - event.x, points[near].second - event.y) > 40 * dp
        onPick(if (far) null else min(near * step, drive.length))
        return true
    }
}

/** Yol boyunca sarsıntı, puan, eğim ve hız. Tek parmak yer seçer, iki parmak yakınlaştırır ve kaydırır. */
class ChartView(
    context: Context, private val drive: Drive, private val look: Look,
    private val names: List<String>, private val shaking: String, private val turn: String,
) : View(context) {
    private val dp = resources.displayMetrics.density
    private val pen = Paint(Paint.ANTI_ALIAS_FLAG).apply { textSize = 11 * dp }
    private var segments = emptyList<Segment>()
    private var size = 25.0
    private var low = 0.0
    private var high = drive.length
    private val left = 30 * dp
    private val bottom = 18 * dp
    private var several = false
    var onPick: (Double?) -> Unit = {}
    var cursor: Double? = null
        set(value) {
            field = value
            // Haritadan seçilen yer görünür olsun.
            if (value != null && (value < low || value > high)) view(value - (high - low) / 2, value + (high - low) / 2)
            invalidate()
        }

    fun segment(metre: Double) = segments.find { it.index == (metre / size).toInt() }

    fun show(segments: List<Segment>, size: Double) {
        this.segments = segments
        this.size = size
        invalidate()
    }

    private fun view(from: Double, to: Double) {
        val wide = (to - from).coerceIn(min(60.0, drive.length), drive.length)
        low = ((from + to) / 2 - wide / 2).coerceIn(0.0, drive.length - wide)
        high = low + wide
        invalidate()
    }

    private fun x(metre: Double) = (left + (metre - low) / (high - low) * (width - left)).toFloat()
    private fun metre(x: Float) = low + (x - left) / (width - left) * (high - low)

    override fun onDraw(canvas: Canvas) {
        val gap = 16 * dp
        val unit = (height - bottom - 4 * gap) / 4.5f
        var y = gap
        val first = max(0, low.toInt())
        val last = min(drive.peaks.size, ceil(high).toInt())
        track(canvas, y, 1.5f * unit, "$shaking m/s²", (first until last).maxOfOrNull { drive.peaks[it].let { p -> if (p.isNaN()) 0f else p } }?.toDouble() ?: 0.0, 2.0) { yOf ->
            pen.style = Paint.Style.FILL
            pen.color = look.data
            val wide = x(1.0) - x(0.0)
            var column = -1
            var value = 0f
            // Bir piksele birden çok metre düşünce en büyüğü çizilir.
            for (m in first until last) {
                val peak = drive.peaks[m]
                if (peak.isNaN()) continue
                if (wide >= 3) {
                    canvas.drawRect(max(left, x(m.toDouble())) + 0.5f, yOf(peak.toDouble()), x(m + 1.0) - 0.5f, yOf(0.0), pen)
                    continue
                }
                val here = max(left, x(m.toDouble())).toInt()
                if (here != column) { value = 0f; column = here }
                if (peak > value) {
                    value = peak
                    canvas.drawRect(here.toFloat(), yOf(peak.toDouble()), here + max(1f, wide), yOf(0.0), pen)
                }
            }
        }
        y += 1.5f * unit + gap
        for ((i, metric) in Metric.entries.withIndex()) {
            val seen = segments.filter { (it.index + 1) * size > low && it.index * size < high }
            val name = names[i] + when (metric) { Metric.TILT -> " °"; Metric.SPEED -> " km/h"; else -> "" }
            track(canvas, y, unit, name, seen.maxOfOrNull { metric.of(it).let { v -> if (v.isNaN()) 0.0 else v } } ?: 0.0, metric.least) { yOf ->
                val path = Path()
                var previous = -2
                for (segment in seen) {
                    val value = metric.of(segment)
                    if (value.isNaN()) continue
                    val from = max(left, x(segment.index * size))
                    if (segment.index == previous + 1) path.lineTo(from, yOf(value)) else path.moveTo(from, yOf(value))
                    path.lineTo(x(min((segment.index + 1) * size, drive.length)), yOf(value))
                    previous = segment.index
                }
                pen.style = Paint.Style.STROKE
                pen.strokeWidth = 2 * dp
                pen.strokeJoin = Paint.Join.ROUND
                pen.color = look.data
                canvas.drawPath(path, pen)
                if (metric == Metric.TILT && x(size) - x(0.0) > 30 * dp) {
                    pen.style = Paint.Style.FILL
                    pen.color = look.faint
                    pen.textAlign = Paint.Align.CENTER
                    for (segment in seen) if (segment.turning) canvas.drawText(turn, x((segment.index + 0.5) * size), yOf(0.0) - 3 * dp, pen)
                }
            }
            y += unit + gap
        }
        metres(canvas)
        cursor?.takeIf { it in low..high }?.let {
            pen.style = Paint.Style.FILL
            pen.color = look.ink
            canvas.drawRect(x(it) - 0.75f * dp, gap, x(it) + 0.75f * dp, height - bottom, pen)
        }
    }

    private fun track(canvas: Canvas, y: Float, tall: Float, name: String, most: Double, least: Double, draw: ((Double) -> Float) -> Unit) {
        val top = nice(max(most, least))
        pen.style = Paint.Style.FILL
        pen.color = look.line
        canvas.drawRect(left, y + tall, width.toFloat(), y + tall + dp, pen)
        pen.color = look.faint
        pen.textAlign = Paint.Align.RIGHT
        canvas.drawText(if (top < 10 && top != floor(top)) String.format(Locale.getDefault(), "%.1f", top) else "%.0f".format(top), left - 5 * dp, y + 9 * dp, pen)
        canvas.drawText("0", left - 5 * dp, y + tall, pen)
        pen.color = look.ink
        pen.textAlign = Paint.Align.LEFT
        canvas.drawText(name, left, y - 4 * dp, pen)
        canvas.save()
        canvas.clipRect(left, y - 2 * dp, width.toFloat(), y + tall + dp)
        draw { value -> (y + tall - value / top * tall).toFloat() }
        canvas.restore()
    }

    private fun metres(canvas: Canvas) {
        val step = nice((high - low) / 4)
        pen.style = Paint.Style.FILL
        pen.color = look.faint
        pen.textAlign = Paint.Align.CENTER
        var at = ceil(low / step) * step
        while (at <= high) {
            val text = "%.0f m".format(at)
            val half = pen.measureText(text) / 2
            canvas.drawText(text, x(at).coerceIn(left + half, width - half), height - 4 * dp, pen)
            at += step
        }
    }

    private fun nice(value: Double): Double {
        val power = 10.0.pow(floor(log10(value)))
        return listOf(1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0).map { it * power }.first { it >= value * 0.999 }
    }

    private val pinch = ScaleGestureDetector(context, object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
        private var under = 0.0
        override fun onScaleBegin(detector: ScaleGestureDetector): Boolean { under = metre(detector.focusX); return true }
        override fun onScale(detector: ScaleGestureDetector): Boolean {
            // Parmakların altındaki yer parmaklarla birlikte kalır; bu hem yakınlaştırır hem kaydırır.
            val wide = ((high - low) / detector.scaleFactor).coerceIn(min(60.0, drive.length), drive.length)
            val part = (detector.focusX - left) / (width - left)
            view(under - part * wide, under + (1 - part) * wide)
            return true
        }
    }).apply { isQuickScaleEnabled = false }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        parent.requestDisallowInterceptTouchEvent(true)
        pinch.onTouchEvent(event)
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> several = false
            MotionEvent.ACTION_POINTER_DOWN -> several = true
        }
        // İki parmak kalkarken imleç sıçramasın.
        if (!several && event.actionMasked != MotionEvent.ACTION_UP) onPick(metre(event.x).coerceIn(low, min(high, drive.length - 0.01)))
        return true
    }
}
