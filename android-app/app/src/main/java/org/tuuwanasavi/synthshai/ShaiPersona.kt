package org.tuuwanasavi.synthshai

/**
 * SHAI's default persona. The text lives in ONE file, shai_persona/SHAI_PERSONA.txt at the repository root; the Gradle
 * task bundleShaiPersona copies it into the app's assets, and this object only renders it. Pure Kotlin (no Android
 * imports) so the JVM tests can run it. The Python side (shai_persona/__init__.py) uses the identical rules:
 * "#" lines and blank lines are dropped, "[offline] " lines are kept for on-device builds, "[online] " lines for
 * hosted builds, and everything else is kept. This is prompt guidance, not a safety control: OutputGuard still checks
 * every reply.
 */
internal object ShaiPersona {
    const val ASSET_PATH = "shai_persona/SHAI_PERSONA.txt"
    private const val OFFLINE_TAG = "[offline] "
    private const val ONLINE_TAG = "[online] "

    /** Renders the persona for an on-device build ([online] = false) or a hosted one. Throws if it would be empty or unsafe. */
    fun render(raw: String, online: Boolean = false): String {
        val kept = raw.replace("\r\n", "\n").split("\n").mapNotNull { line ->
            when {
                line.isBlank() || line.startsWith("#") -> null
                line.startsWith(OFFLINE_TAG) -> if (online) null else line.removePrefix(OFFLINE_TAG)
                line.startsWith(ONLINE_TAG) -> if (online) line.removePrefix(ONLINE_TAG) else null
                else -> line
            }
        }.filter { it.isNotBlank() }  // a tag followed only by spaces is not content
        val text = kept.joinToString("\n")
        require(text.isNotBlank()) { "SHAI persona is empty." }
        require(!text.contains("<|")) { "SHAI persona may not contain chat-template markers." }
        return text
    }
}
