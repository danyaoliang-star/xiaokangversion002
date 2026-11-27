package cn.jiahe.health

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.os.Message
import android.util.Base64
import android.webkit.*
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.FileProvider
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.PermissionController
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject
import java.io.File
import java.util.UUID
import java.util.concurrent.TimeUnit

private const val EMULATOR_SERVER = "http://10.0.2.2:8000"

/** One UI source: the same Vue application served by FastAPI to desktop browsers. */
@SuppressLint("SetJavaScriptEnabled")
@Composable fun WebApp(store: HealthStore = viewModel()) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var address by remember { mutableStateOf(store.server) }
    var server by remember { mutableStateOf(runCatching { ServerAddress.parse(address, BuildConfig.DEBUG) }.getOrDefault("")) }
    var settings by remember { mutableStateOf(server.isBlank()) }
    var failure by remember { mutableStateOf("") }
    var checking by remember { mutableStateOf(false) }
    var web by remember { mutableStateOf<WebView?>(null) }
    var fileCallback by remember { mutableStateOf<ValueCallback<Array<Uri>>?>(null) }
    var cameraUri by remember { mutableStateOf<Uri?>(null) }
    var pdf by remember { mutableStateOf<ByteArray?>(null) }
    var preview by remember { mutableStateOf<String?>(null) }
    var pendingHealth by remember { mutableStateOf<Pair<String, Set<String>>?>(null) }
    val http = remember { OkHttpClient.Builder().followRedirects(false).build() }
    val probe = remember { http.newBuilder().callTimeout(4, TimeUnit.SECONDS).build() }
    fun connect(value: String) {
        try {
            val target = ServerAddress.parse(value, BuildConfig.DEBUG)
            context.getSharedPreferences("jiahe", 0).edit().putString("server", target).apply()
            address = target
            settings = false
            failure = ""
            if (target == server) web?.reload() else server = target
        } catch (e: IllegalArgumentException) {
            failure = e.message.orEmpty()
        }
    }
    fun checkConnection() {
        if (checking || server.isBlank()) return
        val target = server
        checking = true
        scope.launch {
            try {
                val webReady = withContext(Dispatchers.IO) {
                    probe.newCall(Request.Builder().url("$target/api/v1/health").build()).execute().use { response ->
                        check(response.isSuccessful)
                        val result = JSONObject(response.body?.string().orEmpty())
                        check(result.optString("service") == "jiahe" && result.optBoolean("ready"))
                        result.optBoolean("web")
                    }
                }
                if (server == target) {
                    failure = if (webReady) "" else "后端已连通，请先构建网页。"
                    if (webReady) web?.reload()
                }
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (_: Exception) {
                if (server == target) failure = "未能连接家和服务，请核对地址和端口。"
            } finally {
                checking = false
            }
        }
    }
    suspend fun download(url: String): ByteArray = withContext(Dispatchers.IO) {
        require(sameOrigin(server, url)) { "原件必须来自当前家和服务" }
        http.newCall(Request.Builder().url(url).header("Cookie", CookieManager.getInstance().getCookie(server).orEmpty()).build()).execute().use { response ->
            require(response.isSuccessful) { "无法读取文件，请重新登录后重试（${response.code}）" }
            response.body!!.byteStream().use { stream -> val out = java.io.ByteArrayOutputStream(); val buffer = ByteArray(8192); while (true) { val n = stream.read(buffer); if (n < 0) break; require(out.size() + n <= 30 * 1024 * 1024) { "文件超过 30 MB" }; out.write(buffer, 0, n) }; out.toByteArray() }
        }
    }
    fun healthReply(id: String, result: JSONObject) {
        web?.evaluateJavascript("window.dispatchEvent(new CustomEvent('jiahe-health',{detail:{id:${JSONObject.quote(id)},result:$result}}))", null)
    }
    val permission = rememberLauncherForActivityResult(PermissionController.createRequestPermissionResultContract()) { granted ->
        pendingHealth?.let { (id, selected) ->
            val permissions = HealthConnectService(context).permissions
            val allowed = selected.filter { permissions[it] in granted }
            healthReply(id, obj("granted_scopes" to org.json.JSONArray(allowed), "records" to org.json.JSONArray()))
        }
        pendingHealth = null
    }
    val save = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/pdf")) { uri ->
        val data = pdf
        if (uri != null && data != null) scope.launch { try { withContext(Dispatchers.IO) { context.contentResolver.openOutputStream(uri)?.use { it.write(data) } ?: error("无法保存 PDF") } } catch (e: Exception) { failure = e.message.orEmpty() } }
        pdf = null
    }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val uris = if (result.resultCode == Activity.RESULT_OK) WebChromeClient.FileChooserParams.parseResult(result.resultCode, result.data) ?: cameraUri?.let { arrayOf(it) } else null
        fileCallback?.onReceiveValue(uris); fileCallback = null; cameraUri = null
    }
    BackHandler(enabled = !settings) {
        val view = web
        if (view == null) settings = true
        else view.evaluateJavascript(
            """(() => {
                if (typeof window.jiaheHandleBack === 'function') return window.jiaheHandleBack();
                const sheet = document.querySelector('dialog[data-plan-sheet][open]');
                if (!sheet) return false;
                sheet.dispatchEvent(new Event('cancel', {cancelable: true}));
                return true;
            })()"""
        ) { handled ->
            if (handled != "true") {
                if (view.canGoBack()) view.goBack() else (context as? Activity)?.finish()
            }
        }
    }
    Column(Modifier.fillMaxSize().safeDrawingPadding().imePadding()) {
        if (failure.isNotBlank()) CardBox {
            Text(failure)
            if (server.isNotBlank()) Text("当前地址 $server")
            TextButton(onClick = { failure = ""; web?.reload() }) { Text("重试") }
            TextButton(enabled = !checking && server.isNotBlank(), onClick = ::checkConnection) {
                Text(if (checking) "正在检查…" else "检查连接")
            }
            TextButton(onClick = { settings = true }) { Text("服务器设置") }
            if (BuildConfig.DEBUG && server != EMULATOR_SERVER) {
                TextButton(onClick = { connect(EMULATOR_SERVER) }) { Text("恢复模拟器默认地址") }
            }
        }
        if (server.isNotBlank()) key(server) {
            AndroidView(modifier = Modifier.weight(1f).fillMaxWidth(), factory = { ctx ->
                WebView(ctx).apply {
                    if (BuildConfig.DEBUG) WebView.setWebContentsDebuggingEnabled(true)
                    web = this
                    this.settings.javaScriptEnabled = true
                    this.settings.domStorageEnabled = true
                    this.settings.allowFileAccess = false
                    this.settings.allowContentAccess = true
                    this.settings.setSupportMultipleWindows(true)
                    this.settings.mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                    this.settings.userAgentString += " JiaheAndroid/0.3"
                    CookieManager.getInstance().setAcceptThirdPartyCookies(this, false)
                    addJavascriptInterface(object {
                        @JavascriptInterface fun openServerSettings() {
                            scope.launch { settings = true }
                        }
                        @JavascriptInterface fun savePdf(base64: String, name: String) {
                            if (base64.length > 42 * 1024 * 1024) return
                            scope.launch { try { val data = Base64.decode(base64, Base64.DEFAULT); require(data.take(4).toByteArray().toString(Charsets.US_ASCII) == "%PDF"); pdf = data; save.launch(name.replace(Regex("[\\\\/:*?\"<>|]"), "_").take(150)) } catch (e: Exception) { failure = "无法保存 PDF：${e.message}" } }
                        }
                        @JavascriptInterface fun health(action: String, scopes: String, id: String) {
                            scope.launch {
                                try {
                                    val available = HealthConnectClient.getSdkStatus(ctx) == HealthConnectClient.SDK_AVAILABLE
                                    if (action == "availability") {
                                        if (!available) {
                                            healthReply(id, obj("available" to false))
                                            return@launch
                                        }
                                        val source = HealthConnectService(ctx)
                                        val granted = source.client.permissionController.getGrantedPermissions()
                                        val allowed = source.permissions.filterValues { it in granted }.keys
                                        healthReply(id, obj("available" to true, "granted_scopes" to org.json.JSONArray(allowed.toList())))
                                        return@launch
                                    }
                                    require(available) { "此设备未提供 Health Connect，可继续使用手动录入和报告功能" }
                                    val service = HealthConnectService(ctx)
                                    val array = org.json.JSONArray(scopes)
                                    val selected = (0 until array.length()).map { array.getString(it) }.toSet()
                                    require(selected.isNotEmpty() && selected.all { it in healthNames })
                                    if (action == "authorize") { check(pendingHealth == null); pendingHealth = id to selected; permission.launch(selected.mapNotNull { service.permissions[it] }.toSet()) }
                                    else if (action == "read") healthReply(id, service.snapshot(selected, ""))
                                } catch (e: Exception) { healthReply(id, obj("error" to e.message)) }
                            }
                        }
                    }, "JiaheAndroid")
                    fun navigate(url: String): Boolean {
                        if (sameOrigin(server, url)) {
                            if (Regex("/api/v1/members/\\d+/reports/\\d+/file(?:\\?.*)?$").containsMatchIn(url)) { preview = url; return true }
                            return false
                        }
                        if (url.startsWith("https://")) runCatching { ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
                        return true
                    }
                    webViewClient = object : WebViewClient() {
                        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = navigate(request.url.toString())
                        override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? {
                            // Never expose the native bridge to third-party frames/scripts.
                            val url = request.url.toString()
                            return if (url.startsWith("http") && !sameOrigin(server, url)) WebResourceResponse("text/plain", "UTF-8", java.io.ByteArrayInputStream(ByteArray(0))) else null
                        }
                        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) { if (request.isForMainFrame) failure = "无法连接家和服务，请确认电脑后端已启动。" }
                    }
                    webChromeClient = object : WebChromeClient() {
                        override fun onConsoleMessage(message: ConsoleMessage): Boolean {
                            if (BuildConfig.DEBUG && message.messageLevel() == ConsoleMessage.MessageLevel.ERROR) {
                                android.util.Log.w("JiaheWebView", message.message().take(180))
                            }
                            return super.onConsoleMessage(message)
                        }
                        override fun onShowFileChooser(view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
                            fileCallback?.onReceiveValue(null); fileCallback = callback
                            try {
                                val content = params.createIntent().addCategory(Intent.CATEGORY_OPENABLE)
                                val camera = Intent(android.provider.MediaStore.ACTION_IMAGE_CAPTURE)
                                val file = File(ctx.cacheDir, "camera").apply { mkdirs() }.resolve("${UUID.randomUUID()}.jpg")
                                cameraUri = FileProvider.getUriForFile(ctx, ctx.packageName + ".files", file)
                                camera.putExtra(android.provider.MediaStore.EXTRA_OUTPUT, cameraUri).addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_READ_URI_PERMISSION)
                                picker.launch(Intent.createChooser(content, "选择报告或拍照").putExtra(Intent.EXTRA_INITIAL_INTENTS, arrayOf(camera)))
                            } catch (e: Exception) { callback.onReceiveValue(null); fileCallback = null; failure = "无法打开文件选择器" }
                            return true
                        }
                        override fun onCreateWindow(view: WebView, dialog: Boolean, userGesture: Boolean, result: Message): Boolean {
                            val child = WebView(ctx)
                            child.webViewClient = object : WebViewClient() { override fun shouldOverrideUrlLoading(v: WebView, request: WebResourceRequest): Boolean { navigate(request.url.toString()); child.destroy(); return true } }
                            (result.obj as WebView.WebViewTransport).webView = child; result.sendToTarget(); return true
                        }
                    }
                    // Always revalidate the HTML entry on launch; hashed JS/CSS remain cacheable.
                    loadUrl(server + "/?appLaunch=" + System.currentTimeMillis())
                }
            }, onRelease = { it.removeJavascriptInterface("JiaheAndroid"); it.destroy(); web = null })
        }
    }
    if (settings) AlertDialog(
        onDismissRequest = { if (server.isNotBlank()) settings = false },
        title = { Text("家和服务器") },
        text = {
            Column {
                Input("服务根地址", address) { address = it }
                if (failure.isNotBlank()) Text(failure, color = MaterialTheme.colorScheme.error)
                if (BuildConfig.DEBUG) Hint("安卓模拟器默认地址 $EMULATOR_SERVER")
            }
        },
        confirmButton = { TextButton(onClick = { connect(address) }) { Text("打开") } },
        dismissButton = {
            if (BuildConfig.DEBUG) TextButton(onClick = { connect(EMULATOR_SERVER) }) { Text("使用默认地址") }
        },
    )
    preview?.let { url -> DocumentDialog(store, url, "", fetch = { download(url) }) { preview = null } }
}
private fun sameOrigin(base: String, target: String): Boolean = runCatching {
    val a = java.net.URI(base); val b = java.net.URI(target)
    fun port(u: java.net.URI) = if (u.port >= 0) u.port else if (u.scheme == "https") 443 else 80
    a.scheme == b.scheme && a.host == b.host && port(a) == port(b)
}.getOrDefault(false)
