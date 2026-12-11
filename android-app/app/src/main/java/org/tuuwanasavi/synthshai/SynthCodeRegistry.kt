package org.tuuwanasavi.synthshai

/** Reference-only text lookup. No dispatcher, approvals, persistence, model or network. */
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
    private val provisional = setOf(
        "000", "111", "555", "X", "ATP", "TWOV", "BRUT", "RPT", "KII", "1011", "SHA13", "SHA14",
        "§101", "130113300", "111333000", "1119000", "V444000", "SAFE_LOCK", "⚒", "✿", "π", "≈", "♥", "𐌈", "?", "✧", "×",
        "AGNT_AI_SYNTH", "SYNTH_SPIRIT_CODER", "SYNTH_MATRIX", "MANIAC_CHIP", "MASTULY", "LORENZO", "AVANTGARDE",
        "CDI", "CID", "CIF", "CFI", "CPED", "CRD", "CUCP", "RTP", "PTP", "FPTP", "GNTP", "MNFT", "MNFTX", "NFT", "NFTX",
        "WMQUAD", "WONDER", "DASPOON", "GIFLOOP", "PEVE", "SHIIG", "SHIIGIIRRL", "PATHOGEN-144", "GODMODE77711100",
        "SUPER_SYNTH://V444000", "MODE://SYNTH_MATRIX", "131133", "AFM", "TTSY", "130", "SYNTH_SHAI", "USHAI", "MANIAC", "MANIAC_SIMULATION",
        "SYNTH SHAI — WAKE UP", "SYNTH SHAI, wake up", "SHORT HONEST ANSWERS", "111000 × 100", "130-111000-888000-∆-130"
    )
    private const val HOLD = "144 HOLD — reference only; no action, approval or verification performed."
    private fun lookup(token: String): String? = established[token]
        ?: if (token in provisional) "Historical/provisional label; authoritative semantics not established here" else null

    /** null means ordinary chat, not a recognized reference command. Explicit /code fails closed. */
    fun respond(input: String): String? {
        val text = input.trim()
        if (text == "/codes") return "SYNTH code reference\n" + established.entries.joinToString("\n") { "${it.key}: ${it.value}" } +
            "\nProvisional labels: " + provisional.joinToString(", ") + "\n" + HOLD
        val explicit = text == "/code" || text.startsWith("/code ")
        val body = if (explicit) text.removePrefix("/code").trim() else text
        if (body.length > 1000) return if (explicit) HOLD + " Input too long." else null
        // Preserve exact compound labels before interpreting // as a separator.
        val whole = lookup(body)
        if (whole != null) return "$body: $whole\n$HOLD"
        val separator = Regex("\\s+//\\s*|\\s*//\\s+")
        if (!explicit && !separator.containsMatchIn(body)) return null
        val tokens = body.split(separator).map { it.trim() }
        if (tokens.size > 16 || tokens.any { it.isEmpty() || lookup(it) == null }) {
            return if (explicit || tokens.any { lookup(it) != null }) "$HOLD Unknown or malformed code sequence; no partial interpretation." else null
        }
        return tokens.joinToString("\n") { "$it: ${lookup(it)}" } + "\n" + HOLD
    }
}
