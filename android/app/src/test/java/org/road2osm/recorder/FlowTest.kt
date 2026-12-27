// road2osm - Copyright (C) 2026 Ejderhan Sarp Bayram
// SPDX-License-Identifier: GPL-3.0-only
package org.road2osm.recorder

import android.Manifest
import android.content.ContentProvider
import android.content.ContentValues
import android.content.Intent
import android.database.MatrixCursor
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.drawable.ColorDrawable
import android.hardware.SensorManager
import android.location.Location
import android.location.LocationManager
import android.net.Uri
import android.os.SystemClock
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import java.io.File
import java.time.Duration
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.android.controller.ServiceController
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import org.robolectric.shadows.SensorEventBuilder
import org.robolectric.shadows.ShadowContentResolver
import org.robolectric.shadows.ShadowLooper
import org.robolectric.shadows.ShadowSensor
import org.robolectric.shadows.ShadowSystemClock

/** Ekranı ve servisi gerçek Android koduyla, telefon olmadan çalıştırır. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [29, 35], qualifiers = "w384dp-h820dp-xhdpi")
class FlowTest {
    private val app = RuntimeEnvironment.getApplication()
    private val places = app.getSystemService(LocationManager::class.java)
    private val sensors = app.getSystemService(SensorManager::class.java)
    private var service: ServiceController<RecorderService>? = null
    private val activity by lazy { Robolectric.buildActivity(MainActivity::class.java).setup() }

    @Before
    fun before() {
        shadowOf(app).grantPermissions(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)
        shadowOf(places).setProviderEnabled(LocationManager.GPS_PROVIDER, true)
        RecorderService.SENSORS.keys.forEach { shadowOf(sensors).addSensor(ShadowSensor.newInstance(it)) }
        activity.get().getPreferences(0).edit().putBoolean("asked", true).commit()
    }

    @After
    fun after() {
        service?.destroy()
        activity.pause().stop().destroy()
    }

    private fun views(view: View = activity.get().window.decorView): List<View> =
        listOf(view) + ((view as? ViewGroup)?.let { group -> (0 until group.childCount).flatMap { views(group.getChildAt(it)) } } ?: emptyList())

    private fun button(text: String) = views().filterIsInstance<TextView>().first { it.text.startsWith(text) }

    private fun press(text: String) {
        button(text).performClick()
        shadowOf(app).nextStartedService?.let { startService(it) }
        ShadowLooper.idleMainLooper()
    }

    private fun startService(intent: Intent) {
        service = Robolectric.buildService(RecorderService::class.java, intent).create().startCommand(0, 1)
    }

    private fun drive(latitude: Double) {
        ShadowSystemClock.advanceBy(Duration.ofSeconds(2))
        val now = RecorderService.state!!
        val before = now.metres to now.accuracy
        shadowOf(places).simulateLocation(Location(LocationManager.GPS_PROVIDER).apply {
            this.latitude = latitude; longitude = -40.0; accuracy = 4f; speed = 10f
            time = System.currentTimeMillis(); elapsedRealtimeNanos = SystemClock.elapsedRealtimeNanos()
        })
        for (i in 0 until 50) {
            Thread.sleep(10)
            ShadowLooper.idleMainLooper()
            if (now.metres to now.accuracy != before) return
        }
    }

    private fun shake() = RecorderService.SENSORS.keys.forEach {
        val event = SensorEventBuilder.newBuilder().setSensor(sensors.getDefaultSensor(it)!!)
            .setTimestamp(SystemClock.elapsedRealtimeNanos()).setValues(floatArrayOf(1f, 2f, 3f)).build()
        shadowOf(sensors).sendSensorEventToListeners(event)
    }

    private fun picture(name: String) {
        val view = activity.get().window.decorView
        val bitmap = Bitmap.createBitmap(view.width, view.height, Bitmap.Config.ARGB_8888)
        view.draw(Canvas(bitmap))
        val file = File("build/screens/${RuntimeEnvironment.getApiLevel()}-$name.png").apply { parentFile!!.mkdirs() }
        file.outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
    }

    private fun stop() {
        assertTrue(button("Hold").performLongClick())
        ShadowLooper.idleMainLooper()
        assertNull(RecorderService.state)
    }

    @Test
    fun record() {
        picture("home")
        press("Loaded car")
        press("Record")
        val state = RecorderService.state!!
        assertEquals(Vehicle.CAR_LOADED, state.vehicle)
        assertTrue(state.folder.name.endsWith("_car-loaded"))
        shake()
        drive(40.0)
        shake()
        drive(40.001)
        assertEquals(111.0, state.metres, 2.0)
        picture("record")
        RecorderService.running!!.onDestroy() // sistem servisi kapattı: dosyalar yerinde ve tam olmalı
        val files = state.folder.list()!!.toSet()
        assertEquals(setOf("Metadata.csv", "Location.csv", "Accelerometer.csv", "Gravity.csv", "Gyroscope.csv"), files)
        assertEquals(3, File(state.folder, "Location.csv").readLines().size)
        assertTrue(File(state.folder, "Gravity.csv").readLines()[1].endsWith("3.0,2.0,1.0"))
    }

    @Test
    fun mark() {
        press("Mark")
        val state = RecorderService.state!!
        drive(40.0)
        drive(40.001)
        press("Bump"); press("Rough road"); press("Pothole"); press("Undo")
        assertEquals(listOf(Kind.BUMP, Kind.ROUGH_ROAD), state.marks.map { it.kind })
        assertNotNull(state.openRoughRoad)
        picture("mark")
        press("Rough road ends")
        assertNull(state.openRoughRoad)
        assertEquals(3, File(state.folder, "Marks.csv").readLines().size)
        stop()
    }

    private val long = Archive.Item(Uri.parse("content://media/external/downloads/7"), "2026-12-27_17-03-43_car-loaded.zip", 5_200_000)

    /** Telefonun indirilenler listesi yerine geçer. */
    private inner class Downloads : ContentProvider() {
        override fun onCreate() = true
        override fun query(uri: Uri, columns: Array<String>?, where: String?, values: Array<String>?, order: String?) =
            MatrixCursor(columns).apply {
                addRow(arrayOf<Any>(7L, long.name, long.bytes))
                addRow(arrayOf<Any>(8L, "2026-12-27_17-03-40_marks.zip", 41_000L))
            }
        override fun getType(uri: Uri): String? = null
        override fun insert(uri: Uri, values: ContentValues?): Uri? = null
        override fun delete(uri: Uri, where: String?, values: Array<String>?) = 0
        override fun update(uri: Uri, new: ContentValues?, where: String?, values: Array<String>?) = 0
    }

    private fun openScore(zip: String) {
        shadowOf(app.contentResolver).registerInputStream(long.uri, javaClass.getResourceAsStream(zip))
        activity.get().open(long)
        for (i in 0 until 400) {
            Thread.sleep(20)
            ShadowLooper.idleMainLooper()
            if (views().any { it is ChartView } || activity.get().screen() == null) return
        }
    }

    private fun touch(view: View, part: Float) {
        for (action in listOf(MotionEvent.ACTION_DOWN, MotionEvent.ACTION_UP)) {
            val event = MotionEvent.obtain(0, 0, action, view.width * part, view.height * 0.5f, 0)
            view.dispatchTouchEvent(event)
            event.recycle()
        }
        ShadowLooper.idleMainLooper()
    }

    @Test
    fun scoreScreen() {
        openScore("/synthetic.zip")
        val chart = views().first { it is ChartView } as ChartView
        touch(chart, 0.8f)
        assertEquals(700.0, chart.cursor!!, 25.0)
        assertTrue(views().filterIsInstance<TextView>().any { it.text.startsWith("Score ") && "Speed" in it.text })
        picture("score")
        press("Tilt"); press("100 m")
        assertEquals(9, chart.segment(850.0)!!.index + 1)
        val event = MotionEvent.obtain(0, 0, MotionEvent.ACTION_DOWN, 1f, 1f, 0)
        views().first { it is RouteView }.dispatchTouchEvent(event)
        assertNull(chart.cursor)
        views().first { it.contentDescription == "Back" }.performClick()
        ShadowLooper.idleMainLooper()
        assertNull(activity.get().screen())
    }

    @Test
    fun oledIsTrueBlack() {
        ShadowContentResolver.registerProviderInternal("media", Downloads())
        press("Theme: auto"); press("Theme: light")
        assertTrue(button("Dec 27").text.contains("Loaded car"))
        val root = (activity.get().findViewById<ViewGroup>(android.R.id.content)).getChildAt(0)
        assertEquals(Color.BLACK, (root.background as ColorDrawable).color)
        picture("oled-home")
        openScore("/synthetic.zip")
        touch(views().first { it is ChartView }, 0.8f)
        picture("oled-score")
        views().first { it.contentDescription == "Back" }.performClick()
        press("Mark")
        drive(40.0)
        press("Bump"); press("Rough road")
        picture("oled-mark")
        stop()
    }

    @Test
    fun badFileReturnsHome() {
        shadowOf(app.contentResolver).registerInputStream(long.uri, "not a zip".byteInputStream())
        activity.get().open(long)
        for (i in 0 until 100) { Thread.sleep(20); ShadowLooper.idleMainLooper() }
        assertNull(activity.get().screen())
    }

    @Test
    fun newRecordingRightAfterStopSurvives() {
        press("Mark")
        stop()
        press("Record")
        Thread.sleep(300)
        ShadowLooper.idleMainLooper()
        assertEquals(RecorderService.Mode.RECORD, RecorderService.state?.mode)
        stop()
    }
}
