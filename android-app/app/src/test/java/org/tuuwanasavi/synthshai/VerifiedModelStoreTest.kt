package org.tuuwanasavi.synthshai

import java.io.File
import java.io.IOException
import java.io.InputStream
import java.nio.file.Files
import java.security.MessageDigest
import java.util.concurrent.atomic.AtomicBoolean
import org.junit.Assert.*
import org.junit.Test

class VerifiedModelStoreTest {
    private val data = "GGUF synthetic test fixture".toByteArray()
    private val hash = MessageDigest.getInstance("SHA-256").digest(data).joinToString("") { "%02x".format(it) }
    private fun scenario(test: (File) -> Unit) {
        val dir = Files.createTempDirectory("private-model-test").toFile()
        try { test(dir) } finally { dir.deleteRecursively() }
    }
    private fun store(dir: File, space: Long = 1000000L) = VerifiedModelStore(dir, data.size.toLong(), hash, 32L) { space }
    private fun fails(action: () -> Unit) {
        try { action(); fail("Expected failure") } catch (_: IllegalStateException) {} catch (_: IllegalArgumentException) {}
    }
    @Test fun verifiedCopyIsReusedWithoutSourceAccess() = scenario { dir ->
        val source = File(dir, "original.gguf").apply { writeBytes(data) }
        val result = store(dir).prepare(AtomicBoolean(false)) { source.inputStream() }
        assertArrayEquals(data, result.readBytes()); assertArrayEquals(data, source.readBytes())
        assertEquals(result, store(dir).prepare(AtomicBoolean(false)) { error("Should reuse") })
        assertFalse(dir.listFiles()!!.any { it.name.endsWith(".part") })
    }
    @Test fun corruptExistingCopyIsReplacedOnlyAfterVerification() = scenario { dir ->
        File(dir, "qwen-verified.gguf").writeBytes(ByteArray(data.size))
        val result = store(dir).prepare(AtomicBoolean(false)) { data.inputStream() }
        assertArrayEquals(data, result.readBytes())
    }
    @Test fun badHashCannotPromote() = scenario { dir ->
        fails { store(dir).prepare(AtomicBoolean(false)) { ByteArray(data.size).inputStream() } }
        assertTrue(dir.listFiles()!!.isEmpty())
    }
    @Test fun shortAndLongFilesCannotPromote() = scenario { dir ->
        for (bytes in listOf(data.copyOf(data.size - 1), data + byteArrayOf(1))) {
            fails { store(dir).prepare(AtomicBoolean(false)) { bytes.inputStream() } }
            assertTrue(dir.listFiles()!!.isEmpty())
        }
    }
    @Test fun cancelledCopyCleansPartialFile() = scenario { dir ->
        val stop = AtomicBoolean(false)
        fails { store(dir).prepare(stop) {
            object : InputStream() {
                override fun read(): Int = -1
                override fun read(b: ByteArray, off: Int, len: Int): Int { stop.set(true); b[off] = 1; return 1 }
            }
        } }
        assertTrue(dir.listFiles()!!.isEmpty())
    }
    @Test fun interruptedCopyCleansPartialAndHidesPrivatePath() = scenario { dir ->
        try {
            store(dir).prepare(AtomicBoolean(false)) { throw IOException(dir.absolutePath) }
            fail("Expected failure")
        } catch (e: IllegalStateException) { assertFalse(e.message!!.contains(dir.absolutePath)) }
        assertTrue(dir.listFiles()!!.isEmpty())
    }
    @Test fun lowSpaceDoesNotOpenSource() = scenario { dir ->
        var opened = false
        fails { store(dir, 0).prepare(AtomicBoolean(false)) { opened = true; data.inputStream() } }
        assertFalse(opened)
        assertTrue(dir.listFiles()!!.isEmpty())
    }
    @Test fun stalePartRemovedButUnrelatedFilePreserved() = scenario { dir ->
        File(dir, "model-import-old.part").writeText("unfinished")
        val other = File(dir, "unrelated").apply { writeText("keep") }
        store(dir).prepare(AtomicBoolean(false)) { data.inputStream() }
        assertTrue(other.exists()); assertFalse(File(dir, "model-import-old.part").exists())
    }
    @Test fun securityExceptionHidesPrivatePathAndCleansPartial() = scenario { dir ->
        try {
            store(dir).prepare(AtomicBoolean(false)) { throw SecurityException("denied: " + dir.absolutePath) }
            fail("Expected failure")
        } catch (e: IllegalStateException) {
            assertEquals("Model access was denied. Select the downloaded GGUF again.", e.message)
            assertFalse(e.message!!.contains(dir.absolutePath))
        }
        assertTrue(dir.listFiles()!!.isEmpty())
    }
    @Test fun preStoppedPrepareDoesNotOpenSourceOrWritePartial() = scenario { dir ->
        var opened = false
        try {
            store(dir).prepare(AtomicBoolean(true)) { opened = true; data.inputStream() }
            fail("Expected failure")
        } catch (e: IllegalStateException) {
            assertEquals("Stopped.", e.message)
        }
        assertFalse(opened)
        assertTrue(dir.listFiles()!!.isEmpty())
    }
    @Test fun stopDuringExistingCopyVerificationAbortsBeforeReuse() = scenario { dir ->
        File(dir, "qwen-verified.gguf").writeBytes(data)
        val stop = AtomicBoolean(false)
        // Verify normal reuse first, then confirm stop=true aborts cleanly.
        assertEquals(File(dir, "qwen-verified.gguf"), store(dir).prepare(stop) { error("Should reuse") })
        stop.set(true)
        var opened = false
        try {
            store(dir).prepare(stop) { opened = true; data.inputStream() }
            fail("Expected failure")
        } catch (e: IllegalStateException) {
            assertEquals("Stopped.", e.message)
        }
        assertFalse(opened)
    }
    @Test fun unrelatedPartFileIsPreservedDuringCleanup() = scenario { dir ->
        val stale = File(dir, "model-import-123.part").apply { writeText("stale") }
        val foreignPart = File(dir, "user-download.part").apply { writeText("keep-me") }
        store(dir).prepare(AtomicBoolean(false)) { data.inputStream() }
        assertFalse(stale.exists())
        assertTrue(foreignPart.exists())
        assertEquals("keep-me", foreignPart.readText())
    }
    @Test fun failedReplacementOfCorruptCopyLeavesNoPartialBehind() = scenario { dir ->
        val ready = File(dir, "qwen-verified.gguf").apply { writeBytes(ByteArray(data.size)) }
        val wrongBytes = ByteArray(data.size) { 7 }
        fails { store(dir).prepare(AtomicBoolean(false)) { wrongBytes.inputStream() } }
        assertFalse(dir.listFiles()!!.any { it.name.endsWith(".part") })
        assertArrayEquals(ByteArray(data.size), ready.readBytes())
    }

    @Test fun freeSpaceBoundaryRejectsOneByteShortAndAcceptsExactMinimum() = scenario { dir ->
        val exactMin = data.size.toLong() + 32L
        var opened = false
        try {
            store(dir, exactMin - 1L).prepare(AtomicBoolean(false)) { opened = true; data.inputStream() }
            fail("Expected failure")
        } catch (e: IllegalStateException) {
            assertEquals(
                "Not enough free storage for a private model copy. Free at least 525 MB, then try again. The original download is unchanged.",
                e.message
            )
        }
        assertFalse(opened)
        assertTrue(dir.listFiles()!!.isEmpty())

        val ready = store(dir, exactMin).prepare(AtomicBoolean(false)) { data.inputStream() }
        assertArrayEquals(data, ready.readBytes())
    }

    @Test fun missingDirectoryIsCreatedAndFileAsDirectoryFailsClosed() = scenario { dir ->
        val nested = File(dir, "nested/private-models")
        assertFalse(nested.exists())
        val ready = store(nested).prepare(AtomicBoolean(false)) { data.inputStream() }
        assertTrue(nested.isDirectory)
        assertArrayEquals(data, ready.readBytes())

        val notADir = File(dir, "regular-file").apply { writeText("occupies path") }
        var opened = false
        try {
            store(notADir).prepare(AtomicBoolean(false)) { opened = true; data.inputStream() }
            fail("Expected failure")
        } catch (e: IllegalStateException) {
            assertEquals("Cannot prepare private model storage.", e.message)
        }
        assertFalse(opened)
    }

    @Test fun zeroByteReadChunksAreSkippedWithoutCorruptingHash() = scenario { dir ->
        val ready = store(dir).prepare(AtomicBoolean(false)) {
            object : InputStream() {
                private var offset = 0
                private var step = 0
                override fun read(): Int = if (offset < data.size) data[offset++].toInt() and 0xff else -1
                override fun read(b: ByteArray, off: Int, len: Int): Int {
                    if (offset >= data.size) return -1
                    step++
                    if (step % 2 == 1) return 0
                    val take = minOf(5, data.size - offset, len)
                    System.arraycopy(data, offset, b, off, take)
                    offset += take
                    return take
                }
            }
        }
        assertArrayEquals(data, ready.readBytes())
        assertFalse(dir.listFiles()!!.any { it.name.endsWith(".part") })
    }

    @Test fun stopAfterFinalByteAbortsBeforeAtomicPromotion() = scenario { dir ->
        val stop = AtomicBoolean(false)
        try {
            store(dir).prepare(stop) {
                object : InputStream() {
                    private var sent = false
                    override fun read(): Int = -1
                    override fun read(b: ByteArray, off: Int, len: Int): Int {
                        if (!sent) {
                            sent = true
                            System.arraycopy(data, 0, b, off, data.size)
                            return data.size
                        }
                        stop.set(true)
                        return -1
                    }
                }
            }
            fail("Expected failure")
        } catch (e: IllegalStateException) {
            assertEquals("Stopped.", e.message)
        }
        assertFalse(File(dir, "qwen-verified.gguf").exists())
        assertTrue(dir.listFiles()!!.isEmpty())
    }

    @Test fun exactSizeAndHashErrorMessagesAndWrongSizeExistingCopyReplaced() = scenario { dir ->
        try {
            store(dir).prepare(AtomicBoolean(false)) { (data + byteArrayOf(1)).inputStream() }
            fail("Expected failure")
        } catch (e: IllegalArgumentException) {
            assertEquals("Model size does not match the required Qwen GGUF.", e.message)
        }
        assertTrue(dir.listFiles()!!.isEmpty())

        for (bad in listOf(data.copyOf(data.size - 1), ByteArray(data.size) { 3 })) {
            try {
                store(dir).prepare(AtomicBoolean(false)) { bad.inputStream() }
                fail("Expected failure")
            } catch (e: IllegalArgumentException) {
                assertEquals("Model verification failed. Select the official Qwen Q4_K_M GGUF.", e.message)
            }
            assertTrue(dir.listFiles()!!.isEmpty())
        }

        File(dir, "qwen-verified.gguf").writeBytes(data.copyOf(data.size - 2))
        val ready = store(dir).prepare(AtomicBoolean(false)) { data.inputStream() }
        assertArrayEquals(data, ready.readBytes())
    }
}
