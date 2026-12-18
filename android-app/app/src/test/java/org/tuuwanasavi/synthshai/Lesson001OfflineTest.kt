package org.tuuwanasavi.synthshai

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/**
 * EMU-06 follow-up (airplane mode before the lesson). Source-level guards: starting Lesson 001 must not depend on a
 * connection, so nothing in the app may read connectivity state, and the lesson screen must not show connecting or
 * loading UI. Pure JVM: these read the source files (the working directory of a unit test is the app module). They show
 * what the code does not contain; they are not an emulator run and do not prove that Android cuts the network.
 * Written by Muskegon (Grok Bot) for Mitch.
 */
class Lesson001OfflineTest {
    private val sourceDir = File("src/main/java/org/tuuwanasavi/synthshai")

    private fun mainActivity(): String = File(sourceDir, "MainActivity.kt").readText()

    /** The lesson dialog exactly as MainActivity.kt builds it, from its opening line to its Close button. */
    private fun lessonDialog(): String {
        val source = mainActivity()
        val start = source.indexOf("if (lessonOpen) AlertDialog(")
        val closeButton = "confirmButton = { TextButton(onClick = { lessonOpen = false }) { Text(\"Close\") } }"
        val end = source.indexOf(closeButton, start)
        assertTrue("lesson dialog start not found", start >= 0)
        assertTrue("lesson dialog end not found", end > start)
        return source.substring(start, end + closeButton.length)
    }

    @Test
    fun lessonTextNeverMentionsConnectivityOrLoading() {
        val words = Regex("network|internet|online|offline|wi-?fi|airplane|connect|loading|please wait", RegexOption.IGNORE_CASE)
        val texts = Lesson001.ownTexts() + Lesson001.QUOTED_CLAIM
        val hits = texts.filter { words.containsMatchIn(it) }
        assertEquals("lesson text that mentions connectivity: " + hits, emptyList<String>(), hits)
    }

    @Test
    fun lessonDialogHasNoConnectivityOrProgressWidgets() {
        val banned = Regex("ProgressIndicator|ConnectivityManager|NetworkCapabilities|NetworkInfo|isOnline|isConnected|Settings\\.Global|AIRPLANE")
        val hit = banned.find(lessonDialog())
        assertTrue("connectivity or spinner code in the lesson dialog: " + hit?.value, hit == null)
    }

    @Test
    fun theLessonButtonDependsOnNeitherTheModelNorAnyConnection() {
        val line = mainActivity().lines().single { it.contains("lessonOpen = true") }
        assertTrue("Lesson button line: " + line, line.contains("enabled = !busy"))
        val dependsOn = Regex("ready|model|network|online|connect", RegexOption.IGNORE_CASE)
        assertTrue("the Lesson button must not wait for a model or a connection: " + line, !dependsOn.containsMatchIn(line))
    }

    @Test
    fun noAppSourceReadsConnectivityOrOpensAConnection() {
        // OutputGuard.kt names network words on purpose as deny rules, so it is skipped (as in RTE-12).
        val banned = Regex("ConnectivityManager|NetworkCapabilities|NetworkInfo|NetworkRequest|registerNetworkCallback|ACCESS_NETWORK_STATE|" +
            "AIRPLANE_MODE|WifiManager|HttpURLConnection|openConnection|java\\.net\\.Socket|java\\.net\\.URL\\b|okhttp|android\\.webkit")
        val files = sourceDir.walkTopDown().filter { it.isFile && it.extension == "kt" && it.name != "OutputGuard.kt" }.toList()
        assertTrue("source files found: " + files.size, files.size >= 10)
        val hits = files.mapNotNull { f -> banned.find(f.readText())?.let { f.name + ": " + it.value } }
        assertEquals("connectivity or connection code in the app: " + hits, emptyList<String>(), hits)
    }
}
