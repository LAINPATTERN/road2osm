// road2osm - Copyright (C) 2026 Ejderhan Sarp Bayram
// SPDX-License-Identifier: GPL-3.0-only

package org.road2osm.recorder

import android.content.ContentUris
import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Environment
import android.provider.MediaStore
import java.io.File
import java.io.IOException
import java.text.ParseException
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** Biten kayıtlar: Download/road2osm klasöründeki zip dosyaları. */
object Archive {
    data class Item(val uri: Uri, val name: String, val bytes: Long) {
        /** Dosya adı: 2026-12-27_17-03-43_car-loaded.zip; başka bir adla gelirse null. */
        val date: Date? get() = try {
            SimpleDateFormat("yyyy-MM-dd_HH-mm-ss", Locale.ROOT).parse(name)
        } catch (error: ParseException) {
            null
        }
        private val type get() = name.removeSuffix(".zip").substringAfterLast('_')
        val vehicle get() = Vehicle.entries.find { it.id == type }
        val isMarks get() = type == "marks"
    }

    private val directory = "${Environment.DIRECTORY_DOWNLOADS}/road2osm/"
    private val collection = MediaStore.Downloads.EXTERNAL_CONTENT_URI

    fun working(context: Context) = File(context.filesDir, "sessions")

    /** Klasörü zip yapıp Download'a koyar; başarılı olunca çalışma klasörünü siler. */
    @Synchronized
    fun save(context: Context, folder: File) {
        if (!folder.exists()) return // öteki iş parçacığı kaydetmiş
        if (!Session.isUseful(folder)) {
            folder.deleteRecursively()
            return
        }
        val resolver = context.contentResolver
        val values = ContentValues().apply {
            put(MediaStore.Downloads.DISPLAY_NAME, "${folder.name}.zip")
            put(MediaStore.Downloads.MIME_TYPE, "application/zip")
            put(MediaStore.Downloads.RELATIVE_PATH, directory)
            put(MediaStore.Downloads.IS_PENDING, 1)
        }
        val uri = resolver.insert(collection, values) ?: throw IOException("insert")
        try {
            (resolver.openOutputStream(uri) ?: throw IOException("open")).use { Session.zip(folder, it) }
            resolver.update(uri, ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }, null, null)
        } catch (error: Exception) {
            resolver.delete(uri, null, null)
            throw error
        }
        folder.deleteRecursively()
    }

    /** Uygulama kayıt sırasında kapandıysa yarım kalan klasörleri kurtarır. */
    fun recover(context: Context) {
        for (folder in working(context).listFiles().orEmpty()) {
            if (folder == RecorderService.state?.folder) continue
            try {
                save(context, folder)
            } catch (error: Exception) {
                // Klasör yerinde kalır, bir sonraki açılışta yeniden denenir.
            }
        }
    }

    fun list(context: Context): List<Item> {
        val columns = arrayOf(MediaStore.Downloads._ID, MediaStore.Downloads.DISPLAY_NAME, MediaStore.Downloads.SIZE)
        val found = ArrayList<Item>()
        context.contentResolver.query(
            collection, columns, "${MediaStore.Downloads.RELATIVE_PATH} = ?", arrayOf(directory),
            "${MediaStore.Downloads.DATE_ADDED} DESC"
        )?.use {
            while (it.moveToNext()) found += Item(ContentUris.withAppendedId(collection, it.getLong(0)), it.getString(1), it.getLong(2))
        }
        return found
    }
}
