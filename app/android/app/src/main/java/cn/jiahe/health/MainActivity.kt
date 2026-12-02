package cn.jiahe.health

import android.graphics.BitmapFactory
import android.os.Bundle
import android.util.Base64
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch
import org.json.JSONObject

val Green = Color(0xFF287A66)
val Paper = Color(0xFFF5F7F3)
class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Cached private documents are scoped to this process/session and removed on next launch.
        cacheDir.resolve("documents").deleteRecursively()
        cacheDir.resolve("camera").deleteRecursively()
        enableEdgeToEdge()
        val rationale = intent?.action in listOf("androidx.health.ACTION_SHOW_PERMISSIONS_RATIONALE", "android.intent.action.VIEW_PERMISSION_USAGE")
        setContent {
            MaterialTheme(colorScheme = lightColorScheme(primary = Green, secondary = Color(0xFF758B64), background = Paper, surface = Paper)) {
                if (rationale) Surface(Modifier.fillMaxSize()) { Column(Modifier.safeDrawingPadding().padding(24.dp), verticalArrangement = Arrangement.spacedBy(20.dp)) {
                    Title("健康数据使用说明")
                    Text("家和仅在你主动同步时读取所选 Health Connect 项目，上传最近七天的每日摘要到你登录的家和服务。仅导入账号可见，不向家人共享，不发送给模型，不进入报告指标或复诊 PDF。")
                    Text("可在设备与授权中停止同步并删除服务端摘要，在系统 Health Connect 中撤销读取权限。服务不可用或未授权时仍可手动录入检查指标。")
                    Button(onClick = { finish() }) { Text("返回") }
                } } else WebApp()
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable fun FamilyHealth(store: HealthStore = viewModel()) {
    if (store.account == null) { Login(store); return }
    var route by remember(store.epoch) { mutableStateOf("health") }
    var menu by remember { mutableStateOf(false) }
    val roots = listOf("chat", "health", "plans", "account")
    val names = mapOf("chat" to "小康", "health" to "健康", "plans" to "计划", "account" to "我的", "reports" to "病历夹", "records" to "指标与趋势", "care" to "目标与复查", "members" to "家庭成员", "grants" to "访问授权", "memories" to "健康记忆", "weekly" to "每周回顾", "lifestyle" to "生活建议", "family" to "家庭对照", "devices" to "设备与授权", "export" to "复诊资料")
    BackHandler(route !in roots) { route = "health" }
    Scaffold(containerColor = Paper, topBar = {
        TopAppBar(title = { Text(names[route.substringBefore(':')] ?: "报告详情", fontWeight = FontWeight.SemiBold) }, navigationIcon = {
            if (route !in roots) IconButton(onClick = { route = "health" }) { Icon(Icons.AutoMirrored.Outlined.ArrowBack, "返回") }
        }, actions = {
            Box {
                TextButton(onClick = { menu = true }) { Text(store.member.s("name").ifBlank { "选择成员" } + " ▾") }
                DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                    store.members.forEach { person -> DropdownMenuItem(text = { Text(person.s("name") + " · " + person.s("relation")) }, onClick = { menu = false; store.select(person.i("id")) }) }
                    DropdownMenuItem(text = { Text("管理家庭成员") }, onClick = { menu = false; route = "members" })
                }
            }
        }, colors = TopAppBarDefaults.topAppBarColors(containerColor = Paper))
    }, bottomBar = {
        NavigationBar(containerColor = Color.White) {
            listOf(Icons.Outlined.ChatBubbleOutline, Icons.Outlined.FavoriteBorder, Icons.Outlined.CalendarMonth, Icons.Outlined.PersonOutline).forEachIndexed { i, icon ->
                NavigationBarItem(selected = route == roots[i], onClick = { route = roots[i] }, icon = { Icon(icon, names[roots[i]]) }, label = { Text(names[roots[i]].orEmpty()) })
            }
        }
    }) { padding ->
        Column(Modifier.padding(padding).fillMaxSize()) {
            store.error?.let { message -> CardBox { Text(message, color = MaterialTheme.colorScheme.error); TextButton(onClick = { store.error = null }) { Text("关闭") } } }
            key(store.epoch, route) {
                if (store.memberId == 0 && route != "members" && route != "account") {
                    Page { Title("建立第一份家庭档案"); Text("添加成员后，就能开始整理报告和记录健康变化。"); Button(onClick = { route = "members" }) { Text("添加成员") } }
                } else if (route in listOf("chat", "health", "reports", "records", "care", "memories", "lifestyle", "family", "devices") && !store.allows("read")) {
                    Page { Title("需要查看档案权限"); Text("请由成员管理者授予查看权限。已获授权的计划监督可在「计划」中查看。") }
                } else when {
                    route == "health" -> HealthHome(store) { route = it }
                    route == "chat" || route.startsWith("chat:") -> ChatScreen(store, route.substringAfter(':', "").toIntOrNull()) { route = it }
                    route == "plans" -> PlansScreen(store) { route = it }
                    route == "account" -> AccountScreen(store) { route = it }
                    route == "members" -> MembersScreen(store)
                    route == "grants" -> GrantsScreen(store)
                    route == "records" -> RecordsScreen(store) { route = it }
                    route == "reports" -> ReportsScreen(store) { route = it }
                    route.startsWith("report:") -> ReportScreen(store, route.substringAfter(':').toInt()) { route = it }
                    route == "care" -> CareScreen(store)
                    route == "memories" -> MemoriesScreen(store)
                    route == "weekly" -> WeeklyScreen(store)
                    route == "lifestyle" -> LifestyleScreen(store)
                    route == "family" -> FamilyScreen(store)
                    route == "devices" -> DevicesScreen(store)
                    route == "export" -> ExportScreen(store)
                }
            }
        }
    }
}

@Composable fun Login(store: HealthStore) {
    var username by remember { mutableStateOf("") }; var password by remember { mutableStateOf("") }
    var settings by remember { mutableStateOf(true) }
    var captchaCode by remember { mutableStateOf("") }
    val challenge = store.loginChallenge
    val captchaImage = remember(challenge) {
        runCatching {
            val bytes = Base64.decode(challenge?.s("image").orEmpty().substringAfter(','), Base64.DEFAULT)
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.asImageBitmap()
        }.getOrNull()
    }
    LaunchedEffect(Unit) { if (store.loginChallenge == null) store.loadLoginChallenge() }
    Page {
        Spacer(Modifier.height(44.dp)); Text("家和", fontSize = 42.sp, fontWeight = FontWeight.Bold, color = Green)
        Text("把家人的健康，放在心上。", fontSize = 20.sp); Spacer(Modifier.height(20.dp))
        CardBox {
            Title("欢迎回来")
            Input("账号", username) { username = it }; OutlinedTextField(password, { password = it }, label = { Text("密码") }, visualTransformation = PasswordVisualTransformation(), modifier = Modifier.fillMaxWidth(), singleLine = true)
            TextButton(onClick = { settings = !settings }) { Text("服务器设置") }
            if (settings) {
                OutlinedTextField(store.server, { store.changeLoginServer(it); captchaCode = "" },
                    label = { Text("家和服务根地址") }, enabled = !store.busy,
                    modifier = Modifier.fillMaxWidth(), singleLine = true)
                Hint("模拟器访问本机：10.0.2.2:8000；安卓手机填写电脑的局域网 IP。")
            }
            if (captchaImage != null) Image(captchaImage, contentDescription = "图形验证码",
                modifier = Modifier.size(width = 150.dp, height = 50.dp))
            TextButton(onClick = { captchaCode = ""; store.loadLoginChallenge() }, enabled = !store.busy && !store.challengeLoading) {
                Text(if (store.challengeLoading) "正在获取验证码…" else if (captchaImage != null) "换一张验证码" else "获取验证码")
            }
            OutlinedTextField(captchaCode, { captchaCode = it.take(5) }, label = { Text("验证码") },
                enabled = !store.busy && captchaImage != null, modifier = Modifier.fillMaxWidth(), singleLine = true)
            store.challengeError?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            store.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            Button(onClick = { store.login(username.trim(), password, captchaCode); captchaCode = "" },
                enabled = !store.busy && captchaImage != null && captchaCode.length == 5 && username.isNotBlank() && password.isNotBlank(),
                modifier = Modifier.fillMaxWidth()) { Text(if (store.busy) "正在登录…" else "登录") }
        }
        Hint("账号与原系统共用，已有档案、报告和计划会继续保留。")
    }
}

@Composable fun Page(content: @Composable ColumnScope.() -> Unit) = Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 20.dp, vertical = 12.dp), verticalArrangement = Arrangement.spacedBy(16.dp), content = content)
@Composable fun CardBox(content: @Composable ColumnScope.() -> Unit) = Surface(Modifier.fillMaxWidth(), color = Color.White, shape = RoundedCornerShape(22.dp)) { Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp), content = content) }
@Composable fun Title(text: String) = Text(text, fontSize = 23.sp, fontWeight = FontWeight.SemiBold)
@Composable fun Hint(text: String) = Text(text, style = MaterialTheme.typography.bodySmall, color = Color(0xFF65736A))
@Composable fun Input(label: String, value: String, numeric: Boolean = false, change: (String) -> Unit) = OutlinedTextField(value, change, label = { Text(label) }, modifier = Modifier.fillMaxWidth(), keyboardOptions = KeyboardOptions(keyboardType = if (numeric) KeyboardType.Decimal else KeyboardType.Text))
@Composable fun Pick(label: String, value: String, options: Map<String, String>, change: (String) -> Unit) {
    var expanded by remember { mutableStateOf(false) }
    Box { OutlinedButton(onClick = { expanded = true }, modifier = Modifier.fillMaxWidth()) { Text("$label：${options[value] ?: value} ▾") }
        DropdownMenu(expanded, { expanded = false }) { options.forEach { (k, v) -> DropdownMenuItem(text = { Text(v) }, onClick = { change(k); expanded = false }) } } }
}
@Composable fun Check(text: String, value: Boolean, change: (Boolean) -> Unit) = Row(Modifier.fillMaxWidth(), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) { Checkbox(value, change); Text(text, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium) }
@Composable fun Link(text: String, action: () -> Unit) = OutlinedButton(onClick = action, modifier = Modifier.fillMaxWidth()) { Text(text, modifier = Modifier.weight(1f)); Icon(Icons.Outlined.ChevronRight, null) }

/** A request belongs to one account/member epoch, including callbacks from file pickers. */
class Actions(val scope: CoroutineScope, val store: HealthStore, val token: Int) {
    var busy by mutableStateOf(false)
    var error by mutableStateOf<String?>(null)
    var refresh by mutableIntStateOf(0)
    fun run(block: suspend () -> Unit) {
        if (busy || store.epoch != token) return
        busy = true; error = null
        scope.launch {
            try { block() } catch (e: Exception) { if (store.epoch == token) { store.fail(e); error = e.message } }
            finally { busy = false }
        }
    }
    fun reload() { if (store.epoch == token) refresh++ }
}
@Composable fun rememberActions(store: HealthStore, identity: Any? = null): Actions { val scope = rememberCoroutineScope(); return remember(store.epoch, identity) { Actions(scope, store, store.epoch) } }
@Composable fun ActionStatus(actions: Actions) {
    if (actions.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
    actions.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
}
@Composable fun DataPage(store: HealthStore, path: String, content: @Composable ColumnScope.(Any, Actions) -> Unit) {
    val actions = rememberActions(store, path)
    var data by remember(path) { mutableStateOf<Any?>(null) }
    LaunchedEffect(path, actions.refresh) { actions.run { val result = store.request(path); if (store.epoch == actions.token) data = result } }
    Page {
        ActionStatus(actions)
        if (!actions.busy) TextButton(onClick = { actions.reload() }) { Text("刷新") }
        if (data != null) content(data!!, actions) else if (!actions.busy) Hint("暂时无法读取资料，请刷新重试。")
    }
}

data class Field(val key: String, val label: String, val initial: String = "", val options: Map<String, String>? = null, val numeric: Boolean = false)
@Composable fun EditDialog(title: String, fields: List<Field>, actions: Actions, confirmText: String = "保存", onDismiss: () -> Unit, save: suspend (Map<String, String>) -> Unit) {
    val values = remember { mutableStateMapOf<String, String>().apply { fields.forEach { put(it.key, it.initial) } } }
    AlertDialog(onDismissRequest = { if (!actions.busy) onDismiss() }, title = { Text(title) }, text = {
        Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            fields.forEach { f -> if (f.options != null) Pick(f.label, values[f.key].orEmpty(), f.options) { values[f.key] = it } else Input(f.label, values[f.key].orEmpty(), f.numeric) { values[f.key] = it } }
            ActionStatus(actions)
        }
    }, confirmButton = { TextButton(enabled = !actions.busy, onClick = { actions.run { save(values.toMap()); if (actions.store.epoch == actions.token) { actions.reload(); onDismiss() } } }) { Text(confirmText) } }, dismissButton = { TextButton(enabled = !actions.busy, onClick = onDismiss) { Text("取消") } })
}
fun Map<String, String>.json(): JSONObject = obj(*map { it.key to it.value }.toTypedArray())
fun Map<String, String>.number(key: String): Double? = get(key)?.takeIf { it.isNotBlank() }?.let { requireNotNull(it.toDoubleOrNull()?.takeIf { n -> n.isFinite() }) { "请核对数字格式" } }
fun dayField(key: String, initial: String = today()) = Field(key, (mapOf("measured_at" to "测量日期", "goal_date" to "目标记录日期", "due_date" to "复查日期", "start" to "开始日期", "end" to "结束日期")[key] ?: key) + "（YYYY-MM-DD）", initial)
