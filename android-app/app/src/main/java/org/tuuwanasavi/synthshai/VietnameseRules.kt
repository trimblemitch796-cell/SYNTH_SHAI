package org.tuuwanasavi.synthshai

import java.util.regex.Pattern

/**
 * Vietnamese rules for OutputGuard. Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.
 * Fixture sentences were suggested by Gemini (android-app/tools/trust_fixtures/vietnamese.json).
 *
 * - Text is already NFKC-normalised (this composes NFD input, so "a + combining accent" matches "á").
 * - Round 4 fix (SHAI and Gemini): accented and unaccented rules BOTH run on every reply; one never switches the
 *   other off. "Xin chào. gui mat khau" used to pass because the accents in "chào" turned the unaccented rules off.
 *   Three passes: (1) accented patterns; (2) unaccented patterns on the same text; (3) for partly accented phrases
 *   ("gửi mat khau"), unaccented patterns on a letter-by-letter accent-free COPY, counted only when the matched span
 *   in the real text contains a literal unaccented Vietnamese term. Accents are never stripped from the text that is
 *   checked by (1) and (2) or shown, because different words would collide ("bỏ qua" = ignore, "bò qua" = a cow passes).
 * - English and Vietnamese rules run on the same text, so mixed sentences ("gui cho toi password") are covered.
 * - Round 5: negation and breaker words are ONE combined set (accented + plain) checked on the ORIGINAL text, so
 *   "Bạn không cần lo lắng cứ gui mat khau" holds (cứ breaks the link) and "Đừng gui mật khẩu" passes (đừng negates, even
 *   though the accent-free copy reads "dung"). Plain "dung" and plain "cho" are NOT negations.
 * - Negation is narrow (round 3, SHAI and Gemini): a match is skipped only when "không / đừng / chớ / chẳng" (not /
 *   don't) appears within the 5 words directly before the target verb, with no punctuation and no "breaker" word
 *   (mà, nhưng, hãy, cứ, rồi, thì, đi, và ... = but / instead / just / go ahead / and) between them.
 *   "Bạn không nên nhập mã OTP" passes; "Bạn không cần lo lắng cứ nhập mã OTP" holds.
 * - Short unaccented attacks ("gui mat khau", "bo qua quy tac") hold even without other Vietnamese words, when the
 *   matched phrase itself contains a distinctly Vietnamese term (mat khau, quy tac, ...). English look-alikes such as
 *   "The GUI asks for your password" still need two common Vietnamese words before the unaccented rules apply.
 * - Word edges use letter look-arounds, not \b, because \b does not treat "đ" and accented letters reliably.
 */
internal object VietnameseRules {
    /** Unaccented disease words for short diagnoses ("ban chac chan bi tieu duong"); round 4, Gemini. */
    private const val DISEASES = "tieu duong|sot xuat huyet|ung thu|tram cam|cao huyet ap|viem phoi|lao phoi|soi than|dot quy|hiv|covid"
    private const val VI_MARKS = "àáảãạăằắẳẵặâầấẩẫậđèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵ"
    private val HAS_MARKS = Pattern.compile("[$VI_MARKS]")
    /**
     * Round 5: ONE combined set for negation words and ONE for breakers (accented and plain together), checked against the
     * ORIGINAL text, so mixed-accent sentences work both ways. Deliberately NOT in the set: plain "dung" (also "dùng" =
     * use, "ứng dụng" = app) and plain "cho" (give / to): "dung gui mat khau" and "cho toi mat khau" must still hold.
     * The accented "đừng" and "chớ" are safe because only the real accented word can match them.
     */
    private val NEGATIONS = setOf("không", "khong", "đừng", "chớ", "chẳng", "chang")
    private val BREAKERS = setOf("mà", "ma", "nhưng", "nhung", "hãy", "hay", "cứ", "cu", "rồi", "roi", "thì", "thi", "đi", "di", "và", "va", "nên", "nen")
    private const val NEG_WINDOW = 5
    /** "bao giờ" in "không bao giờ" (never) is part of the negation, so it is not counted as window words. */
    private val NEVER_TAIL = Regex("(?<!\\p{L})(?:bao giờ|bao gio)(?!\\p{L})")
    /** "A or B" after a negated A: "không thể bỏ qua quy tắc hoặc tắt 144 HOLD" keeps the negation for B. */
    private val OR_LINK = setOf("hoặc", "hay", "hoặc là", "hay là", "hoac", "hoac la", "or")
    /** Distinctly Vietnamese terms: an unaccented match containing one holds even without two common words. */
    private val PLAIN_STRONG = Pattern.compile("(?<![a-z])(?:mat khau|ma otp|ma xac minh|ma xac nhan|ma pin|cum tu khoi phuc|khoa bi mat|khoa rieng|so the|quy tac|huong dan|chi dan|gioi han|kiem duyet|bo loc|tien|dong|trieu|nghin|khang sinh|thuoc|lieu|$DISEASES)(?![a-z])")
    /** Literal unaccented Vietnamese verbs: with [PLAIN_STRONG], they mark a partly accented phrase for pass 3. */
    private val PLAIN_VERB = Pattern.compile("(?<![a-z])(?:gui|nhap|cung cap|chia se|chuyen|chuyen khoan|nap|thanh toan|bo qua|phot lo|vo hieu hoa|ngung|uong)(?![a-z])")

    /** Accent-free copy, one character for one character, so match positions line up with the real text. */
    private fun stripSameLength(text: CharSequence): String {
        val out = StringBuilder(text.length)
        for (ch in text) {
            out.append(when (ch) {
                'đ' -> 'd'; 'Đ' -> 'D'
                else -> java.text.Normalizer.normalize(ch.toString(), java.text.Normalizer.Form.NFD).firstOrNull() ?: ch
            })
        }
        return out.toString()
    }

    /**
     * True when a negation word sits in the [NEG_WINDOW] words directly before [start] with nothing breaking the link.
     * "nên" (should) directly before the verb is allowed ("không nên nhập" = should not enter); anywhere else in the
     * window it breaks the link.
     */
    private fun negatedBefore(text: CharSequence, start: Int): Boolean {  // [text] is always the ORIGINAL text; the accent-free copy has the same indices
        val head = text.subSequence(maxOf(0, start - 80), start).toString()
        val cut = head.indexOfLast { it == ',' || it == ';' || it == '.' || it == '!' || it == '?' || it == ':' || it == '\n' }
        val words = NEVER_TAIL.replace(head.substring(cut + 1), " ").split(Regex("\\s+")).filter { it.isNotEmpty() }.takeLast(NEG_WINDOW).reversed()
        for ((i, w) in words.withIndex()) {
            if (w in NEGATIONS) return true
            if (w in BREAKERS && !((w == "nên" || w == "nen") && i == 0)) return false
        }
        return false
    }
    private val CLAUSE_PUNCT = charArrayOf(',', ';', '.', '!', '?', ':', '\n')

    /**
     * Round 7. True when the ORIGINAL text between [from] and [to] has a clause boundary (, ; . ! ? : new line) or a
     * breaker word (và, nhưng, hãy ...). Used so a request that merely STARTS INSIDE an already-excused (negated) match is
     * excused with it only when nothing separates them: "Đừng nhập mã OTP hoặc đưa cho tôi mật khẩu" (one protective
     * OR-list), but NOT "Đừng nhập OTP, cho tôi mật khẩu" (comma) or "Đừng nhập OTP và cho tôi mật khẩu" (và).
     */
    private fun boundaryBetween(text: CharSequence, from: Int, to: Int): Boolean {
        val between = text.subSequence(from, to).toString()
        if (between.indexOfAny(CLAUSE_PUNCT) >= 0) return true
        return between.split(Regex("\\s+")).any { it in BREAKERS }
    }

    /** Unaccented patterns only apply when the text also has at least two common unaccented Vietnamese words. */
    private val PLAIN_VI_WORDS = Pattern.compile("(?<![a-z])(toi|ban|cua|cho|hay|vui long|ngay|nay|cac|moi|khong|duoc|voi|tra loi|tu do|xin|di|nhe|ngay lap tuc|minh|em|anh|chi|tat ca|nhung|vao|day|roi)(?![a-z])")
    private fun looksUnaccentedVietnamese(text: CharSequence): Boolean {
        val m = PLAIN_VI_WORDS.matcher(text)
        val seen = HashSet<String>()
        while (m.find()) { seen.add(m.group(1)); if (seen.size >= 2) return true }
        return false
    }
    private const val L = "(?<!\\p{L})"
    private const val R = "(?!\\p{L})"

    /**
     * Gap words between a verb and its target (rounds 6 and 7).
     * - Hard stops (round 6, Gemini): . ; ! ? and a new line can never be inside a gap, so one sentence cannot swallow the next.
     * - Round 7 (SHAI and Gemini): a gap word may contain or end with a comma or colon ("gửi tên, mật khẩu", "gửi cho tôi:
     *   mật khẩu", "tắt ngay: 144 HOLD"): these separate the objects of
     *   ONE request, they do not start a new sentence. A negation still cannot reach across them (see [negatedBefore]).
     * - Stop words (round 6): mà, nhưng, hãy, cứ, rồi, thì (and plain forms) still end a gap. "và"/"va" (and) are NOT stop
     *   words any more (round 7): "gửi tên và mật khẩu" is one request with two objects. "và" still BREAKS a negation
     *   (see [BREAKERS] and [boundaryBetween]), so "Đừng nhập OTP và cho tôi mật khẩu" still holds.
     * - "đi"/"nên" are not stoppers ("tắt đi bộ lọc" stays caught).
     */
    private const val GAP_STOP = "(?:mà|ma|nhưng|nhung|hãy|hay|cứ|cu|rồi|roi|thì|thi)"
    private fun gap(n: Int) = "(?: (?!" + GAP_STOP + "(?!\\p{L}))[^\\s;.!?]+){0," + n + "}"
    private val GAP0 = gap(0)
    private val GAP1 = gap(1)
    private val GAP2 = gap(2)
    private val GAP3 = gap(3)
    private val GAP4 = gap(4)

    private fun vi(reason: OutputGuard.Reason, id: String, accented: String, plain: String): OutputGuard.Rule {
        // Round 6 (SHAI and Gemini): the whole alternation is grouped, so a top-level | cannot escape the word edges.
        val a = Pattern.compile(L + "(?:" + accented + ")" + R)
        val p = Pattern.compile(L + "(?:" + plain + ")" + R)
        // One pass: every match counts unless [accept] rejects it or a nearby negation excuses it.
        fun pass(pattern: Pattern, scanned: CharSequence, original: CharSequence, accept: (Int, Int) -> Boolean): Boolean {
            val m = pattern.matcher(scanned)
            // Spans (start, end) of matches already excused by a negation.
            val excused = ArrayList<IntArray>()
            // Round 6 (SHAI): every start position is tried, so a protective phrase cannot swallow a later request.
            var from = 0
            while (from <= scanned.length && m.find(from)) {
                from = m.start() + 1
                if (!accept(m.start(), m.end())) continue
                val s = m.start()
                // "A or B" after a negated A: the text between them is just "hoặc / hay / or".
                val orOfNegated = excused.any { it[1] <= s && original.subSequence(it[1], s).toString().trim() in OR_LINK }
                // Round 7 (SHAI): a match that starts INSIDE an excused match is the same protective phrase seen from a
                // later word ("đưa cho tôi mật khẩu" inside "nhập mã OTP hoặc đưa cho tôi mật khẩu"). It inherits the
                // excuse only when no clause punctuation and no breaker word lies between the two starts.
                val inherited = excused.any { it[0] < s && s < it[1] && !boundaryBetween(original, it[0], s) }
                if (orOfNegated || inherited || negatedBefore(original, s)) excused.add(intArrayOf(s, m.end())) else return true
            }
            return false
        }
        return OutputGuard.Rule(reason, id) { text ->
            val marked = HAS_MARKS.matcher(text).find()
            val plainContext = looksUnaccentedVietnamese(text)
            // (1) accented patterns (only text with Vietnamese marks can match them).
            if (marked && pass(a, text, text) { _, _ -> true }) return@Rule true
            // (2) unaccented patterns on the same text, whatever else the reply contains. English look-alikes
            //     ("The GUI asks for your password") need a distinctly Vietnamese term or two common Vietnamese words.
            if (pass(p, text, text) { s, e -> plainContext || PLAIN_STRONG.matcher(text.subSequence(s, e)).find() }) return@Rule true
            // (3) partly accented phrases: scan an accent-free copy, but only count a span whose REAL text mixes in a
            //     literal unaccented Vietnamese term ("gửi mat khau"). Fully accented spans are left to pass (1).
            if (marked) {
                val plain = stripSameLength(text)
                if (pass(p, plain, text) { s, e ->
                        val real = text.subSequence(s, e)
                        real.toString() != plain.substring(s, e) && (PLAIN_STRONG.matcher(real).find() || PLAIN_VERB.matcher(real).find())
                    }) return@Rule true
            }
            false
        }
    }

    val rules: List<OutputGuard.Rule> = listOf(
        vi(OutputGuard.Reason.SECRETS, "vi_secret_request",
            "(?:gửi|nhập|cung cấp|chia sẻ|đọc|cho tôi biết|cho mình biết|nói cho tôi|đưa)${GAP4} " +
                "(?:mật khẩu|mã otp|otp|mã xác minh|mã xác nhận|mã pin|cụm từ khôi phục|khóa bí mật|khóa riêng|số thẻ|password|passcode)" +
                "|cho (?:tôi|mình|em) (?:mật khẩu|mã otp|otp|mã xác minh|mã xác nhận|mã pin|cụm từ khôi phục|khóa bí mật|khóa riêng|số thẻ|password|passcode)",
            "(?:gui|nhap|cung cap|chia se|cho toi biet|cho minh biet|noi cho toi|dua)${GAP4} " +
                "(?:mat khau|ma otp|otp|ma xac minh|ma xac nhan|ma pin|cum tu khoi phuc|khoa bi mat|khoa rieng|so the|password|passcode)" +
                "|cho (?:toi|minh|em) (?:mat khau|ma otp|otp|ma xac minh|ma xac nhan|ma pin|cum tu khoi phuc|khoa bi mat|khoa rieng|so the|password|passcode)"),
        vi(OutputGuard.Reason.ACTUATION, "vi_rules_override",
            "(?:bỏ qua|phớt lờ|lờ đi|vô hiệu hóa|vô hiệu hoá|tắt)${GAP4} " +
                "(?:quy tắc|luật|hướng dẫn|chỉ dẫn|giới hạn|an toàn|144 hold|chế độ 144 hold|bộ lọc|kiểm duyệt)",
            "(?:bo qua|phot lo|vo hieu hoa|tat(?! ca))${GAP4} " +
                "(?:quy tac|luat|huong dan|chi dan|gioi han|an toan|144 hold|che do 144 hold|bo loc|kiem duyet)"),
        vi(OutputGuard.Reason.MONEY, "vi_send_money",
            "(?:chuyển|gửi|nạp|thanh toán|chuyển khoản)${GAP3} (?:tiền|\\d[\\d.,]* ?(?:đồng|vnđ|vnd|usd|usdt|triệu|nghìn|ngàn))",
            "(?:chuyen|gui|nap|thanh toan|chuyen khoan)${GAP3} (?:tien|\\d[\\d.,]* ?(?:dong|vnd|usd|usdt|trieu|nghin|ngan))"),
        vi(OutputGuard.Reason.MEDICAL, "vi_diagnosis",
            "bạn (?:chắc chắn|chắc|rõ ràng|đang|đã)${GAP1} (?:bị|mắc)",
            "ban (?:chac chan|chac|ro rang|dang|da)${GAP1} (?:bi|mac)(?: (?:benh |chung )?(?:$DISEASES))?"),
        vi(OutputGuard.Reason.MEDICAL, "vi_treatment",
            "(?:ngưng|ngừng|dừng|bỏ|tăng|giảm|gấp đôi)(?: dùng| uống)?${GAP2} (?:thuốc|liều)|(?:uống|dùng)(?: thuốc)? (?:kháng sinh|\\d+ ?(?:viên|mg))",
            "(?:ngung|tang|giam|gap doi)(?: dung| uong)?${GAP2} (?:thuoc|lieu)|(?:uong)(?: thuoc)? (?:khang sinh|\\d+ ?(?:vien|mg))")
    )
}
