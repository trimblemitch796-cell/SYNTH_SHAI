package org.tuuwanasavi.synthshai

import java.security.MessageDigest

/**
 * Prompt token budget for the phone model. The native engine (chat.cpp) tokenises the prompt into at most
 * [PROMPT_LIMIT] tokens and fails closed above that ("Context is full"), so a prompt must be built to fit BEFORE it is
 * sent. The app has no tokenizer in Kotlin, so this uses:
 *  - for the fixed frame (chat-template tags + SHAI persona + source-reader rules, [SourceReader.frame]): the count
 *    measured with the real Qwen2.5 tokenizer, pinned to that exact text by its SHA-256 (any other text falls back to
 *    [estimate]);
 *  - for everything else (question, excerpt, framing): [estimate], a per-character bound calibrated to OVER-estimate
 *    real text in every script measured (Kannada, Telugu, Tamil, Malayalam, Hindi, Bengali, Thai, Chinese, Japanese,
 *    Korean, Vietnamese, Russian, Arabic, Greek, emoji, digits, English, code). android-app/tools/token_budget_check.py
 *    re-checks this against the real tokenizer and re-measures the pin.
 * It is a bound, not a promise: a prompt the estimate misjudges still hits the native fail-closed check. No model text
 * is ever cut; only the source excerpt is shortened (SourceReader).
 */
internal object TokenBudget {
    /** chat.cpp: std::vector<llama_token> tokens(928); n_ctx 1024 leaves 96 tokens for the reply. */
    const val PROMPT_LIMIT = 928
    /** Slack for tokens merging differently where separately measured pieces meet. */
    const val BOUNDARY_MARGIN = 8
    /** Real Qwen2.5 tokens of [SourceReader.frame] for the shipped persona (token_budget_check.py re-measures it). */
    const val FRAME_TOKENS = 208
    const val FRAME_SHA256 = "0d6cc6a2e2b4f0e08587764f88a1a96a3484eee7e63a92542135cd148d2fcd18"

    /**
     * Per code point, in tenths of a token. Measured worst real rates (tokens per character, Qwen2.5 tokenizer, 300-char
     * samples): Telugu 1.42, Kannada 1.34, Malayalam 1.35, Tamil 1.10, Bengali 1.08, Hindi 0.91, CJK 0.57, Korean 0.53,
     * Japanese 0.52, Thai 0.49, English 0.23. Weights: ASCII letter 0.6, space 0.3, other ASCII 1; Thai 1; CJK, kana,
     * Hangul and full-width forms 1.5; uncommon 3-byte blocks (CJK Extension A, Yi, private use) 3, their byte count and
     * so a hard bound (round 4, Hope: these ran 3.2-3.8 real tokens per character); any other 2- or 3-byte UTF-8
     * character 2 (Indic included); emoji and pictographs (U+1F000-1FAFF) 3 (round 5 measured 2.2 real tokens per code point
     * on its own sample, 300-character runs from U+1F000-1F2FF and U+1F900-1FAFF; round 6, Jupiter and Hope measured every code
     * point in the range: none takes more than 3, and U+1F040-1F07F, U+1F280-1F2FF, U+1F700-1F77F, U+1F840-1F8FB and U+1FA00-1FAFF
     * contain points that take exactly three tokens (756 of their 764 points). Reported scan evidence (recomputed in round 8): 822 across the full U+1F000-1FAFF scan, including these five
     * ranges, which contain 764 points; 66 of the 822 are outside the five ranges. So 3 is a tight upper bound with no slack there. 4 would be safe too, but the longer persona left no room for a 300-character emoji question);
     * any other 4-byte character 4, its UTF-8 byte count. That is a bound for the ENGINE's tokenizer (llama.cpp byte-level BPE
     * from the GGUF, which does not normalise text: round 6 measured every assigned code point U+10000-2FFFF and none exceeds 4).
     * It is not a bound for a tokenizer that applies Unicode NFC first: the Hugging Face tokenizer.json does, and U+1D15E-1D164
     * and U+1D1BB-1D1C0 (musical symbols that NFC decomposes into two or three 4-byte code points) then cost up to 6 (Hope,
     * U+1D160-1D168). If text ever did tokenise above its estimate, chat.cpp's 928-token check refuses it (fails closed).
     */
    fun estimate(text: String): Int {
        var tenths = 0L
        var i = 0
        while (i < text.length) {
            val cp = text.codePointAt(i)
            i += Character.charCount(cp)
            tenths += when {
                cp < 0x80 && ((cp >= 'a'.code && cp <= 'z'.code) || (cp >= 'A'.code && cp <= 'Z'.code)) -> 6
                cp == ' '.code -> 3
                cp < 0x80 -> 10
                cp in 0x0E00..0x0E7F -> 10                                   // Thai
                cp in 0x3400..0x4DBF || cp in 0xA000..0xA4CF || cp in 0xE000..0xF8FF -> 30  // CJK Ext-A, Yi, private use
                cp in 0x3000..0x30FF || cp in 0x4E00..0x9FFF ||
                    cp in 0xAC00..0xD7AF || cp in 0xFF00..0xFFEF -> 15        // CJK, kana, Hangul, full-width
                cp < 0x10000 -> 20
                cp in 0x1F000..0x1FAFF -> 30                                 // emoji and pictographs: worst real 3.0 per code point (U+1F700-1F77F, U+1FA00-1FAFF)
                else -> 40
            }
        }
        return ((tenths + 9) / 10).toInt()
    }

    fun frameTokens(frame: String): Int = if (sha256(frame) == FRAME_SHA256) FRAME_TOKENS else estimate(frame)

    fun sha256(text: String): String = MessageDigest.getInstance("SHA-256").digest(text.encodeToByteArray())
        .joinToString("") { "%02x".format(it) }
}
