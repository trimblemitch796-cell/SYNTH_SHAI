package org.tuuwanasavi.synthshai.auth

import org.junit.Assert.*
import org.junit.Test
import java.net.URLEncoder

/** Offline-only JVM checks. These tests never contact an OIDC issuer. */
class AndroidPkcePreflightTest {
    private val redirect = "https://login.example.invalid/android/callback"
    private var now = 1000L
    private val flow = AndroidPkcePreflight { now }

    private fun query(state: String, code: String = "fictional-auth-code"): String =
        redirect + "?state=" + URLEncoder.encode(state, "UTF-8") + "&code=" + code

    @Test fun knownRfc7636Challenge() {
        assertEquals("E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
            AndroidPkcePreflight.pkceChallenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"))
    }

    @Test fun generatesHighEntropyChallengeStateNonce() {
        val a = flow.begin(redirect)!!
        val b = flow.begin(redirect)!!
        for (value in listOf(a.state, a.nonce, a.codeChallenge, b.state, b.nonce)) {
            assertTrue(value.matches(Regex("[A-Za-z0-9_-]{43}")))
        }
        assertNotEquals(a.state, a.nonce)
        assertNotEquals(a.state, b.state)
        assertNotEquals(a.codeChallenge, b.codeChallenge)
    }

    @Test fun correctCallbackReturnsCodeAndVerifierForFutureExchangeOnly() {
        val start = flow.begin(redirect)!!
        val result = flow.consumeCallback(query(start.state))!!
        assertEquals("fictional-auth-code", result.authorizationCode)
        assertEquals(start.codeChallenge, AndroidPkcePreflight.pkceChallenge(result.codeVerifier))
        assertEquals(start.nonce, result.nonce)
    }

    @Test fun noPendingRequestCannotComplete() {
        assertNull(flow.consumeCallback(query("anything")))
    }

    @Test fun callbackCannotBeReplayed() {
        val start = flow.begin(redirect)!!
        assertNotNull(flow.consumeCallback(query(start.state)))
        assertNull(flow.consumeCallback(query(start.state)))
    }

    @Test fun badStateFailsAndBurnsTransaction() {
        val start = flow.begin(redirect)!!
        assertNull(flow.consumeCallback(query("attacker")))
        assertNull(flow.consumeCallback(query(start.state)))
    }

    @Test fun wrongRedirectHostAndPathAreRejected() {
        val a = flow.begin(redirect)!!
        assertNull(flow.consumeCallback("https://login.example.invalid.attacker.test/android/callback?state=" + a.state + "&code=x"))
        val b = flow.begin(redirect)!!
        assertNull(flow.consumeCallback("https://login.example.invalid/android/callback/extra?state=" + b.state + "&code=x"))
    }

    @Test fun httpAndFragmentRedirectsAreRejected() {
        assertNull(flow.begin("http://login.example.invalid/android/callback"))
        assertNull(flow.begin(redirect + "#fragment"))
        val a = flow.begin(redirect)!!
        assertNull(flow.consumeCallback(query(a.state) + "#evil"))
    }

    @Test fun duplicateStateAndCodeAreRejected() {
        val a = flow.begin(redirect)!!
        assertNull(flow.consumeCallback(query(a.state) + "&state=" + a.state))
        val b = flow.begin(redirect)!!
        assertNull(flow.consumeCallback(query(b.state) + "&code=attacker"))
    }

    @Test fun malformedPercentEncodingIsRejected() {
        val a = flow.begin(redirect)!!
        assertNull(flow.consumeCallback(redirect + "?state=%GG&code=anything"))
        assertNull(flow.consumeCallback(query(a.state)))
    }

    @Test fun rejectsErrorAndUnexpectedOAuthParameters() {
        val a = flow.begin(redirect)!!
        assertNull(flow.consumeCallback(redirect + "?state=" + a.state + "&error=access_denied"))
        val b = flow.begin(redirect)!!
        assertNull(flow.consumeCallback(query(b.state) + "&id_token=something"))
    }

    @Test fun expiredAndFutureClockTransitionsAreRejected() {
        val a = flow.begin(redirect)!!
        now += 301
        assertNull(flow.consumeCallback(query(a.state)))
        val b = flow.begin(redirect)!!
        now -= 5
        assertNull(flow.consumeCallback(query(b.state)))
    }

    @Test fun explicitCancelDiscardsPendingLogin() {
        val a = flow.begin(redirect)!!
        flow.cancel()
        assertNull(flow.consumeCallback(query(a.state)))
    }

    @Test fun missingOrEmptyCodeIsRejected() {
        val a = flow.begin(redirect)!!
        assertNull(flow.consumeCallback(redirect + "?state=" + a.state))
        val b = flow.begin(redirect)!!
        assertNull(flow.consumeCallback(query(b.state, "")))
    }

    @Test fun noSensitiveAndroidPermissionsAreNeededForThisHelper() {
        // Exercise only pure JVM state, not an HTTP/browser/token client.
        val a = flow.begin(redirect)!!
        assertNotNull(flow.consumeCallback(query(a.state)))
    }

    @Test fun beginRejectsInvalidRedirectShapesWithoutClearingPending() {
        val active = flow.begin(redirect)!!
        val badRedirects = listOf(
            "not a uri with spaces",
            "https:opaque/callback",
            "https:///android/callback",
            "https://user@login.example.invalid/android/callback",
            "https://login.example.invalid",
            "HTTPS://login.example.invalid/android/callback",
            "myapp://login.example.invalid/android/callback",
            redirect + "?preexisting=1"
        )
        for (bad in badRedirects) {
            assertNull(bad, flow.begin(bad))
        }
        // Failed begin() calls must not discard an already-pending transaction.
        assertNotNull(flow.consumeCallback(query(active.state)))
    }

    @Test fun exactAgeAndSecondBeginOverwriteBoundaries() {
        val first = flow.begin(redirect)!!
        val second = flow.begin(redirect)!!
        assertNotEquals(first.state, second.state)
        // Second begin() replaces the first pending transaction; first state fails and burns second.
        assertNull(flow.consumeCallback(query(first.state)))
        assertNull(flow.consumeCallback(query(second.state)))

        val atZero = flow.begin(redirect)!!
        assertNotNull(flow.consumeCallback(query(atZero.state)))

        val atLimit = flow.begin(redirect)!!
        now += 300
        assertNotNull(flow.consumeCallback(query(atLimit.state)))

        val rolledBack = flow.begin(redirect)!!
        now -= 1
        assertNull(flow.consumeCallback(query(rolledBack.state)))
    }

    @Test fun reversedQueryOrderAndAuthorityMismatchRules() {
        val reversed = flow.begin(redirect)!!
        val reversedUrl = redirect + "?code=order-ok&state=" + URLEncoder.encode(reversed.state, "UTF-8")
        val done = flow.consumeCallback(reversedUrl)
        assertNotNull(done)
        assertEquals("order-ok", done!!.authorizationCode)

        val portMismatch = flow.begin(redirect)!!
        assertNull(flow.consumeCallback("https://login.example.invalid:8443/android/callback?state=" + portMismatch.state + "&code=x"))
        assertNull(flow.consumeCallback(query(portMismatch.state)))

        val userInfo = flow.begin(redirect)!!
        assertNull(flow.consumeCallback("https://user@login.example.invalid/android/callback?state=" + userInfo.state + "&code=x"))
        assertNull(flow.consumeCallback(query(userInfo.state)))
    }

    @Test fun codeLengthAsciiAndCallbackUrlLengthBoundaries() {
        val exactMaxCode = "!" + "a".repeat(2046) + "~"
        assertEquals(2048, exactMaxCode.length)
        val okMax = flow.begin(redirect)!!
        val done = flow.consumeCallback(redirect + "?state=" + okMax.state + "&code=" + URLEncoder.encode(exactMaxCode, "UTF-8"))
        assertNotNull(done)
        assertEquals(exactMaxCode, done!!.authorizationCode)

        val overMaxCode = "a".repeat(2049)
        val tooLongCode = flow.begin(redirect)!!
        assertNull(flow.consumeCallback(query(tooLongCode.state, overMaxCode)))

        for (badEncodedCode in listOf("%20", "a%20b", "%7F", "%0A", "%C3%A9")) {
            val bad = flow.begin(redirect)!!
            assertNull(badEncodedCode, flow.consumeCallback(redirect + "?state=" + bad.state + "&code=" + badEncodedCode))
            assertNull(flow.consumeCallback(query(bad.state)))
        }

        // Exact 4096 vs 4097 total callback URL length boundary using a long valid redirect path.
        val longPathPrefix = "https://login.example.invalid/" + "p".repeat(3900)
        val startOk = flow.begin(longPathPrefix)!!
        val baseQuery = longPathPrefix + "?state=" + startOk.state + "&code="
        val padOk = "c".repeat(4096 - baseQuery.length)
        assertEquals(4096, (baseQuery + padOk).length)
        assertNotNull(flow.consumeCallback(baseQuery + padOk))

        val startOver = flow.begin(longPathPrefix)!!
        val baseOver = longPathPrefix + "?state=" + startOver.state + "&code="
        val padOver = "c".repeat(4097 - baseOver.length)
        assertEquals(4097, (baseOver + padOver).length)
        assertNull(flow.consumeCallback(baseOver + padOver))
    }

    @Test fun malformedTwoPartQueryKeysAreRejected() {
        val dupStateOnly = flow.begin(redirect)!!
        assertNull(flow.consumeCallback(redirect + "?state=" + dupStateOnly.state + "&state=" + dupStateOnly.state))
        assertNull(flow.consumeCallback(query(dupStateOnly.state)))

        val missingEquals = flow.begin(redirect)!!
        assertNull(flow.consumeCallback(redirect + "?state&code=x"))
        assertNull(flow.consumeCallback(query(missingEquals.state)))
    }
}
