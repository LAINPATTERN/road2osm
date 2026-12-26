// road2osm - Copyright (C) 2026 Ejderhan Sarp Bayram
// SPDX-License-Identifier: GPL-3.0-only

package org.road2osm.recorder

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.abs

/** Ekran kapalıyken de süren kayıt. MARK modunda yalnızca konum ve işaretler yazılır. */
class RecorderService : Service() {
    enum class Mode { RECORD, MARK }

    /** Ekranın gösterdiği durum; yalnızca ana iş parçacığında değişir. */
    class State(val mode: Mode, val vehicle: Vehicle?, val startedAt: Long, val folder: File) {
        var accuracy: Float? = null
        var metres = 0.0
        val marks = ArrayList<Mark>()
        val openRoughRoad get() = marks.lastOrNull { it.kind == Kind.ROUGH_ROAD && it.end < 0 }
    }

    private lateinit var session: Session
    private lateinit var thread: HandlerThread
    private lateinit var wakeLock: PowerManager.WakeLock
    private val main = Handler(Looper.getMainLooper())
    private val motions = ArrayList<Motion>()
    private var last: Location? = null
    private var startId = 0

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        this.startId = startId
        if (intent == null || state != null) return START_NOT_STICKY
        val mode = Mode.valueOf(intent.getStringExtra("mode")!!)
        val vehicle = intent.getStringExtra("vehicle")?.let { Vehicle.valueOf(it) }
        startForeground(1, notification(mode), ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION)

        val now = SystemClock.elapsedRealtimeNanos()
        val millis = System.currentTimeMillis()
        val stamp = SimpleDateFormat("yyyy-MM-dd_HH-mm-ss", Locale.ROOT).format(Date(millis))
        val folder = File(Archive.working(this), "${stamp}_${vehicle?.id ?: "marks"}")
        session = Session(folder, now, millis)
        session.metadata(mode.name.lowercase(Locale.ROOT), vehicle)
        if (mode == Mode.MARK) session.marks(emptyList())
        last = null
        state = State(mode, vehicle, SystemClock.elapsedRealtime(), folder)
        running = this

        thread = HandlerThread("recorder").apply { start() }
        wakeLock = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "road2osm:recorder")
        wakeLock.acquire(12 * 60 * 60 * 1000L)
        try {
            getSystemService(LocationManager::class.java)
                .requestLocationUpdates(LocationManager.GPS_PROVIDER, 1000L, 0f, places, thread.looper)
        } catch (error: SecurityException) {
            finish()
            return START_NOT_STICKY
        }
        if (mode == Mode.RECORD) {
            val sensors = getSystemService(SensorManager::class.java)
            val handler = Handler(thread.looper)
            for ((type, name) in SENSORS) {
                val sensor = sensors.getDefaultSensor(type) ?: continue
                motions += Motion(name).also { sensors.registerListener(it, sensor, PERIOD_MICROS, handler) }
            }
        }
        Handler(thread.looper).post(object : Runnable {
            override fun run() {
                session.flush()
                Handler(thread.looper).postDelayed(this, 5000)
            }
        })
        changed()
        return START_NOT_STICKY
    }

    private inner class Motion(private val name: String) : SensorEventListener {
        private var shift: Long? = null

        override fun onSensorChanged(event: SensorEvent) {
            // Bazı telefonlar ölçüm anını başka bir saatle verir; ilk ölçümde farkı bulup düzelt.
            val offset = shift ?: (SystemClock.elapsedRealtimeNanos() - event.timestamp)
                .let { if (abs(it) > 1_000_000_000L) it else 0L }.also { shift = it }
            session.motion(name, event.timestamp + offset, event.values[0], event.values[1], event.values[2])
        }

        override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit
    }

    private val places = object : LocationListener {
        override fun onLocationChanged(place: Location) {
            session.location(
                place.elapsedRealtimeNanos, place.latitude, place.longitude, place.accuracy,
                place.altitude, place.speed, place.bearing
            )
            main.post {
                val now = state ?: return@post
                now.accuracy = place.accuracy
                // Dururken GPS oynaması yol sayılmasın.
                last?.let { if (place.speed > 1) now.metres += it.distanceTo(place) }
                last = place
                changed()
            }
        }

        // Eski Android sürümlerinde bunların varsayılan gövdesi yok; olmazsa uygulama çöker.
        override fun onProviderEnabled(provider: String) = Unit
        override fun onProviderDisabled(provider: String) = Unit

        @Deprecated("Deprecated in Java")
        @Suppress("OVERRIDE_DEPRECATION")
        override fun onStatusChanged(provider: String?, status: Int, extras: android.os.Bundle?) = Unit
    }

    fun mark(kind: Kind) {
        val now = state ?: return
        val seconds = session.seconds(SystemClock.elapsedRealtimeNanos())
        val open = now.openRoughRoad
        if (kind == Kind.ROUGH_ROAD && open != null) open.end = seconds
        else now.marks += Mark(kind, seconds, if (kind == Kind.ROUGH_ROAD) -1.0 else seconds)
        session.marks(now.marks)
        changed()
    }

    fun undo() {
        val now = state ?: return
        now.marks.removeLastOrNull() ?: return
        session.marks(now.marks)
        changed()
    }

    fun finish() {
        val done = state ?: return
        done.openRoughRoad?.let {
            it.end = session.seconds(SystemClock.elapsedRealtimeNanos())
            session.marks(done.marks)
        }
        stopListening()
        state = null
        running = null
        val context = applicationContext
        Thread {
            val saved = try {
                Archive.save(context, done.folder)
                true
            } catch (error: Exception) {
                false
            }
            main.post {
                onSaved?.invoke(saved)
                // Bu arada yeni bir kayıt başladıysa servis açık kalmalı.
                if (state == null) {
                    stopForeground(STOP_FOREGROUND_REMOVE)
                    stopSelf(this.startId)
                }
            }
        }.start()
        changed()
    }

    private fun stopListening() {
        getSystemService(LocationManager::class.java).removeUpdates(places)
        val sensors = getSystemService(SensorManager::class.java)
        motions.forEach { sensors.unregisterListener(it) }
        motions.clear()
        thread.quit()
        thread.join(2000)
        session.close()
        if (wakeLock.isHeld) wakeLock.release()
    }

    override fun onDestroy() {
        // Sistem servisi kapatırsa dosyalar tamamlansın; zip uygulama açılınca yapılır.
        if (state != null) {
            stopListening()
            state = null
            running = null
        }
        super.onDestroy()
    }

    private fun notification(mode: Mode): Notification {
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(
            NotificationChannel("recording", getString(R.string.recording), NotificationManager.IMPORTANCE_LOW)
        )
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        return Notification.Builder(this, "recording")
            .setSmallIcon(R.drawable.notification)
            .setContentTitle(getString(if (mode == Mode.RECORD) R.string.recording else R.string.marking))
            .setContentIntent(open)
            .setOngoing(true)
            .setUsesChronometer(true)
            .build()
    }

    companion object {
        // 100 Hz; 200 Hz ve altı için ek izin gerekmez.
        private const val PERIOD_MICROS = 10_000
        val SENSORS = mapOf(
            Sensor.TYPE_LINEAR_ACCELERATION to "Accelerometer",
            Sensor.TYPE_GRAVITY to "Gravity",
            Sensor.TYPE_GYROSCOPE to "Gyroscope",
        )

        var state: State? = null
            private set
        var running: RecorderService? = null
            private set
        var onChange: (() -> Unit)? = null
        var onSaved: ((Boolean) -> Unit)? = null

        private fun changed() {
            onChange?.invoke()
        }

        fun start(context: Context, mode: Mode, vehicle: Vehicle?) {
            context.startForegroundService(
                Intent(context, RecorderService::class.java).putExtra("mode", mode.name).putExtra("vehicle", vehicle?.name)
            )
        }
    }
}
