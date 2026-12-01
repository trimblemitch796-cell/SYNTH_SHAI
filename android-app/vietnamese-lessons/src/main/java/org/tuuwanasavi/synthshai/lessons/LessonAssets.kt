package org.tuuwanasavi.synthshai.lessons

import android.content.res.AssetManager

/** Loads only the three bundled lesson assets. Failures must remain visible to the user. */
object LessonAssets {
    fun load(assets: AssetManager): LessonLibrary {
        fun read(name: String): ByteArray = assets.open("${LessonLibrary.ASSET_DIRECTORY}/$name").use {
            LessonLibrary.readBounded(it)
        }
        return LessonLibrary.fromUtf8(read("lessons.tsv"), read("phrases.tsv"), read("quizzes.tsv"))
    }
}
