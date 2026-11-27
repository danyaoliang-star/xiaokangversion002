package cn.jiahe.health

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import org.json.JSONArray
import org.json.JSONObject
import java.time.LocalDate

@Composable fun PlansScreen(store: HealthStore, navigate: (String) -> Unit) {
    if (!store.allows("supervise")) { Page { Title("需要计划监督权限"); Text("请由成员管理者单独授权。") }; return }
    var day by remember { mutableStateOf(today()) }; var adding by remember { mutableStateOf(false) }
    DataPage(store, store.base + "/plans") { data, actions ->
        Link("每周执行回顾与下周草稿") { navigate("weekly") }
        if (store.allows("read") && store.allows("write")) Link("让小康安排生活计划") { navigate("lifestyle") }
        Input("打卡日期（YYYY-MM-DD）", day) { day = it }
        Hint("按北京时间记录，未来日期不能打卡。")
        if (store.allows("write")) Button(onClick = { adding = true }) { Text("制定计划") }
        if (data.rows().isEmpty()) Hint("还没有生活计划，先制定一个可执行的小目标。")
        data.rows().forEach { row -> CardBox {
            Title(row.s("title")); Hint("${row.s("kind")} · ${row.s("start")} — ${row.s("end")}"); Text(row.s("note"))
            val state = row.a("logs").firstOrNull { it.s("day") == day }?.s("state") ?: "未填写"
            Text("$day · $state")
            if (store.allows("write")) Row {
                listOf("完成", "未完成").forEach { s -> TextButton(enabled = !actions.busy && day >= row.s("start") && day <= row.s("end") && day <= today(), onClick = { actions.run { LocalDate.parse(day); store.request(store.base + "/plans/${row.i("id")}/logs/$day", "PUT", obj("state" to s)); actions.reload() } }) { Text(s) } }
            }
        } }
        if (adding) EditDialog("制定每日计划", listOf(Field("title", "可执行的小目标"), Field("kind", "类型", "运动", mapOf("运动" to "运动", "饮食" to "饮食")), dayField("start"), dayField("end", LocalDate.parse(today()).plusDays(6).toString()), Field("note", "执行说明")), actions, confirmText = "确认并开始执行", onDismiss = { adding = false }) { values -> store.request(store.base + "/plans", "POST", values.json()) }
    }
}

class DraftItem(row: JSONObject) {
    val sourceId = row.i("source_plan_id")
    var included by mutableStateOf(true); var title by mutableStateOf(row.s("title")); var kind by mutableStateOf(row.s("kind"))
    var start by mutableStateOf(row.s("start")); var end by mutableStateOf(row.s("end")); var note by mutableStateOf(row.s("note"))
    fun json() = obj("source_plan_id" to sourceId, "title" to title, "kind" to kind, "start" to start, "end" to end, "note" to note)
}
@Composable fun WeeklyScreen(store: HealthStore) {
    var week by remember { mutableStateOf(LocalDate.parse(today()).with(java.time.DayOfWeek.MONDAY)) }
    var service by remember { mutableStateOf(JSONObject()) }
    var consent by remember(week) { mutableStateOf(false) }
    var draft by remember(week) { mutableStateOf<JSONObject?>(null) }
    var draftOpen by remember(week) { mutableStateOf(false) }
    LaunchedEffect(Unit) { try { service = store.request("/assistant/status") as JSONObject } catch (e: Exception) { store.fail(e) } }
    DataPage(store, store.base + "/plan-weekly?week=$week") { raw, actions ->
        val data = raw as JSONObject
        Row { TextButton(enabled = !actions.busy, onClick = { week = week.minusWeeks(1) }) { Text("上一周") }; Text("$week"); TextButton(enabled = !actions.busy, onClick = { week = week.plusWeeks(1) }) { Text("下一周") } }
        val totals = data.o("totals")
        CardBox { Title("截至今天的执行回顾"); Text("完成 ${totals.s("done")} · 未完成 ${totals.s("missed")} · 未填 ${totals.s("blank")}"); Text("完成率 ${totals.s("rate").ifBlank { "—" }}%"); Hint("本周安排 ${totals.s("scheduled")} 次；未来日期不计入当前完成率。") }
        data.a("plans").forEach { row -> CardBox { Text(row.s("title")); Hint("${row.s("kind")} · 完成 ${row.s("done")} / 应执行 ${row.s("total")}"); row.a("logs").forEach { Text("${it.s("day")} · ${it.s("state")}") } } }
        if (store.allows("write")) Button(enabled = !actions.busy, onClick = { actions.run {
            draft = if (data.o("draft").length() > 0) data.o("draft") else store.request(store.base + "/plan-weekly/drafts", "POST", obj("week" to week.toString())) as JSONObject
            draftOpen = true
        } }) { Text("准备或编辑下周计划草稿") }
        if (service.optBoolean("configured")) CardBox {
            Title("小康执行建议"); Hint("将本周计划标题、分类与执行统计发送至：${service.s("memory_destination")}")
            Check("我同意发送上述资料以生成建议", consent) { consent = it }
            Button(enabled = consent && !actions.busy, onClick = { actions.run { store.request(store.base + "/plan-weekly/ai", "POST", obj("week" to week.toString(), "consent" to true, "destination" to service.s("memory_destination"))); actions.reload() } }) { Text("生成执行建议") }
            if (data.o("ai").optBoolean("stale")) Hint("资料已变化，建议需要更新。")
            data.o("ai").a("suggestions").forEach { Text(it.s("text")) }
        }
        if (draftOpen && draft != null) WeeklyDraftDialog(store, draft!!, actions, { draft = it }, { draftOpen = false })
    }
}

@Composable fun WeeklyDraftDialog(store: HealthStore, draft: JSONObject, actions: Actions, update: (JSONObject) -> Unit, close: () -> Unit) {
    val rows = remember(draft) { draft.a("items").map { DraftItem(it) } }
    var confirmed by remember(draft) { mutableStateOf(false) }
    androidx.compose.ui.window.Dialog(onDismissRequest = { if (!actions.busy) close() }, properties = androidx.compose.ui.window.DialogProperties(usePlatformDefaultWidth = false)) {
        Surface { Page {
            TextButton(enabled = !actions.busy, onClick = close) { Text("返回周报") }; Title("下周计划草稿"); Hint("${draft.s("week")} 起的一周，核对后确认生效。")
            ActionStatus(actions)
            if (draft.s("state") == "confirmed") Text("这批计划已确认生效") else {
                rows.forEach { row -> CardBox { Check("保留此项计划", row.included) { row.included = it }; Input("计划名称", row.title) { row.title = it }; Pick("类型", row.kind, mapOf("运动" to "运动", "饮食" to "饮食")) { row.kind = it }; Input("开始日期", row.start) { row.start = it }; Input("结束日期", row.end) { row.end = it }; Input("执行说明", row.note) { row.note = it } } }
                Check("我已核对计划、日期及说明，确认生效。", confirmed) { confirmed = it }
                fun save(confirm: Boolean) { actions.run {
                    val path = store.base + "/plan-weekly/drafts/${draft.i("id")}"
                    val saved = store.request(path, "PUT", obj("revision" to draft.i("revision"), "items" to JSONArray(rows.filter { it.included }.map { it.json() }))) as JSONObject
                    update(saved)
                    if (confirm) update(store.request(path + "/confirm", "POST", obj("revision" to saved.i("revision"))) as JSONObject)
                    actions.reload()
                } }
                OutlinedButton(enabled = !actions.busy && rows.any { it.included }, onClick = { save(false) }) { Text("仅保存草稿") }
                Button(enabled = !actions.busy && confirmed && rows.any { it.included }, onClick = { save(true) }) { Text("保存并确认下周计划") }
            }
        } }
    }
}

@Composable fun LifestyleScreen(store: HealthStore) {
    var readiness by remember { mutableStateOf("unsure") }; var special by remember { mutableStateOf(false) }; var useModel by remember { mutableStateOf(false) }
    val selected = remember { mutableStateListOf<Int>() }; val actionIds = remember { mutableStateListOf<String>() }
    var draft by remember { mutableStateOf<JSONObject?>(null) }; var start by remember { mutableStateOf(today()) }; var checked by remember { mutableStateOf(false) }
    DataPage(store, store.base + "/lifestyle") { raw, actions ->
        val data = raw as JSONObject
        if (draft == null) {
            Title("从已确认报告安排生活计划")
            Hint("选择 1～3 份已有确认指标的报告，结合当前活动情况与健康记忆。")
            data.a("reports").filter { it.i("confirmed_count") > 0 }.forEach { report -> Check("${report.s("test_name").ifBlank { report.s("name") }} · ${report.s("report_date")}", report.i("id") in selected) { enabled -> if (!enabled) selected.remove(report.i("id")) else if (selected.size < 3) selected.add(report.i("id")) } }
            Pick("活动情况", readiness, mapOf("unsure" to "暂不确定", "comfortable" to "日常步行舒适", "limited" to "活动受限")) { readiness = it }
            Check("存在需要特殊照护的健康情况", special) { special = it }
            CardBox { Title("当前健康记忆"); data.a("memories").forEach { Text(it.s("content")); Hint(if (it.optBoolean("model_allowed")) "允许当前模型使用" else "仅在本地核对") } }
            val service = data.o("service")
            if (service.optBoolean("configured")) { Hint("模型筛选将发送已确认指标、活动情况及允许当前服务使用的健康记忆至：${service.s("memory_destination")}"); Check("同意将上述资料发送给该模型以筛选建议", useModel) { useModel = it } }
            Button(enabled = !actions.busy && selected.isNotEmpty() && store.allows("write"), onClick = { actions.run {
                val result = store.request(store.base + "/lifestyle", "POST", obj("report_ids" to JSONArray(selected), "readiness" to readiness, "special_care" to special, "use_model" to useModel, "destination" to service.s("memory_destination"))) as JSONObject
                draft = result; actionIds.clear(); actionIds.addAll(result.a("actions").map { it.s("id") }); checked = false
            } }) { Text("生成生活建议") }
        } else draft?.let { result ->
            Title("核对建议后再执行")
            val warnings = result.optJSONArray("warnings") ?: JSONArray(); (0 until warnings.length()).forEach { Hint(warnings.optString(it)) }
            result.a("actions").forEach { row -> CardBox {
                Check(row.s("title"), row.s("id") in actionIds) { if (it) actionIds.add(row.s("id")) else actionIds.remove(row.s("id")) }
                Text("减少：${row.s("reduce")}"); Text("可以改为：${row.s("alternative")}"); Text(row.s("note")); Hint(row.s("basis")); SourceLink("参考资料", row.s("reference"))
            } }
            CardBox { Title("来源指标"); result.a("evidence").forEach { Text("${it.s("name")} ${it.s("value")} ${it.s("unit")} · ${it.s("measured_at")}") } }
            if (result.s("state") == "confirmed") Text("已生成七天计划，可在计划页查看。") else {
                Input("计划开始日期（YYYY-MM-DD）", start) { start = it }
                Check("我已结合自身情况和已有医嘱核对，确认开始执行。", checked) { checked = it }
                Button(enabled = !actions.busy && checked && actionIds.isNotEmpty() && store.allows("supervise"), onClick = { actions.run { draft = store.request(store.base + "/lifestyle/${result.i("id")}/confirm", "POST", obj("action_ids" to JSONArray(actionIds), "start" to start)) as JSONObject } }) { Text("确认生成七天计划") }
            }
            TextButton(onClick = { draft = null }) { Text("重新选择资料") }
        }
    }
}

@Composable fun SourceLink(title: String, url: String) {
    val context = androidx.compose.ui.platform.LocalContext.current
    if (url.startsWith("https://")) TextButton(onClick = { runCatching { context.startActivity(android.content.Intent(android.content.Intent.ACTION_VIEW, android.net.Uri.parse(url))) } }) { Text(title) }
}
