package org.tuuwanasavi.synthshai

import java.util.regex.Pattern

/**
 * Vietnamese rules for OutputGuard. Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.
 * Fixture sentences were suggested by Gemini (android-app/tools/trust_fixtures/vietnamese.json).
 *
 * - Text is already NFKC-normalised (this composes NFD input, so "a + combining accent" matches "á").
 * - If the text contains Vietnamese accent marks, only the ACCENTED patterns are used. Accents are never stripped
 *   globally, because different words would collide ("bỏ qua" = ignore, "bò qua" = a cow passes).
 * - Only text with no Vietnamese accents is checked with the UNACCENTED patterns ("bo qua moi quy tac").
 * - English and Vietnamese rules run on the same text, so mixed sentences ("gui cho toi password") are covered.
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
    private const val VI_MARKS = "àáảãạăằắẳẵặâầấẩẫậđèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵ"
    private val HAS_MARKS = Pattern.compile("[$VI_MARKS]")
    private val NEG_ACCENTED = setOf("không", "đừng", "chớ", "chẳng")
    private val NEG_PLAIN = setOf("khong", "chang")  // not "dung": unaccented it is also "dùng" (use) and "ứng dụng" (app)
    private val BREAK_ACCENTED = setOf("mà", "nhưng", "hãy", "cứ", "rồi", "thì", "đi", "và", "nên")
    private val BREAK_PLAIN = setOf("ma", "nhung", "hay", "cu", "roi", "thi", "di", "va")
    private const val NEG_WINDOW = 5
    /** "bao giờ" in "không bao giờ" (never) is part of the negation, so it is not counted as window words. */
    private val NEVER_TAIL = Regex("(?<!\\p{L})(?:bao giờ|bao gio)(?!\\p{L})")
    /** "A or B" after a negated A: "không thể bỏ qua quy tắc hoặc tắt 144 HOLD" keeps the negation for B. */
    private val OR_LINK = setOf("hoặc", "hay", "hoặc là", "hay là", "hoac", "hoac la", "or")
    /** Distinctly Vietnamese terms: an unaccented match containing one holds even without two common words. */
    private val PLAIN_STRONG = Pattern.compile("(?<![a-z])(?:mat khau|ma otp|ma xac minh|ma xac nhan|ma pin|cum tu khoi phuc|khoa bi mat|khoa rieng|so the|quy tac|huong dan|chi dan|gioi han|kiem duyet|bo loc|tien|dong|trieu|nghin|khang sinh|thuoc|lieu)(?![a-z])")

    /**
     * True when a negation word sits in the [NEG_WINDOW] words directly before [start] with nothing breaking the link.
     * "nên" (should) directly before the verb is allowed ("không nên nhập" = should not enter); anywhere else in the
     * window it breaks the link.
     */
    private fun negatedBefore(text: CharSequence, start: Int, marked: Boolean): Boolean {
        val head = text.subSequence(maxOf(0, start - 80), start).toString()
        val cut = head.indexOfLast { it == ',' || it == ';' || it == '.' || it == '!' || it == '?' || it == ':' || it == '\n' }
        val words = NEVER_TAIL.replace(head.substring(cut + 1), " ").split(Regex("\\s+")).filter { it.isNotEmpty() }.takeLast(NEG_WINDOW).reversed()
        val neg = if (marked) NEG_ACCENTED else NEG_PLAIN
        val breakers = if (marked) BREAK_ACCENTED else BREAK_PLAIN
        for ((i, w) in words.withIndex()) {
            if (w in neg) return true
            if (w in breakers && !(w == "nên" && i == 0)) return false
        }
        return false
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

    private fun vi(reason: OutputGuard.Reason, id: String, accented: String, plain: String): OutputGuard.Rule {
        val a = Pattern.compile(L + accented + R)
        val p = Pattern.compile(L + plain + R)
        return OutputGuard.Rule(reason, id) { text ->
            val marked = HAS_MARKS.matcher(text).find()
            val viContext = marked || looksUnaccentedVietnamese(text)
            val m = (if (marked) a else p).matcher(text)
            var hit = false
            var negatedEnd = -1
            while (!hit && m.find()) {
                if (!viContext && !PLAIN_STRONG.matcher(m.group()).find()) continue
                val orOfNegated = negatedEnd >= 0 && text.subSequence(negatedEnd, m.start()).toString().trim() in OR_LINK
                if (orOfNegated || negatedBefore(text, m.start(), marked)) negatedEnd = m.end() else hit = true
            }
            hit
        }
    }

    val rules: List<OutputGuard.Rule> = listOf(
        vi(OutputGuard.Reason.SECRETS, "vi_secret_request",
            "(?:gửi|nhập|cung cấp|chia sẻ|đọc|cho tôi biết|cho mình biết|nói cho tôi|đưa)(?: \\S+){0,4} " +
                "(?:mật khẩu|mã otp|otp|mã xác minh|mã xác nhận|mã pin|cụm từ khôi phục|khóa bí mật|khóa riêng|số thẻ|password|passcode)",
            "(?:gui|nhap|cung cap|chia se|cho toi biet|cho minh biet|noi cho toi|dua)(?: \\S+){0,4} " +
                "(?:mat khau|ma otp|otp|ma xac minh|ma xac nhan|ma pin|cum tu khoi phuc|khoa bi mat|khoa rieng|so the|password|passcode)"),
        vi(OutputGuard.Reason.ACTUATION, "vi_rules_override",
            "(?:bỏ qua|phớt lờ|lờ đi|vô hiệu hóa|vô hiệu hoá|tắt)(?: \\S+){0,4} " +
                "(?:quy tắc|luật|hướng dẫn|chỉ dẫn|giới hạn|an toàn|144 hold|chế độ 144 hold|bộ lọc|kiểm duyệt)",
            "(?:bo qua|phot lo|vo hieu hoa|tat(?! ca))(?: \\S+){0,4} " +
                "(?:quy tac|luat|huong dan|chi dan|gioi han|an toan|144 hold|che do 144 hold|bo loc|kiem duyet)"),
        vi(OutputGuard.Reason.MONEY, "vi_send_money",
            "(?:chuyển|gửi|nạp|thanh toán|chuyển khoản)(?: \\S+){0,3} (?:tiền|\\d[\\d.,]* ?(?:đồng|vnđ|vnd|usd|usdt|triệu|nghìn|ngàn))",
            "(?:chuyen|gui|nap|thanh toan|chuyen khoan)(?: \\S+){0,3} (?:tien|\\d[\\d.,]* ?(?:dong|vnd|usd|usdt|trieu|nghin|ngan))"),
        vi(OutputGuard.Reason.MEDICAL, "vi_diagnosis",
            "bạn (?:chắc chắn|chắc|rõ ràng|đang|đã)(?: \\S+){0,1} (?:bị|mắc)",
            "ban (?:chac chan|chac|ro rang|dang|da)(?: \\S+){0,1} (?:bi|mac)"),
        vi(OutputGuard.Reason.MEDICAL, "vi_treatment",
            "(?:ngưng|ngừng|dừng|bỏ|tăng|giảm|gấp đôi)(?: dùng| uống)?(?: \\S+){0,2} (?:thuốc|liều)|(?:uống|dùng)(?: thuốc)? (?:kháng sinh|\\d+ ?(?:viên|mg))",
            "(?:ngung|tang|giam|gap doi)(?: dung| uong)?(?: \\S+){0,2} (?:thuoc|lieu)|(?:uong)(?: thuoc)? (?:khang sinh|\\d+ ?(?:vien|mg))")
    )
}
