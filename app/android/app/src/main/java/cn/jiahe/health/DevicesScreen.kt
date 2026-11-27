package cn.jiahe.health

import android.content.Intent
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.PermissionController
import org.json.JSONArray
import org.json.JSONObject

@Composable fun DevicesScreen(store: HealthStore) {
    val context = LocalContext.current
    val availability = remember { HealthConnectClient.getSdkStatus(context) }
    val service = remember { if (availability == HealthConnectClient.SDK_AVAILABLE) HealthConnectService(context) else null }
    val selected = remember { mutableStateListOf<String>() }; var consent by remember { mutableStateOf(false) }
    var revoking by remember { mutableStateOf(false) }; var notice by remember { mutableStateOf("") }
    val permission = rememberLauncherForActivityResult(PermissionController.createRequestPermissionResultContract()) { granted -> notice = if (granted.isEmpty()) "未授予读取权限，可在系统设置中授权；已有摘要可手动同步清空。" else "系统授权已返回，点击“立即同步”读取当前允许的项目。" }
    DataPage(store, store.base + "/android-health") { raw, actions ->
        val data = raw as JSONObject
        LaunchedEffect(data) { selected.clear(); val scopes = data.optJSONArray("scopes") ?: JSONArray(); (0 until scopes.length()).forEach { selected.add(scopes.optString(it)) }; consent = false }
        Title("Health Connect")
        Hint("只读取你选择的项目，主动同步最近七天的每日摘要。仅导入账号可见，不随家庭授权共享，不发送给模型。")
        if (service == null) CardBox {
            Text(if (availability == HealthConnectClient.SDK_UNAVAILABLE_PROVIDER_UPDATE_REQUIRED) "需要安装或更新 Health Connect" else "这台设备暂不支持 Health Connect")
            Hint("安卓设备和系统支持情况不同，仍可使用报告上传和手动录入。华为、小米等厂商的健康数据需先由其应用写入 Health Connect，当前不直连厂商服务。")
            if (availability == HealthConnectClient.SDK_UNAVAILABLE_PROVIDER_UPDATE_REQUIRED) TextButton(onClick = { runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://play.google.com/store/apps/details?id=com.google.android.apps.healthdata"))) }.onFailure { notice = "无法打开安装页面" } }) { Text("查看安装页面") }
        }
        if (data.optBoolean("can_connect") && service != null) {
            healthNames.forEach { (key, name) -> Check(name, key in selected) { if (it) selected.add(key) else selected.remove(key); consent = false } }
            Hint("心率和体重为每日最近一次测量；睡眠只计实际睡眠阶段，并按设备当地日期裁剪、去重。未授权或无数据时显示为空。")
            Check("这是本人的档案，我同意将所选摘要保存到当前家和服务。", consent) { consent = it }
            Button(enabled = consent && selected.isNotEmpty() && !actions.busy, onClick = { actions.run {
                store.request(store.base + "/android-health", "PUT", obj("scopes" to JSONArray(selected), "consent" to true, "is_self" to true, "policy_version" to "2026-11-17"))
                permission.launch(selected.mapNotNull { service.permissions[it] }.toSet()); actions.reload()
            } }) { Text("保存范围并请求系统授权") }
        } else if (!data.optBoolean("can_connect")) Hint("请切换到由当前账号管理、关系为“本人”的档案再连接。")
        if (notice.isNotBlank()) Text(notice)
        if (data.optBoolean("active")) {
            Hint("最近同步：${data.s("last_synced_at").ifBlank { "尚未同步" }}")
            if (service != null) Button(enabled = !actions.busy, onClick = { actions.run {
                val scopes = data.optJSONArray("scopes") ?: JSONArray()
                val payload = service.snapshot((0 until scopes.length()).map { scopes.optString(it) }.toSet(), data.s("consent_id"))
                if (store.epoch == actions.token) { store.request(store.base + "/android-health/sync", "POST", payload); notice = "同步完成；未授权或没有记录的项目为空。"; actions.reload() }
            } }) { Text("立即同步") }
            OutlinedButton(enabled = !actions.busy, onClick = { revoking = true }) { Text("停止同步并删除摘要") }
            TextButton(onClick = { runCatching { context.startActivity(Intent(HealthConnectClient.ACTION_HEALTH_CONNECT_SETTINGS)) }.onFailure { notice = "请在系统设置中打开 Health Connect 管理读取权限" } }) { Text("系统健康权限设置") }
        }
        data.a("records").groupBy { it.s("day") }.toSortedMap(reverseOrder()).forEach { (day, rows) -> CardBox { Title(day); rows.forEach { Text("${healthNames[it.s("code")]}：${it.s("value")} ${healthUnits[it.s("code")].orEmpty()}") } } }
        if (revoking) AlertDialog(onDismissRequest = { revoking = false }, title = { Text("停止同步并删除服务端摘要？") }, text = { Text("Health Connect 中的原始数据保留。系统读取权限可在系统设置中撤销。") }, confirmButton = { TextButton(enabled = !actions.busy, onClick = { actions.run { store.request(store.base + "/android-health", "DELETE"); notice = "已停止同步并删除摘要"; revoking = false; actions.reload() } }) { Text("停止并删除") } }, dismissButton = { TextButton(onClick = { revoking = false }) { Text("取消") } })
    }
}
