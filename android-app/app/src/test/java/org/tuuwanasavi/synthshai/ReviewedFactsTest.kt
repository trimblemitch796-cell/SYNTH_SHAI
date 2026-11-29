package org.tuuwanasavi.synthshai

import java.io.ByteArrayOutputStream
import java.io.DataOutputStream
import java.util.Base64
import org.junit.Assert.*
import org.junit.Test

class ReviewedFactsTest {
    private fun fact(id: String = "cosmic") = ReviewedFact(
        id, "Primary cosmic rays", listOf("cosmic ray", "cosmic rays"),
        "Primary cosmic rays arrive from space; atmospheric collisions produce secondary particles.",
        "CERN — Cosmic rays: particles from outer space"
    )

    private fun invalid(block: () -> Unit) {
        try { block(); fail("Expected invalid reviewed facts to be rejected") }
        catch (_: IllegalArgumentException) { }
    }

    private fun binary(write: (DataOutputStream) -> Unit): String {
        val bytes = ByteArrayOutputStream()
        DataOutputStream(bytes).use(write)
        return Base64.getEncoder().encodeToString(bytes.toByteArray())
    }

    private fun unchecked(items: List<ReviewedFact>): String = binary { output ->
        output.writeInt(1); output.writeInt(items.size)
        items.forEach { item ->
            output.writeUTF(item.id); output.writeUTF(item.topic)
            output.writeInt(item.keywords.size)
            item.keywords.forEach { output.writeUTF(it) }
            output.writeUTF(item.fact); output.writeUTF(item.source)
        }
    }

    private fun row(item: ReviewedFact): String =
        listOf(item.id, item.topic, item.keywords.joinToString(";"), item.fact, item.source).joinToString("\t")

    @Test fun preservesExactFactsIncludingUnicode() {
        val items = listOf(fact(), fact("unicode").copy(topic = "Résumé ∆", fact = "你好 — café 🧬"))
        assertEquals(items, ReviewedFacts.decode(ReviewedFacts.encode(items)))
    }

    @Test fun emptyAndDeletedRecordsStayDeletedAfterRestore() {
        assertEquals(emptyList<ReviewedFact>(), ReviewedFacts.decode(ReviewedFacts.encode(emptyList())))
        val remaining = listOf(fact("first"), fact("second")).filterNot { it.id == "first" }
        assertEquals(remaining, ReviewedFacts.decode(ReviewedFacts.encode(remaining)))
    }

    @Test fun largestAllowedRecordsRoundTrip() {
        val items = (1..ReviewedFacts.maxRecords).map { number ->
            ReviewedFact(number.toString().padEnd(64, '界'), "界".repeat(60),
                (1..6).map { it.toString().padEnd(40, '界') }, "界".repeat(400), "界".repeat(240))
        }
        assertEquals(items, ReviewedFacts.decode(ReviewedFacts.encode(items)))
    }

    @Test fun rejectsDuplicateIdsAndTooManyRecords() {
        invalid { ReviewedFacts.encode(listOf(fact(), fact())) }
        invalid { ReviewedFacts.encode((1..9).map { fact(it.toString()) }) }
        invalid { ReviewedFacts.decode(unchecked(listOf(fact(), fact()))) }
    }

    @Test fun validatesEveryFieldAndKeywordLimit() {
        val item = fact()
        val invalidItems = listOf(
            item.copy(id = ""), item.copy(id = " "), item.copy(id = "i".repeat(65)),
            item.copy(topic = " "), item.copy(topic = "t".repeat(61)),
            item.copy(fact = ""), item.copy(fact = "f".repeat(401)),
            item.copy(source = ""), item.copy(source = "s".repeat(241)),
            item.copy(keywords = emptyList()), item.copy(keywords = List(7) { "word" }),
            item.copy(keywords = listOf("ab")), item.copy(keywords = listOf("k".repeat(41))),
            item.copy(keywords = listOf("   ")), item.copy(keywords = listOf("---"))
        )
        invalidItems.forEach { bad -> invalid { ReviewedFacts.validate(bad) } }
        invalid { ReviewedFacts.decode(unchecked(listOf(item.copy(fact = "f".repeat(401))))) }
    }

    @Test fun corruptOversizedAndTruncatedDataAreReported() {
        listOf("", "not base64!", "A".repeat(40001), ReviewedFacts.encode(listOf(fact())).dropLast(8))
            .forEach { encoded -> invalid { ReviewedFacts.decode(encoded) } }
        invalid { ReviewedFacts.decode(binary { it.writeInt(2); it.writeInt(0) }) }
        for (count in listOf(-1, 9)) invalid {
            ReviewedFacts.decode(binary { it.writeInt(1); it.writeInt(count) })
        }
        invalid { ReviewedFacts.decode(binary { it.writeInt(1); it.writeInt(0); it.writeByte(42) }) }
        for (keywordCount in listOf(0, 7)) invalid {
            ReviewedFacts.decode(binary {
                it.writeInt(1); it.writeInt(1); it.writeUTF("id"); it.writeUTF("topic"); it.writeInt(keywordCount)
            })
        }
    }

    @Test fun seedReadsFiveColumnsWithoutTreatingCommentsAsRecords() {
        val items = listOf(fact(), fact("second"))
        val seed = "# Reviewed facts\r\n\r\n" + items.joinToString("\r\n", postfix = "\r\n", transform = ::row)
        assertEquals(items, ReviewedFacts.seed(seed))
        assertTrue(ReviewedFacts.seed("# No initial facts\n").isEmpty())
    }

    @Test fun seedRejectsMalformedDuplicateOrOversizedRecords() {
        invalid { ReviewedFacts.seed("only\tthree\tcolumns") }
        invalid { ReviewedFacts.seed(row(fact()) + "\n" + row(fact())) }
        invalid { ReviewedFacts.seed(row(fact().copy(keywords = listOf("ab")))) }
        invalid { ReviewedFacts.seed((1..9).joinToString("\n") { row(fact(it.toString())) }) }
        invalid { ReviewedFacts.seed(" ".repeat(12001)) }
    }

    @Test fun relevanceNormalizesCaseHyphensAndWhitespace() {
        val items = listOf(fact())
        for (question in listOf("What are COSMIC-RAYS?", "Explain cosmic—rays.", "cosmic \t\n rays")) {
            assertEquals(items, ReviewedFacts.relevant(question, items))
        }
        assertTrue(ReviewedFacts.relevant("Reply with LAKE42", items).isEmpty())
    }

    @Test fun relevanceRequiresWholeWordsAndTreatsRegexCharactersLiterally() {
        val ray = fact().copy(keywords = listOf("ray"))
        assertTrue(ReviewedFacts.relevant("array, tray, xray and rayless", listOf(ray)).isEmpty())
        assertEquals(listOf(ray), ReviewedFacts.relevant("A ray?", listOf(ray)))
        val language = fact("language").copy(keywords = listOf("c++"))
        assertEquals(listOf(language), ReviewedFacts.relevant("Explain C++?", listOf(language)))
        assertTrue(ReviewedFacts.relevant("Explain ccc", listOf(language)).isEmpty())
    }

    @Test fun relevanceReturnsAtMostTwoInStableOrder() {
        val items = (1..4).map { fact(it.toString()) }
        assertEquals(items.take(2), ReviewedFacts.relevant("Explain cosmic rays", items))
    }
}
