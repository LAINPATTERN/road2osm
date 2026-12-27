// road2osm - Copyright (C) 2026 Ejderhan Sarp Bayram
// SPDX-License-Identifier: GPL-3.0-only

package org.road2osm.recorder

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.ColorStateList
import android.content.res.Configuration
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.hardware.SensorManager
import android.location.LocationManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.provider.Settings
import android.text.format.DateUtils
import android.text.format.Formatter
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import android.window.OnBackInvokedCallback
import android.window.OnBackInvokedDispatcher
import java.util.Locale

class MainActivity : Activity() {
    private lateinit var root: FrameLayout
    private val handler = Handler(Looper.getMainLooper())
    private var vehicle = Vehicle.CAR
    private var wanted: RecorderService.Mode? = null
    private var shown: Any? = null
    private var refresh: () -> Unit = {}
    private var files: LinearLayout? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val saved = getPreferences(MODE_PRIVATE).getString("vehicle", null)
        vehicle = Vehicle.entries.find { it.name == saved } ?: Vehicle.CAR
        savedInstanceState?.getString("wanted")?.let { wanted = RecorderService.Mode.valueOf(it) }
        root = FrameLayout(this)
        root.setOnApplyWindowInsetsListener { view, insets ->
            if (Build.VERSION.SDK_INT >= 30) {
                val bars = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout())
                view.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            } else {
                @Suppress("DEPRECATION")
                view.setPadding(
                    insets.systemWindowInsetLeft, insets.systemWindowInsetTop,
                    insets.systemWindowInsetRight, insets.systemWindowInsetBottom
                )
            }
            insets
        }
        setContentView(root)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString("wanted", wanted?.name)
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        build()
    }

    override fun onStart() {
        super.onStart()
        RecorderService.onChange = { if (shown != screen()) build() else refresh() }
        RecorderService.onSaved = { ok ->
            toast(if (ok) R.string.saved else R.string.save_failed)
            listFiles()
        }
        build()
        val context = applicationContext
        Thread {
            Archive.recover(context)
            handler.post { listFiles() }
        }.start()
        tick.run()
    }

    override fun onStop() {
        RecorderService.onChange = null
        RecorderService.onSaved = null
        handler.removeCallbacks(tick)
        super.onStop()
    }

    private val tick = object : Runnable {
        override fun run() {
            refresh()
            handler.postDelayed(this, 1000)
        }
    }

    /* ---------- ekranlar ---------- */

    internal fun screen(): Any? = RecorderService.state?.mode ?: viewing

    private fun build() {
        shown = screen()
        refresh = {}
        files = null
        val system = resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES
        val night = when (getPreferences(MODE_PRIVATE).getInt("theme", 0)) { 1 -> false; 2 -> true; else -> system }
        look = if (night) OLED else LIGHT
        root.setBackgroundColor(look.page)
        if (Build.VERSION.SDK_INT >= 30) {
            val light = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
            window.insetsController?.setSystemBarsAppearance(if (night) 0 else light, light)
        }
        // Kayıt telefonunun ekranı kapanabilir; işaretleyen telefonunki açık kalmalı.
        if (shown == RecorderService.Mode.MARK) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        else window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        root.removeAllViews()
        handleBack(shown is Archive.Item)
        root.addView(
            when (shown) {
                RecorderService.Mode.RECORD -> recordScreen()
                RecorderService.Mode.MARK -> markScreen()
                is Archive.Item -> scoreScreen(viewing!!)
                else -> homeScreen()
            }
        )
        refresh()
    }

    private fun homeScreen() = column(20) {
        addView(row {
            gravity = Gravity.CENTER_VERTICAL
            addView(label(getString(R.string.app_name), 26f, bold = true), LinearLayout.LayoutParams(0, -2, 1f))
            val theme = getPreferences(MODE_PRIVATE).getInt("theme", 0)
            addView(button(getString(THEMES[theme]), 13f) {
                getPreferences(MODE_PRIVATE).edit().putInt("theme", (theme + 1) % THEMES.size).apply()
                build()
            }, LinearLayout.LayoutParams(-2, dp(40)))
        }, fill(bottom = 24))
        val choices = Vehicle.entries.map { choice ->
            button(getString(NAMES.getValue(choice)), 15f) {
                vehicle = choice
                getPreferences(MODE_PRIVATE).edit().putString("vehicle", choice.name).apply()
                refresh()
            }
        }
        addView(row { choices.forEachIndexed { i, view -> addView(view, share(56, if (i > 0) 8 else 0)) } }, fill(bottom = 12))
        addView(button(getString(R.string.record), 24f, strong = true) { ask(RecorderService.Mode.RECORD) }, fill(120, 12))
        addView(button(getString(R.string.mark), 24f) { ask(RecorderService.Mode.MARK) }, fill(120, 28))
        addView(label(getString(R.string.files), 14f, faint = true), fill(bottom = 6))
        val list = column(0) {}
        addView(ScrollView(context).apply { addView(list) }, LinearLayout.LayoutParams(-1, 0, 1f))
        files = list
        listFiles()
        refresh = { choices.forEachIndexed { i, view -> paint(view, Vehicle.entries[i] == vehicle) } }
    }

    private fun recordScreen() = column(20) {
        gravity = Gravity.CENTER_HORIZONTAL
        val name = label(getString(NAMES.getValue(RecorderService.state!!.vehicle!!)), 18f, faint = true).centered()
        val time = label("", 68f, bold = true).centered()
        val distance = label("", 24f).centered()
        val gps = label("", 18f, faint = true).centered()
        addView(View(context), LinearLayout.LayoutParams(-1, 0, 1f))
        for (view in listOf(name, time, distance, gps)) addView(view, fill(bottom = 8))
        addView(View(context), LinearLayout.LayoutParams(-1, 0, 1f))
        addView(stopButton(), fill(88))
        refresh = {
            RecorderService.state?.let {
                time.text = elapsed(it)
                distance.text = String.format(Locale.getDefault(), "%.1f km", it.metres / 1000)
                gps.text = gpsText(it)
            }
        }
    }

    private fun markScreen() = column(12) {
        val time = label("", 20f, bold = true)
        val gps = label("", 15f, faint = true)
        val undo = button(getString(R.string.undo), 16f) { RecorderService.running?.undo() }
        addView(row {
            gravity = Gravity.CENTER_VERTICAL
            addView(column(0) { addView(time); addView(gps) }, LinearLayout.LayoutParams(0, -2, 1f))
            addView(undo, LinearLayout.LayoutParams(dp(120), dp(56)))
        }, fill(bottom = 12))
        val buttons = Kind.entries.map { kind ->
            button("", 24f, picture = PICTURES.getValue(kind)) {
                it.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
                RecorderService.running?.mark(kind)
            }
        }
        for (pair in buttons.chunked(2)) addView(row {
            pair.forEachIndexed { i, view ->
                addView(view, LinearLayout.LayoutParams(0, -1, 1f).apply { leftMargin = if (i > 0) dp(12) else 0 })
            }
        }, LinearLayout.LayoutParams(-1, 0, 1f).apply { bottomMargin = dp(12) })
        addView(stopButton(), fill(64))
        refresh = {
            RecorderService.state?.let { now ->
                time.text = elapsed(now)
                gps.text = gpsText(now)
                undo.isEnabled = now.marks.isNotEmpty()
                undo.alpha = if (undo.isEnabled) 1f else 0.4f
                Kind.entries.forEachIndexed { i, kind ->
                    val open = kind == Kind.ROUGH_ROAD && now.openRoughRoad != null
                    val count = now.marks.count { it.kind == kind }
                    val title = getString(if (open) R.string.rough_road_end else KINDS.getValue(kind))
                    buttons[i].text = if (count > 0) "$title\n$count" else title
                    paint(buttons[i], open)
                }
            }
        }
    }

    private fun stopButton(): View {
        val button = button(getString(R.string.hold_to_stop), 18f) {}
        button.setOnLongClickListener {
            it.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
            RecorderService.running?.finish()
            true
        }
        return button
    }

    private fun elapsed(state: RecorderService.State): String {
        val seconds = (SystemClock.elapsedRealtime() - state.startedAt) / 1000
        return String.format(Locale.ROOT, "%d:%02d:%02d", seconds / 3600, seconds / 60 % 60, seconds % 60)
    }

    private fun gpsText(state: RecorderService.State) =
        state.accuracy?.let { getString(R.string.gps_accuracy, it.toInt()) } ?: getString(R.string.waiting_gps)

    private fun listFiles() {
        val list = files ?: return
        list.removeAllViews()
        for (item in Archive.list(this).take(30)) {
            val view = button("${title(item)}\n${Formatter.formatShortFileSize(this, item.bytes)}", 14f) {
                if (item.isMarks) share(item) else open(item)
            }
            view.gravity = Gravity.CENTER_VERTICAL or Gravity.START
            list.addView(row {
                addView(view, LinearLayout.LayoutParams(0, -1, 1f))
                addView(shareButton(item), LinearLayout.LayoutParams(dp(60), -1).apply { leftMargin = dp(8) })
            }, fill(60, 8))
        }
    }

    private fun title(item: Archive.Item): String {
        val date = item.date ?: return item.name
        val type = if (item.isMarks) getString(R.string.marks) else item.vehicle?.let { getString(NAMES.getValue(it)) } ?: ""
        return "${DateUtils.formatDateTime(this, date.time, DateUtils.FORMAT_SHOW_DATE or DateUtils.FORMAT_SHOW_TIME or DateUtils.FORMAT_ABBREV_MONTH)}  $type"
    }

    private fun shareButton(item: Archive.Item) = button("", 1f, picture = R.drawable.share) { share(item) }
        .apply { contentDescription = getString(R.string.share) }

    /* ---------- puan ekranı ---------- */

    private var viewing: Archive.Item? = null
    private var drive: Drive? = null
    private var metric = Metric.SCORE
    private var length = 25

    internal fun open(item: Archive.Item) {
        viewing = item
        drive = null
        build()
        val context = applicationContext
        Thread {
            val found = try {
                context.contentResolver.openInputStream(item.uri)?.use { Drive.read(it) }
            } catch (error: Exception) {
                null
            } catch (error: OutOfMemoryError) {
                null
            }
            handler.post {
                if (viewing != item) return@post
                if (found == null) {
                    close()
                    toast(R.string.no_score)
                } else {
                    drive = found
                    build()
                }
            }
        }.start()
    }

    private fun close() {
        viewing = null
        drive = null
        build()
    }

    private var backCallback: Any? = null

    /** Puan ekranında geri tuşu ana ekrana döner; öteki ekranlarda sistemin davranışı kalır. */
    private fun handleBack(on: Boolean) {
        if (Build.VERSION.SDK_INT < 33) return
        val callback = backCallback as OnBackInvokedCallback?
        if (on && callback == null) {
            backCallback = OnBackInvokedCallback { close() }.also {
                onBackInvokedDispatcher.registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT, it)
            }
        } else if (!on && callback != null) {
            onBackInvokedDispatcher.unregisterOnBackInvokedCallback(callback)
            backCallback = null
        }
    }

    /** Android 12 ve öncesi; yeni sürümlerde handleBack çalışır. */
    @SuppressLint("GestureBackNavigation")
    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        @Suppress("DEPRECATION")
        if (shown is Archive.Item) close() else super.onBackPressed()
    }

    private fun scoreScreen(item: Archive.Item) = column(12) {
        addView(row {
            gravity = Gravity.CENTER_VERTICAL
            addView(button("", 1f, picture = R.drawable.back) { close() }.apply { contentDescription = getString(R.string.back) },
                LinearLayout.LayoutParams(dp(48), dp(48)))
            addView(label(title(item), 15f, bold = true), LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(12) })
            addView(shareButton(item), LinearLayout.LayoutParams(dp(48), dp(48)))
        }, fill(bottom = 8))
        val drive = drive
        if (drive == null) {
            addView(label(getString(R.string.calculating), 16f, faint = true).centered(), LinearLayout.LayoutParams(-1, 0, 1f))
            return@column
        }
        val map = RouteView(context, drive, look)
        val chart = ChartView(context, drive, look, Metric.entries.map { getString(it.title) }, getString(R.string.shaking), getString(R.string.turn))
        val place = label("", 15f, bold = true)
        val values = label("", 15f, faint = true)
        val metrics = Metric.entries.map { choice -> button(getString(choice.title), 14f) { metric = choice; refresh() } }
        val lengths = listOf(25, 100).map { choice -> button("$choice m", 14f) { length = choice; refresh() } }
        val selected = { metre: Double? ->
            val segment = metre?.let { chart.segment(it) }
            place.text = if (metre == null) String.format(Locale.getDefault(), "%.1f km", drive.length / 1000) else "${metre.toInt()} m"
            values.text = when {
                metre == null -> ""
                segment == null -> "–"
                else -> Metric.entries.joinToString("   ") { "${getString(it.title)} ${it.text(segment, getString(R.string.turn))}" }
            }
        }
        val move = { metre: Double? -> map.cursor = metre; chart.cursor = metre; selected(metre) }
        map.onPick = move
        chart.onPick = move
        addView(map, LinearLayout.LayoutParams(-1, 0, 1f))
        addView(row {
            metrics.forEachIndexed { i, view -> addView(view, share(40, if (i > 0) 6 else 0)) }
            lengths.forEachIndexed { i, view -> addView(view, share(40, if (i > 0) 6 else 18)) }
        }, fill(bottom = 10))
        addView(row { addView(place, LinearLayout.LayoutParams(dp(76), -2)); addView(values) }, fill(bottom = 6))
        addView(chart, LinearLayout.LayoutParams(-1, 0, 1.25f))
        var drawn = 0
        refresh = {
            metrics.forEachIndexed { i, view -> paint(view, Metric.entries[i] == metric) }
            lengths.forEachIndexed { i, view -> paint(view, listOf(25, 100)[i] == length) }
            if (drawn != length) {
                val segments = drive.segments(length.toDouble())
                chart.show(segments, length.toDouble())
                map.show(segments, length.toDouble())
                drawn = length
                selected(chart.cursor)
            }
            map.metric = metric
        }
    }

    private fun share(item: Archive.Item) {
        val send = Intent(Intent.ACTION_SEND).setType("application/zip").putExtra(Intent.EXTRA_STREAM, item.uri)
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        startActivity(Intent.createChooser(send, null))
    }

    /* ---------- izinler ve başlatma ---------- */

    private fun ask(mode: RecorderService.Mode) {
        wanted = mode
        val needed = mutableListOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)
        if (Build.VERSION.SDK_INT >= 33) needed += Manifest.permission.POST_NOTIFICATIONS
        val asked = getPreferences(MODE_PRIVATE).getBoolean("asked", false)
        if (allowed() && asked) return start()
        getPreferences(MODE_PRIVATE).edit().putBoolean("asked", true).apply()
        requestPermissions(needed.toTypedArray(), 1)
    }

    private fun allowed() = checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        if (permissions.isEmpty()) return
        // Bildirim izni verilmese de kayıt çalışır.
        if (allowed()) return start()
        toast(R.string.need_location)
        if (!shouldShowRequestPermissionRationale(Manifest.permission.ACCESS_FINE_LOCATION)) {
            startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", packageName, null)))
        }
    }

    private fun start() {
        val mode = wanted ?: return
        wanted = null
        if (!getSystemService(LocationManager::class.java).isProviderEnabled(LocationManager.GPS_PROVIDER)) {
            toast(R.string.gps_off)
            startActivity(Intent(Settings.ACTION_LOCATION_SOURCE_SETTINGS))
            return
        }
        val sensors = getSystemService(SensorManager::class.java)
        if (mode == RecorderService.Mode.RECORD && RecorderService.SENSORS.keys.any { sensors.getDefaultSensor(it) == null }) {
            return toast(R.string.missing_sensor)
        }
        RecorderService.start(this, mode, vehicle.takeIf { mode == RecorderService.Mode.RECORD })
    }

    private fun toast(text: Int) = Toast.makeText(this, text, Toast.LENGTH_LONG).show()

    /* ---------- görünüm parçaları ---------- */

    private var look = LIGHT

    private fun dp(value: Int) = (value * resources.displayMetrics.density).toInt()
    private fun fill(height: Int = -2, bottom: Int = 0) =
        LinearLayout.LayoutParams(-1, if (height > 0) dp(height) else -2).apply { bottomMargin = dp(bottom) }
    private fun share(height: Int, left: Int) = LinearLayout.LayoutParams(0, dp(height), 1f).apply { leftMargin = dp(left) }

    private fun column(padding: Int, content: LinearLayout.() -> Unit) = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(padding), dp(padding), dp(padding), dp(padding))
        content()
    }

    private fun row(content: LinearLayout.() -> Unit) = LinearLayout(this).apply(content)

    private fun label(text: String, size: Float, bold: Boolean = false, faint: Boolean = false) = TextView(this).apply {
        this.text = text
        textSize = size
        setTextColor(if (faint) look.faint else look.ink)
        if (bold) typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        fontFeatureSettings = "tnum"
    }

    private fun TextView.centered() = apply { gravity = Gravity.CENTER }

    private fun button(text: String, size: Float, strong: Boolean = false, picture: Int = 0, action: (View) -> Unit): TextView =
        PictureButton(this, if (picture == 0) null else getDrawable(picture)!!.mutate()).apply {
            this.text = text
            textSize = size
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            fontFeatureSettings = "tnum"
            gravity = Gravity.CENTER
            setPadding(dp(12), 0, dp(12), 0)
            isClickable = true
            isFocusable = true
            paint(this, strong)
            setOnClickListener(action)
        }

    /** strong: seçili ya da ana düğme; koyu zemin, açık yazı. */
    private fun paint(view: TextView, strong: Boolean) {
        if (view.tag == strong) return
        view.tag = strong
        val shape = GradientDrawable().apply {
            cornerRadius = dp(16).toFloat()
            setColor(if (strong) look.strong else look.surface)
            setStroke(dp(1), if (strong) look.strongLine else look.line)
        }
        view.background = RippleDrawable(ColorStateList.valueOf(0x33888888), shape, null)
        val ink = if (strong) look.onStrong else look.ink
        view.setTextColor(ink)
        (view as? PictureButton)?.picture?.setTint(ink)
    }

    private companion object {
        val THEMES = listOf(R.string.theme_auto, R.string.theme_light, R.string.theme_oled)
        val PICTURES = mapOf(
            Kind.BUMP to R.drawable.kind_bump, Kind.POTHOLE to R.drawable.kind_pothole,
            Kind.ROUGH_ROAD to R.drawable.kind_rough_road, Kind.SURFACE_CHANGE to R.drawable.kind_surface_change
        )
        val NAMES = mapOf(Vehicle.CAR to R.string.car, Vehicle.CAR_LOADED to R.string.car_loaded, Vehicle.BICYCLE to R.string.bicycle)
        val KINDS = mapOf(
            Kind.BUMP to R.string.bump, Kind.POTHOLE to R.string.pothole,
            Kind.ROUGH_ROAD to R.string.rough_road, Kind.SURFACE_CHANGE to R.string.surface_change
        )
    }
}
