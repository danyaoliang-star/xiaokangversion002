package cn.jiahe.health

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import org.json.JSONObject
import java.time.LocalDate

@Composable fun HealthHome(store: HealthStore, navigate: (String) -> Unit) {
    var health by remember { mutableStateOf(JSONObject()) }
    LaunchedEffect(Unit) { try { health = store.request(store.base + "/android-health") as JSONObject } catch (e: Exception) { store.fail(e) } }
    DataPage(store, store.base + "/care") { raw, _ ->
        val care = raw as JSONObject
        Text("${store.member.s("name")}的健康近况", style = MaterialTheme.typography.headlineLarge)
        Hint("${today()} · 持续记录，让变化看得见")
        CardBox {
            Title("每日健康摘要")
            if (health.a("records").isEmpty()) Hint("尚未同步设备数据，可在设备与授权中连接 Health Connect。")
            health.a("records").groupBy { it.s("code") }.forEach { (code, readings) -> val latest = readings.maxBy { it.s("day") }; Text("${healthNames[code]}  ${latest.s("value")} ${healthUnits[code].orEmpty()}"); Hint(latest.s("day")) }
            Link("设备与授权") { navigate("devices") }
        }
        CardBox {
            Title("复查提醒")
            if (care.a("reminders").isEmpty()) Hint("近期没有待办复查")
            care.a("reminders").forEach { Text("${it.s("due_date")}  ${it.s("title")}"); Hint(it.s("note")) }
            Link("目标与复查") { navigate("care") }
        }
        CardBox { Title("健康档案"); Link("病历夹 · 拍照上传与指标校对") { navigate("reports") }; Link("指标记录与同条件趋势") { navigate("records") }; Link("健康记忆") { navigate("memories") } }
        CardBox { Title("日常健康"); Link("设备与授权 · Health Connect") { navigate("devices") }; Link("家庭 Lp(a) 对照") { navigate("family") }; Link("小康生活建议") { navigate("lifestyle") } }
    }
}

@Composable fun AccountScreen(store: HealthStore, navigate: (String) -> Unit) = Page {
    CardBox { Title(store.account?.s("name").orEmpty()); Hint("账号：${store.account?.s("username").orEmpty()}"); Text("当前档案：${store.member.s("name")}") }
    CardBox {
        Link("家庭成员") { navigate("members") }
        if (store.allows("manage")) Link("访问授权") { navigate("grants") }
        if (store.allows("read")) { Link("健康记忆") { navigate("memories") }; Link("家庭对照") { navigate("family") } }
        if (store.allows("export")) Link("导出复诊资料") { navigate("export") }
    }
    Hint("家和 · 原生 Android 客户端 ${BuildConfig.VERSION_NAME}")
    OutlinedButton(onClick = { store.logout() }, enabled = !store.busy, modifier = Modifier.fillMaxWidth()) { Text("退出登录") }
}

@Composable fun MembersScreen(store: HealthStore) {
    var editing by remember { mutableStateOf<JSONObject?>(null) }
    DataPage(store, "/members") { data, actions ->
        Button(onClick = { editing = JSONObject() }, enabled = !actions.busy) { Text("添加成员") }
        data.rows().forEach { person -> CardBox {
            Title(person.s("name")); Hint("${person.s("relation")} · ${person.s("birthday")}"); Text(person.s("note"))
            Hint("已授权：" + listOf("read" to "查看", "write" to "维护", "supervise" to "监督", "export" to "导出", "manage" to "管理").filter { person.hasScope(it.first) }.joinToString("、") { it.second })
            if (person.hasScope("manage")) OutlinedButton(onClick = { editing = person }) { Text("编辑档案") }
        } }
        editing?.let { row -> EditDialog("家庭成员", listOf(Field("name", "姓名", row.s("name")), Field("relation", "关系", row.s("relation").ifBlank { "本人" }), Field("birthday", "生日（YYYY-MM-DD）", row.s("birthday")), Field("note", "备注", row.s("note"))), actions, onDismiss = { editing = null }) { values ->
            store.request("/members" + if (row.i("id") == 0) "" else "/${row.i("id")}", if (row.i("id") == 0) "POST" else "PUT", values.json())
            store.refresh()
        } }
    }
}

val scopeNames = linkedMapOf("read" to "查看健康资料", "write" to "维护健康记录", "supervise" to "查看计划监督", "export" to "导出复诊资料")
@Composable fun GrantsScreen(store: HealthStore) {
    var username by remember { mutableStateOf("") }; var scope by remember { mutableStateOf("read") }; var removing by remember { mutableStateOf<JSONObject?>(null) }
    DataPage(store, store.base + "/grants") { data, actions ->
        CardBox {
            Input("被授权账号", username) { username = it }; Pick("授权范围", scope, scopeNames) { scope = it }
            Button(enabled = !actions.busy && username.isNotBlank(), onClick = { actions.run { store.request(store.base + "/grants", "POST", obj("username" to username, "scope" to scope)); username = ""; actions.reload() } }) { Text("添加授权") }
            Hint("各项权限独立生效。设备健康摘要只对导入账号可见。")
        }
        data.rows().forEach { row -> CardBox { Text(row.s("username")); Hint(scopeNames[row.s("scope")].orEmpty()); TextButton(onClick = { removing = row }) { Text("撤销授权") } } }
        removing?.let { row -> AlertDialog(onDismissRequest = { removing = null }, title = { Text("撤销此项授权？") }, text = { Text("${row.s("username")}将失去${scopeNames[row.s("scope")]}权限。") }, confirmButton = { TextButton(onClick = { actions.run { store.request(store.base + "/grants/${row.i("id")}", "DELETE"); removing = null; actions.reload() } }, enabled = !actions.busy) { Text("撤销") } }, dismissButton = { TextButton(onClick = { removing = null }) { Text("取消") } }) }
    }
}

@Composable fun RecordsScreen(store: HealthStore, navigate: (String) -> Unit) {
    var code by remember { mutableStateOf("ldl") }; var condition by remember { mutableStateOf("") }; var editing by remember { mutableStateOf(false) }
    DataPage(store, store.base + "/observations") { data, actions ->
        Pick("指标", code, store.codes.associateWith { store.name(it) + " · " + store.catalog.o(it).s("unit") }) { code = it; condition = "" }
        val available = data.rows().filter { it.s("code") == code }
        val conditions = available.map { it.s("condition") }.distinct()
        Pick("测量条件", condition, mapOf("" to "全部条件（分组查看）") + conditions.associateWith { it }) { condition = it }
        Hint("趋势只连接相同指标、相同条件的已确认记录。")
        if (store.allows("write")) Button(onClick = { editing = true }) { Text("手动录入指标") }
        val rows = available.filter { condition.isBlank() || it.s("condition") == condition }.sortedBy { it.s("measured_at") }
        if (rows.isEmpty()) CardBox { Text("暂无该指标的已确认记录") }
        rows.groupBy { it.s("condition") }.forEach { (group, points) -> CardBox {
            Title(group.ifBlank { "未注明条件" }); Trend(points)
            points.reversed().forEach { row ->
                Text("${row.s("value")} ${store.catalog.o(code).s("unit")} · ${row.s("measured_at").replace('T', ' ')}")
                Hint("参考：${row.s("ref_low").ifBlank { "—" }} ～ ${row.s("ref_high").ifBlank { "—" }}  ${row.s("note")}")
                if (row.i("report_id") != 0) TextButton(onClick = { navigate("report:${row.i("report_id")}") }) { Text("查看来源报告") }
            }
        } }
        if (editing) EditDialog("手动录入指标", listOf(Field("code", "指标", code, store.codes.associateWith { store.name(it) + " · " + store.catalog.o(it).s("unit") }), Field("value", "结果", numeric = true), dayField("measured_at"), Field("time", "测量时间（HH:mm）", java.time.LocalTime.now().toString().take(5)), Field("condition", "测量条件", "未注明"), Field("ref_low", "参考下限（选填）", numeric = true), Field("ref_high", "参考上限（选填）", numeric = true), Field("note", "备注")), actions, onDismiss = { editing = false }) { values ->
            val body = values.json().put("value", values.number("value") ?: error("请输入结果")).put("ref_low", values.number("ref_low") ?: JSONObject.NULL).put("ref_high", values.number("ref_high") ?: JSONObject.NULL)
            val measured = java.time.LocalDateTime.parse(values["measured_at"] + "T" + values["time"])
            require(measured <= java.time.LocalDateTime.now(java.time.ZoneId.of("Asia/Shanghai"))) { "测量时间不能晚于当前时间" }
            body.remove("time"); body.put("measured_at", measured.toString())
            store.request(store.base + "/observations", "POST", body)
        }
    }
}
@Composable fun Trend(rows: List<JSONObject>) {
    if (rows.isEmpty()) return
    val values = rows.map { it.optDouble("value") }
    val dates = rows.map { java.time.LocalDateTime.parse(it.s("measured_at").let { t -> if (t.length == 10) t + "T00:00" else t }).atZone(java.time.ZoneId.of("Asia/Shanghai")).toInstant().epochSecond.toDouble() }
    Canvas(Modifier.fillMaxWidth().height(150.dp).padding(10.dp)) {
        val low = values.min(); val span = (values.max() - low).takeIf { it > 0 } ?: 1.0
        val interval = (dates.max() - dates.min()).takeIf { it > 0 } ?: 1.0
        val points = values.mapIndexed { index, v -> Offset(((dates[index] - dates.min()) / interval * size.width).toFloat(), size.height - ((v - low) / span * size.height).toFloat()) }
        drawLine(Color.LightGray, Offset(0f, size.height), Offset(size.width, size.height), 1.dp.toPx())
        if (rows.first().s("condition") !in listOf("", "未注明", "未知")) points.zipWithNext().forEach { (a, b) -> drawLine(Green, a, b, 2.dp.toPx()) }
        points.forEach { drawCircle(Green, 4.dp.toPx(), it) }
    }
    Hint("${rows.first().s("measured_at").take(10)} — ${rows.last().s("measured_at").take(10)}")
    if (rows.first().s("condition") in listOf("", "未注明", "未知")) Hint("条件尚未明确，仅展示记录，不连接比较趋势。")
}

@Composable fun CareScreen(store: HealthStore) {
    var editor by remember { mutableStateOf<Pair<Boolean, JSONObject>?>(null) }
    DataPage(store, store.base + "/care") { raw, actions ->
        val data = raw as JSONObject
        if (store.allows("write")) { Link("添加医生目标") { editor = true to JSONObject() }; Link("安排复查") { editor = false to JSONObject() } }
        Title("医生目标")
        data.a("goals").forEach { row -> CardBox {
            Text(store.name(row.s("code"))); Text("${row.s("low").ifBlank { "—" }} ～ ${row.s("high").ifBlank { "—" }} ${row.s("unit")}")
            Hint("${row.s("condition")} · ${row.s("source")} · ${row.s("goal_date")}")
            Text(mapOf("above" to "高于医生目标", "below" to "低于医生目标", "within" to "在目标范围内", "missing" to "暂无可比较记录", "unavailable" to "暂无可比较记录")[row.s("comparison")] ?: "暂无同条件记录"); val latest = row.o("latest"); if (latest.length() > 0) Hint("最近值：${latest.s("value")} · ${latest.s("measured_at")}")
            Hint(if (row.s("state") == "active") "生效中" else "已停用")
            if (store.allows("write")) TextButton(onClick = { editor = true to row }) { Text("编辑目标") }
        } }
        Title("复查安排")
        data.a("followups").forEach { row -> CardBox {
            Text("${row.s("due_date")} · ${row.s("title")}"); Text(row.s("note")); Hint(mapOf("pending" to "待办", "done" to "已完成", "cancelled" to "已取消")[row.s("state")].orEmpty())
            if (store.allows("write")) TextButton(onClick = { editor = false to row }) { Text("编辑与完成") }
        } }
        editor?.let { (goal, row) ->
            val fields = if (goal) listOf(Field("code", "指标", row.s("code").ifBlank { "ldl" }, store.codes.associateWith { store.name(it) }), Field("low", "目标下限（选填）", row.s("low"), numeric = true), Field("high", "目标上限（选填）", row.s("high"), numeric = true), Field("condition", "测量条件", row.s("condition").ifBlank { "未注明" }), Field("source", "医生目标来源", row.s("source")), dayField("goal_date", row.s("goal_date").ifBlank { today() }), Field("state", "状态", row.s("state").ifBlank { "active" }, mapOf("active" to "生效", "archived" to "停用")))
            else listOf(Field("title", "复查事项", row.s("title")), dayField("due_date", row.s("due_date").ifBlank { today() }), Field("note", "准备事项", row.s("note")), Field("state", "状态", row.s("state").ifBlank { "pending" }, mapOf("pending" to "待办", "done" to "完成", "cancelled" to "取消")))
            EditDialog(if (goal) "医生目标" else "复查安排", fields, actions, onDismiss = { editor = null }) { values ->
                val body = values.json(); if (goal) { body.put("low", values.number("low") ?: JSONObject.NULL); body.put("high", values.number("high") ?: JSONObject.NULL) }
                if (row.i("id") != 0) body.put("revision", row.i("revision"))
                store.request(store.base + "/care/" + (if (goal) "goals" else "followups") + (if (row.i("id") == 0) "" else "/${row.i("id")}"), if (row.i("id") == 0) "POST" else "PUT", body)
            }
        }
    }
}
