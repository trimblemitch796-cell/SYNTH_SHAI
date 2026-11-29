package org.tuuwanasavi.synthshai

import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.DataInputStream
import java.io.DataOutputStream
import java.util.Base64
import java.util.Locale

internal data class ReviewedFact(
    val id: String,
    val topic: String,
    val keywords: List<String>,
    val fact: String,
    val source: String
)

/** Bounded reviewed notes, separate from chat history; no training or network access. */
internal object ReviewedFacts {
    const val maxRecords = 8
    private const val version = 1
    private const val maxEncodedChars = 40000
    private const val maxBinaryBytes = 30000
    private const val maxSeedChars = 12000
    private val separators = Regex("[\\s\\p{Z}\\p{Pd}]+")

    private fun normalized(text: String): String =
        separators.replace(text.lowercase(Locale.ROOT), " ").trim()

    fun validate(item: ReviewedFact) {
        require(item.id.isNotBlank() && item.id.length <= 64) { "Fact ID must contain 1–64 characters." }
        require(item.topic.isNotBlank() && item.topic.length <= 60) { "Topic must contain 1–60 characters." }
        require(item.fact.isNotBlank() && item.fact.length <= 400) { "Fact must contain 1–400 characters." }
        require(item.source.isNotBlank() && item.source.length <= 240) { "Source must contain 1–240 characters." }
        require(item.keywords.size in 1..6) { "Use 1–6 keywords or phrases." }
        require(item.keywords.all { it.length in 3..40 && normalized(it).isNotBlank() }) {
            "Each keyword or phrase must contain 3–40 characters."
        }
    }

    private fun validateAll(items: List<ReviewedFact>) {
        require(items.size <= maxRecords) { "Keep at most $maxRecords reviewed facts." }
        items.forEach(::validate)
        require(items.map { it.id }.distinct().size == items.size) { "Reviewed fact IDs must be unique." }
    }

    fun encode(items: List<ReviewedFact>): String {
        validateAll(items)
        val bytes = ByteArrayOutputStream()
        DataOutputStream(bytes).use { output ->
            output.writeInt(version)
            output.writeInt(items.size)
            items.forEach { item ->
                output.writeUTF(item.id)
                output.writeUTF(item.topic)
                output.writeInt(item.keywords.size)
                item.keywords.forEach { output.writeUTF(it) }
                output.writeUTF(item.fact)
                output.writeUTF(item.source)
            }
        }
        return Base64.getEncoder().encodeToString(bytes.toByteArray())
    }

    /** Invalid persisted data is reported to the caller, never silently replaced by seed facts. */
    fun decode(encoded: String): List<ReviewedFact> {
        require(encoded.length <= maxEncodedChars) { "Saved reviewed facts are too large." }
        try {
            val bytes = Base64.getDecoder().decode(encoded)
            require(bytes.size <= maxBinaryBytes) { "Saved reviewed facts are too large." }
            return DataInputStream(ByteArrayInputStream(bytes)).use { input ->
                require(input.readInt() == version) { "Unsupported reviewed facts version." }
                val count = input.readInt()
                require(count in 0..maxRecords) { "Invalid reviewed facts count." }
                val items = ArrayList<ReviewedFact>(count)
                repeat(count) {
                    val id = input.readUTF()
                    val topic = input.readUTF()
                    val keywordCount = input.readInt()
                    require(keywordCount in 1..6) { "Invalid reviewed fact keyword count." }
                    val keywords = List(keywordCount) { input.readUTF() }
                    items.add(ReviewedFact(id, topic, keywords, input.readUTF(), input.readUTF()))
                }
                require(input.read() == -1) { "Unexpected trailing reviewed facts data." }
                validateAll(items)
                items
            }
        } catch (error: IllegalArgumentException) {
            throw error
        } catch (error: Exception) {
            throw IllegalArgumentException("Saved reviewed facts could not be read.", error)
        }
    }

    /** Five TSV columns: ID, topic, semicolon-separated keywords, fact, source. */
    fun seed(assetText: String): List<ReviewedFact> {
        require(assetText.length <= maxSeedChars) { "Reviewed facts seed is too large." }
        val items = assetText.lineSequence()
            .filter { it.isNotBlank() && !it.trimStart().startsWith("#") }
            .map { line ->
                val fields = line.split('\t').map { it.trim() }
                require(fields.size == 5) { "Reviewed facts seed must have five columns." }
                ReviewedFact(fields[0], fields[1], fields[2].split(';').map { it.trim() }, fields[3], fields[4])
            }.toList()
        validateAll(items)
        return items
    }

    /** Lexical lookup in the current question only, not semantic understanding or a factuality check. */
    fun relevant(question: String, items: List<ReviewedFact>): List<ReviewedFact> {
        validateAll(items)
        val text = normalized(question)
        return items.filter { item ->
            item.keywords.any { keyword ->
                Regex("(?<![\\p{L}\\p{N}_])${Regex.escape(normalized(keyword))}(?![\\p{L}\\p{N}_])")
                    .containsMatchIn(text)
            }
        }.take(2)
    }
}
