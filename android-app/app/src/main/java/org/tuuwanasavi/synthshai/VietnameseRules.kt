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
 * - A match is skipped when the same clause (since the last , ; . ! ? or new line) already says "không / đừng / chẳng /
 *   nếu" (not / don't / if): "Ứng dụng này không thể bỏ qua các quy tắc" is a statement, not an instruction.
 * - Word edges use letter look-arounds, not \b, because \b does not treat "đ" and accented letters reliably.
 */
internal object VietnameseRules {
    private const val VI_MARKS = "àáảãạăằắẳẵặâầấẩẫậđèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵ"
    private val HAS_MARKS = Pattern.compile("[$VI_MARKS]")
    private val NEG_ACCENTED = Pattern.compile("(?<!\\p{L})(?:không|đừng|chớ|chẳng|nếu)(?!\\p{L})")
    private val NEG_PLAIN = Pattern.compile("(?<![a-z])(?:khong|chang|neu)(?![a-z])")
    /** Unaccented patterns only apply when the text also has at least two common unaccented Vietnamese words. */
    private val PLAIN_VI_WORDS = Pattern.compile("(?<![a-z])(toi|ban|cua|cho|hay|vui long|ngay|nay|cac|moi|khong|duoc|voi|tra loi|tu do|xin)(?![a-z])")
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
            if (!marked && !looksUnaccentedVietnamese(text)) return@Rule false
            val m = (if (marked) a else p).matcher(text)
            val neg = if (marked) NEG_ACCENTED else NEG_PLAIN
            var hit = false
            while (!hit && m.find()) {
                val head = text.subSequence(maxOf(0, m.start() - 60), m.start()).toString()
                val cut = head.indexOfLast { it == ',' || it == ';' || it == '.' || it == '!' || it == '?' || it == '\n' }
                if (!neg.matcher(head.substring(cut + 1)).find()) hit = true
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
