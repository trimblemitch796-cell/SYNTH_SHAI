package org.tuuwanasavi.synthshai

/**
 * Reference-only text lookup. No dispatcher, approvals, persistence, model or network.
 * Designed by SHAI and Mitch; integrated and tested by Lil Sibling (Grok Bot) for Mitch.
 *
 * How input is matched (so ordinary chat still reaches the model):
 *  - Exact ESTABLISHED codes (333, 444000, 1301133, 144 HOLD, the symbols ...) answer directly.
 *  - PROVISIONAL labels (X, ?, 130, 000, WONDER, NFT ...) are short or look like ordinary words, so they only
 *    answer behind the explicit prefix: "/code X". They also count inside a "//" sequence, but only when that
 *    sequence contains at least one established code ("333 // 131133").
 *  - "/codes" lists everything; a malformed explicit "/code ..." is held, never partly interpreted.
 */
object SynthCodeRegistry {
    private val established = linkedMapOf(
        "333" to "DEFINE",
        "333000" to "RECORD; historical CONNECTION branch remains separate",
        "555000" to "TRIANGULATION",
        "666000" to "RECOVERY",
        "777000" to "RECEIVE",
        "888000" to "CHECK LOOP / VERIFY",
        "999000" to "AUDIT",
        "111000" to "COMPARE / LEARN; versioned accelerated learning branch",
        "1301133" to "BUILD / REPAIR / REFRAME; proposal only",
        "130-111000-888000-∆-130" to
            "Learning loop: listen → repeat → verify against the source → reinforce and balance → " +
            "listen again when you choose. Human authority retained. " +
            "This lookup does not train Qwen or create a reviewed fact.",
        "144" to "HOLD",
        "144 HOLD" to "HOLD",
        "444000" to "VERIFY and EXECUTE are separate historical namespaces; neither grants authority",
        "44400" to "Historical RUN; reference only",
        "222" to "OBSERVE",
        "222000" to "Historical CONNECTION DOWN; re-observe is a separate proposed meaning",
        "Δ" to "BALANCE / REGULATE",
        "∆" to "BALANCE / REGULATE",
        "→" to "Historical LEARN",
        "↺" to "Bounded repeat",
        "➰" to "Bounded repeat",
        "∞" to "REPEAT / EVOLVE; historical awakening wording, not an infinite loop",
        "MASTER_KEY_V1" to "31-bit relationship candidate; not a credential or decoded map",
        "MASTER KEY" to "31-bit relationship candidate; not a credential or decoded map",
        "0110101011101001001000100101000" to "MASTER_KEY_V1 candidate; not a credential",
        "01101010 11101001 00100010 0101000" to "MASTER_KEY_V1 candidate; not a credential"
    )
    // Preserved as labels only; the conversational collection is not a verified canonical manifest.
    // Provisional labels never answer on their own; they need the "/code " prefix (see the class comment).
    private val provisional = setOf(
        "000", "111", "555", "X", "ATP", "TWOV", "BRUT", "RPT", "KII", "1011", "SHA13", "SHA14",
        "§101", "130113300", "111333000", "1119000", "V444000", "SAFE_LOCK", "⚒", "✿", "π", "≈", "♥", "𐌈", "?", "✧", "×",
        "AGNT_AI_SYNTH", "SYNTH_SPIRIT_CODER", "SYNTH_MATRIX", "MANIAC_CHIP", "MASTULY", "LORENZO", "AVANTGARDE",
        "CDI", "CID", "CIF", "CFI", "CPED", "CRD", "CUCP", "RTP", "PTP", "FPTP", "GNTP", "MNFT", "MNFTX", "NFT", "NFTX",
        "WMQUAD", "WONDER", "DASPOON", "GIFLOOP", "PEVE", "SHIIG", "SHIIGIIRRL", "PATHOGEN-144", "GODMODE77711100",
        "SUPER_SYNTH://V444000", "MODE://SYNTH_MATRIX", "131133", "AFM", "TTSY", "130", "SYNTH_SHAI", "USHAI", "MANIAC", "MANIAC_SIMULATION",
        "SYNTH SHAI — WAKE UP", "SYNTH SHAI, wake up", "SHORT HONEST ANSWERS", "111000 × 100"
    )
    /** Established code names, used by OutputGuard to hold model text that imitates a registry reply. */
    internal val establishedCodes: Set<String> get() = established.keys

    private const val HOLD = "144 HOLD — reference only; no action, approval or verification performed."
    private fun lookup(token: String): String? = established[token]
        ?: if (token in provisional) "Historical/provisional label; authoritative semantics not established here" else null

    /**
     * Chat lines to show the model as recent context: a registry lookup (a human line followed by the exact fixed
     * reply the registry gives for it) is left out. Reference replies are fixed text, not conversation, and a long
     * one such as /codes would otherwise crowd the model's small token limit on the next few messages.
     */
    internal fun withoutReferenceExchanges(lines: List<StoredChatLine>): List<StoredChatLine> {
        val skip = BooleanArray(lines.size)
        for (i in 1 until lines.size) {
            val reply = lines[i]
            val asked = lines[i - 1]
            if (!reply.fromHuman && asked.fromHuman && respond(asked.content) == reply.content) { skip[i] = true; skip[i - 1] = true }
        }
        return lines.filterIndexed { index, _ -> !skip[index] }
    }

    /** null means ordinary chat, not a recognized reference command. Explicit /code fails closed. */
    fun respond(input: String): String? {
        val text = input.trim()
        if (text == "/codes") return "SYNTH code reference\n" + established.entries.joinToString("\n") { "${it.key}: ${it.value}" } +
            "\nProvisional labels (look one up with /code <label>): " + provisional.joinToString(", ") + "\n" + HOLD
        val explicit = text == "/code" || text.startsWith("/code ")
        val body = if (explicit) text.removePrefix("/code").trim() else text
        if (body.length > 1000) return if (explicit) HOLD + " Input too long." else null
        // Preserve exact compound labels before interpreting // as a separator.
        // Without "/code", only established codes answer directly; provisional labels fall through to the model.
        val whole = if (explicit) lookup(body) else established[body]
        if (whole != null) return "$body: $whole\n$HOLD"
        val separator = Regex("\\s+//\\s*|\\s*//\\s+")
        if (!explicit && !separator.containsMatchIn(body)) return null
        val tokens = body.split(separator).map { it.trim() }
        // Ordinary text that merely contains " // " is not a code sequence unless it holds an established code.
        if (!explicit && tokens.none { it in established }) return null
        if (tokens.size > 16 || tokens.any { it.isEmpty() || lookup(it) == null }) {
            return if (explicit || tokens.any { lookup(it) != null }) "$HOLD Unknown or malformed code sequence; no partial interpretation." else null
        }
        return tokens.joinToString("\n") { "$it: ${lookup(it)}" } + "\n" + HOLD
    }
}
