package org.tuuwanasavi.synthshai.lessons

import java.io.File
import org.junit.Test

/** Runs the contract suite against this standalone module's actual bundled assets. */
class LessonLibraryJvmTest {
    @Test
    fun contractAndBundledPack() {
        val assets = File(System.getProperty("lesson.assets.dir")
            ?: "src/main/assets/${LessonLibrary.ASSET_DIRECTORY}")
        check(assets.isDirectory) { "The vietnamese-lessons module's bundled lesson assets are missing: $assets" }
        LessonLibraryTest.main(arrayOf(assets.absolutePath))
    }
}
