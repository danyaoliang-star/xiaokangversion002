package cn.jiahe.health

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.*
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener
import java.io.IOException
import java.net.URI
import java.util.concurrent.TimeUnit

class ApiError(val status: Int, message: String) : IOException(message)

object ServerAddress {
    fun parse(text: String, allowHttp: Boolean): String {
        val uri = try { URI(text.trim()) } catch (_: Exception) { throw IllegalArgumentException("服务地址格式不正确") }
        val host = uri.host?.lowercase() ?: throw IllegalArgumentException("请输入服务根地址")
        require(uri.rawUserInfo == null && uri.rawQuery == null && uri.rawFragment == null && uri.rawPath in listOf("", "/") && uri.port in -1..65535 && uri.port != 0) { "请使用不含账号、路径或参数的服务根地址" }
        val parts = host.split('.').mapNotNull { it.toIntOrNull()?.takeIf { n -> n in 0..255 } }
        val local = host == "localhost" || host.endsWith(".local") || (parts.size == 4 &&
            (parts[0] == 10 || parts[0] == 127 || (parts[0] == 192 && parts[1] == 168) || (parts[0] == 172 && parts[1] in 16..31)))
        require(uri.scheme == "https" || (allowHttp && uri.scheme == "http" && local)) { "正式版需 HTTPS；调试版也可使用局域网 HTTP 地址" }
        return text.trim().trimEnd('/')
    }
}

/** Each login owns an isolated, memory-only cookie jar. Never open API URLs in a browser. */
class ApiClient(val server: String) {
    private val origin = server.toHttpUrl()
    private val cookies = mutableListOf<Cookie>()
    private val client = OkHttpClient.Builder().connectTimeout(20, TimeUnit.SECONDS)
        .readTimeout(120, TimeUnit.SECONDS).followRedirects(false).followSslRedirects(false)
        .cookieJar(object : CookieJar {
            override fun saveFromResponse(url: HttpUrl, incoming: List<Cookie>) = synchronized(cookies) {
                incoming.forEach { item -> cookies.removeAll { it.name == item.name && it.domain == item.domain && it.path == item.path }; cookies.add(item) }
            }
            override fun loadForRequest(url: HttpUrl) = synchronized(cookies) {
                cookies.filter { it.matches(url) && it.expiresAt > System.currentTimeMillis() }
            }
        }).build()
    @Volatile private var valid = true
    fun close() { valid = false; client.dispatcher.cancelAll(); synchronized(cookies) { cookies.clear() }; client.connectionPool.evictAll() }
    private fun url(path: String): HttpUrl {
        require(path.startsWith('/') && !path.startsWith("//"))
        val url = (server + "/api/v1" + path).toHttpUrl()
        require(url.host == origin.host && url.port == origin.port && url.scheme == origin.scheme)
        return url
    }
    private suspend fun execute(request: Request, limit: Int = 30 * 1024 * 1024): ByteArray = withContext(Dispatchers.IO) {
        check(valid) { "会话已结束" }
        client.newCall(request).execute().use { response ->
            check(valid) { "会话已结束" }
            if (!response.isSuccessful) {
                val detail = response.body?.charStream()?.use { reader -> val chars = CharArray(8192); val n = reader.read(chars); if (n < 0) "" else String(chars, 0, n) }
                val message = runCatching { JSONObject(detail.orEmpty()).optString("detail") }.getOrNull()
                throw ApiError(response.code, if (response.code == 401) "登录已过期，请重新登录" else message?.takeIf { it.isNotBlank() } ?: "请求失败（${response.code}），请重试")
            }
            val body = response.body ?: throw IOException("服务器未返回内容")
            body.byteStream().use { input ->
                val output = java.io.ByteArrayOutputStream()
                val buffer = ByteArray(8192)
                while (true) { val size = input.read(buffer); if (size < 0) break; require(output.size() + size <= limit) { "文件过大" }; output.write(buffer, 0, size) }
                output.toByteArray()
            }
        }
    }
    suspend fun request(path: String, method: String = "GET", body: JSONObject? = null): Any {
        val bytes = execute(Request.Builder().url(url(path)).header("Cache-Control", "no-store")
            .method(method, if (method in listOf("GET", "HEAD")) null else (body?.toString() ?: "{}").toRequestBody("application/json; charset=utf-8".toMediaType())).build())
        return if (bytes.isEmpty()) JSONObject() else JSONTokener(bytes.toString(Charsets.UTF_8)).nextValue()
    }
    suspend fun bytes(path: String): ByteArray = execute(Request.Builder().url(url(path)).build())
    suspend fun upload(memberId: Int, data: ByteArray, filename: String, mime: String): JSONObject {
        require(data.size <= 10 * 1024 * 1024) { "每份报告最多 10 MB" }
        require(mime in listOf("image/jpeg", "image/png", "application/pdf")) { "请选择 JPG、PNG 或 PDF" }
        val form = MultipartBody.Builder().setType(MultipartBody.FORM).addFormDataPart("file",
            filename.replace(Regex("[\\r\\n\"]"), "_"), data.toRequestBody(mime.toMediaType())).build()
        return JSONObject(execute(Request.Builder().url(url("/members/$memberId/reports")).post(form).build()).toString(Charsets.UTF_8))
    }
}

fun obj(vararg values: Pair<String, Any?>) = JSONObject().apply { values.forEach { (key, value) -> put(key, value ?: JSONObject.NULL) } }
fun JSONObject.s(key: String) = if (isNull(key)) "" else optString(key)
fun JSONObject.i(key: String) = optInt(key)
fun JSONObject.a(key: String) = optJSONArray(key)?.objects().orEmpty()
fun JSONObject.o(key: String) = optJSONObject(key) ?: JSONObject()
fun JSONArray.objects(): List<JSONObject> = (0 until length()).mapNotNull { optJSONObject(it) }
fun Any.rows(): List<JSONObject> = (this as? JSONArray)?.objects().orEmpty()
fun JSONObject.hasScope(scope: String): Boolean = optJSONArray("scopes")?.let { a -> (0 until a.length()).any { a.optString(it) == scope } } == true
fun query(value: String): String = java.net.URLEncoder.encode(value, "UTF-8")
