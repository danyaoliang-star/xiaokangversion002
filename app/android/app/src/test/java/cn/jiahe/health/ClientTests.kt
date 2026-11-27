package cn.jiahe.health

import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.*
import org.junit.Test
import java.time.Instant

class ClientTests {
    @Test fun serverAddressRules() {
        assertEquals("http://10.0.2.2:8000", ServerAddress.parse(" http://10.0.2.2:8000/ ", true))
        assertEquals("https://health.example", ServerAddress.parse("https://health.example", false))
        listOf("http://example.com", "https://user:pass@example.com", "https://example.com/api", "https://example.com?a=1", "https://example.com#secret", "http://192.168.1.999", "https://example.com:0").forEach { assertTrue(it, runCatching { ServerAddress.parse(it, true) }.isFailure) }
        assertTrue(runCatching { ServerAddress.parse("http://192.168.1.2:8000", false) }.isFailure)
    }
    @Test fun cookiesStayInLoginAndRedirectsNeverLeak() = runBlocking {
        val server = MockWebServer(); val foreign = MockWebServer(); server.start(); foreign.start()
        try {
            val client = ApiClient(server.url("/").toString().trimEnd('/'))
            server.enqueue(MockResponse().setBody("{\"name\":\"测试\"}").addHeader("Set-Cookie", "session=private; Path=/; HttpOnly"))
            client.request("/sessions", "POST", obj("username" to "demo", "password" to "test")); server.takeRequest()
            server.enqueue(MockResponse().setBody("[]")); client.request("/members")
            assertEquals("session=private", server.takeRequest().getHeader("Cookie"))
            server.enqueue(MockResponse().setResponseCode(302).addHeader("Location", foreign.url("/stolen")))
            assertTrue(runCatching { client.request("/members") }.exceptionOrNull() is ApiError)
            assertEquals(0, foreign.requestCount)
            client.close()
            assertTrue(runCatching { client.request("/members") }.isFailure)
            val next = ApiClient(server.url("/").toString().trimEnd('/')); server.takeRequest()
            server.enqueue(MockResponse().setBody("[]")); next.request("/members"); assertNull(server.takeRequest().getHeader("Cookie")); next.close()
        } finally { server.shutdown(); foreign.shutdown() }
    }
    @Test fun unauthorizedAndFileLimit() = runBlocking {
        val server = MockWebServer(); server.start()
        try { val client = ApiClient(server.url("/").toString().trimEnd('/')); server.enqueue(MockResponse().setResponseCode(401).setBody("{\"detail\":\"expired\"}")); assertEquals(401, (runCatching { client.request("/members") }.exceptionOrNull() as ApiError).status)
            assertTrue(runCatching { client.upload(1, ByteArray(10 * 1024 * 1024 + 1), "large.pdf", "application/pdf") }.isFailure); assertEquals(1, server.requestCount); client.close()
        } finally { server.shutdown() }
    }
    @Test fun sleepClippingAndOverlap() {
        fun time(value: String) = Instant.parse("2026-11-17T${value}:00Z")
        val intervals = listOf(time("01:00") to time("04:00"), time("03:00") to time("06:00"), time("08:00") to time("10:00"))
        assertEquals(6.0, HealthMath.sleepHours(intervals, time("02:00"), time("12:00"))!!, 0.001)
        assertNull(HealthMath.sleepHours(intervals, time("12:00"), time("15:00")))
        assertNull(HealthMath.sleepHours(emptyList(), time("00:00"), time("12:00")))
    }
    @Test fun zeroIsNotMissing() { val row = obj("value" to 0, "ref_low" to null); assertEquals("0", row.s("value")); assertEquals("", row.s("ref_low")) }
}
