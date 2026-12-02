package cn.jiahe.health

import android.app.Application
import androidx.compose.runtime.*
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.time.LocalDate
import java.time.ZoneId

fun today(): String = LocalDate.now(ZoneId.of("Asia/Shanghai")).toString()

class HealthStore(application: Application) : AndroidViewModel(application) {
    private val prefs = application.getSharedPreferences("jiahe", 0)
    var server by mutableStateOf(prefs.getString("server", "http://10.0.2.2:8000").orEmpty())
    var api: ApiClient? = null; private set
    var account by mutableStateOf<JSONObject?>(null); private set
    var members by mutableStateOf<List<JSONObject>>(emptyList()); private set
    var catalog by mutableStateOf(JSONObject()); private set
    var memberId by mutableIntStateOf(0); private set
    var epoch by mutableIntStateOf(0); private set
    var busy by mutableStateOf(false); private set
    var error by mutableStateOf<String?>(null)
    var loginChallenge by mutableStateOf<JSONObject?>(null); private set
    var challengeLoading by mutableStateOf(false); private set
    var challengeError by mutableStateOf<String?>(null); private set
    val member: JSONObject get() = members.firstOrNull { it.i("id") == memberId } ?: JSONObject()
    val base: String get() = "/members/$memberId"
    val codes: List<String> get() = catalog.keys().asSequence().sorted().toList()
    fun name(code: String): String = catalog.o(code).s("name").ifBlank { code }
    fun allows(scope: String) = member.hasScope(scope)
    fun select(id: Int) { if (id != memberId) { memberId = id; epoch++; error = null } }
    fun fail(e: Exception) { if (e is CancellationException) throw e; if (e is ApiError && e.status == 401) clear(); error = e.message ?: "操作失败，请重试" }
    suspend fun request(path: String, method: String = "GET", body: JSONObject? = null): Any {
        val token = epoch; val client = api ?: throw ApiError(401, "请登录")
        val result = client.request(path, method, body)
        if (epoch != token || api !== client) throw CancellationException("账号或成员已变化")
        return result
    }
    suspend fun refresh() {
        val token = epoch
        val people = request("/members").rows()
        if (token != epoch) return
        val changed = people.map { "${it.i("id")}:${it.optJSONArray("scopes")}" } != members.map { "${it.i("id")}:${it.optJSONArray("scopes")}" }
        members = people
        if (people.none { it.i("id") == memberId }) memberId = people.firstOrNull()?.i("id") ?: 0
        if (changed) epoch++
    }
    fun changeLoginServer(address: String) {
        server = address
        loginChallenge = null
        challengeError = null
    }
    fun loadLoginChallenge() {
        if (busy || challengeLoading) return
        val input = server
        challengeLoading = true
        loginChallenge = null
        challengeError = null
        viewModelScope.launch {
            var client: ApiClient? = null
            try {
                client = ApiClient(ServerAddress.parse(input, BuildConfig.DEBUG))
                val challenge = client.request("/login-challenges", "POST") as JSONObject
                if (server == input) loginChallenge = challenge
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (server == input) challengeError = e.message ?: "验证码加载失败，请重试"
            } finally {
                client?.close()
                challengeLoading = false
            }
        }
    }
    fun login(username: String, password: String, captchaCode: String) {
        val challenge = loginChallenge ?: return
        if (busy || challengeLoading) return
        busy = true; error = null
        loginChallenge = null
        viewModelScope.launch {
            var client: ApiClient? = null
            try {
                val address = ServerAddress.parse(server, BuildConfig.DEBUG)
                client = ApiClient(address)
                val user = client.request("/sessions", "POST", obj("username" to username, "password" to password,
                    "captcha_id" to challenge.s("id"), "captcha_code" to captchaCode)) as JSONObject
                val people = client.request("/members").rows()
                val dictionary = client.request("/catalog") as JSONObject
                api?.close(); api = client; account = user; members = people; catalog = dictionary
                memberId = (people.firstOrNull { it.s("relation") == "本人" } ?: people.firstOrNull())?.i("id") ?: 0
                epoch++; server = address; prefs.edit().putString("server", address).apply()
            } catch (e: Exception) {
                client?.close()
                if (e is ApiError && e.status == 401) error = "账号或密码错误，请核对后重试。" else fail(e)
            } finally { busy = false }
            if (account == null) loadLoginChallenge()
        }
    }
    fun logout() {
        if (busy) return
        busy = true
        viewModelScope.launch { try { request("/sessions", "DELETE"); clear() } catch (e: Exception) { fail(e) } finally { busy = false } }
    }
    private fun clear() { api?.close(); api = null; account = null; members = emptyList(); memberId = 0; catalog = JSONObject(); epoch++; getApplication<Application>().cacheDir.resolve("documents").deleteRecursively(); getApplication<Application>().cacheDir.resolve("camera").deleteRecursively() }
    override fun onCleared() { api?.close() }
}
