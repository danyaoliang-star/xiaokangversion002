package cn.jiahe.health

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import org.json.JSONObject

val memoryCategories = linkedMapOf("allergy" to "过敏与不耐受", "medication" to "用药情况", "history" to "既往情况", "family_history" to "家族情况", "preference" to "生活偏好", "other" to "其他信息")
@Composable fun MemoriesScreen(store: HealthStore) {
    var filter by remember { mutableStateOf("active") }; var search by remember { mutableStateOf("") }; var editing by remember { mutableStateOf<JSONObject?>(null) }
    DataPage(store, store.base + "/memories") { raw, actions ->
        val data = raw as JSONObject
        Pick("状态", filter, mapOf("active" to "生效", "archived" to "停用", "deleted" to "回收站")) { filter = it }
        Input("搜索健康记忆", search) { search = it }
        Hint("用户确认保存的信息，不等同于已经核实的诊断或处方。模型使用许可逐条设置。")
        if (data.optBoolean("can_write")) Button(onClick = { editing = JSONObject() }) { Text("添加健康记忆") }
        val items = data.a("items").filter { it.s("state") == filter && it.s("content").contains(search, true) }
        if (items.isEmpty()) Hint("当前没有符合条件的健康记忆")
        items.forEach { row -> CardBox { Text(row.s("content")); Hint("${memoryCategories[row.s("category")]}${if (row.optBoolean("expired")) " · 已过期" else ""} · ${if (row.optBoolean("use_in_model")) "已允许指定模型使用" else "仅档案使用"}"); if (data.optBoolean("can_write")) TextButton(onClick = { editing = row }) { Text(if (filter == "deleted") "查看并恢复" else "编辑") } } }
        editing?.let { MemoryDialog(store, it, actions, close = { editing = null }) }
    }
}

@Composable fun MemoryDialog(store: HealthStore, row: JSONObject, actions: Actions, source: Int? = null, close: () -> Unit) {
    var content by remember { mutableStateOf(row.s("content")) }; var category by remember { mutableStateOf(row.s("category").ifBlank { "other" }) }
    var state by remember { mutableStateOf(row.s("state").ifBlank { "active" }) }; var expiry by remember { mutableStateOf(row.s("valid_until")) }
    var useModel by remember { mutableStateOf(false) }; var confirmed by remember { mutableStateOf(false) }; var service by remember { mutableStateOf(JSONObject()) }
    LaunchedEffect(Unit) { try { val result = store.request("/assistant/status") as JSONObject; service = result; useModel = row.optBoolean("use_in_model") && row.s("model_destination") == result.s("memory_destination") } catch (e: Exception) { store.fail(e) } }
    androidx.compose.ui.window.Dialog(onDismissRequest = { if (!actions.busy) close() }, properties = androidx.compose.ui.window.DialogProperties(usePlatformDefaultWidth = false)) {
        Surface { Page {
            TextButton(enabled = !actions.busy, onClick = close) { Text("取消") }; Title("核对健康记忆")
            Pick("分类", category, memoryCategories) { category = it }; Input("用户陈述（最多 500 字）", content) { content = it }
            Pick("状态", state, mapOf("active" to "生效", "archived" to "停用") + if (row.i("id") != 0) mapOf("deleted" to "移入回收站") else emptyMap()) { state = it }
            Input("有效期至（YYYY-MM-DD，选填）", expiry) { expiry = it }
            if (service.optBoolean("configured")) { Hint("当前模型服务：${service.s("memory_destination")}"); Check("允许在小康普通问答中将此条发送给上述服务", useModel) { useModel = it } }
            Hint("停用、过期或移入回收站后不再使用。历史对话内容保留。")
            Check("我已核对内容及归属，同意按上述范围保存。", confirmed) { confirmed = it }
            ActionStatus(actions)
            Button(enabled = confirmed && content.isNotBlank() && content.length <= 500 && !actions.busy, onClick = { actions.run {
                val body = obj("category" to category, "content" to content, "state" to state, "valid_until" to expiry.takeIf { it.isNotBlank() }, "use_in_model" to (useModel && state == "active" && service.optBoolean("configured")), "model_destination" to service.s("memory_destination"), "revision" to row.i("revision"), "confirmed" to true)
                source?.let { body.put("source_message_id", it) }
                store.request(store.base + "/memories" + if (row.i("id") == 0) "" else "/${row.i("id")}", if (row.i("id") == 0) "POST" else "PUT", body)
                actions.reload(); close()
            } }) { Text("确认保存") }
        } }
    }
}

@Composable fun ChatScreen(store: HealthStore, reportId: Int?, navigate: (String) -> Unit) {
    val actions = rememberActions(store)
    var conversations by remember { mutableStateOf<List<JSONObject>>(emptyList()) }; var conversation by remember { mutableIntStateOf(0) }
    var messages by remember { mutableStateOf<List<JSONObject>>(emptyList()) }; var text by remember { mutableStateOf("") }
    var service by remember { mutableStateOf(JSONObject()) }; var memory by remember { mutableStateOf<JSONObject?>(null) }
    var renaming by remember { mutableStateOf(false) }
    LaunchedEffect(actions.refresh) { actions.run {
        val history = store.request(store.base + "/assistant/conversations").rows()
        val status = store.request("/assistant/status") as JSONObject
        if (store.epoch == actions.token) { conversations = history; service = status; if (conversation == 0) conversation = history.firstOrNull()?.i("id") ?: 0 }
    } }
    LaunchedEffect(conversation) {
        if (conversation != 0) { val requested = conversation; try { val result = store.request(store.base + "/assistant/messages?conversation_id=$requested").rows(); if (store.epoch == actions.token && conversation == requested) messages = result } catch (e: Exception) { if (store.epoch == actions.token) store.fail(e) } }
    }
    Page {
        Hint(service.s("message")); if (reportId != null) CardBox { Text("正在解读报告 #$reportId"); TextButton(onClick = { navigate("report:$reportId") }) { Text("查看来源报告") } }
        Pick("历史对话", conversation.toString(), conversations.associate { it.i("id").toString() to it.s("title") }) { if (!actions.busy) { messages = emptyList(); conversation = it.toInt() } }
        Row {
            TextButton(enabled = !actions.busy, onClick = { actions.run { val row = store.request(store.base + "/assistant/conversations", "POST", obj("title" to "新对话")) as JSONObject; conversations = listOf(row) + conversations; conversation = row.i("id"); messages = emptyList() } }) { Text("新对话") }
            TextButton(enabled = !actions.busy && conversation != 0, onClick = { renaming = true }) { Text("重命名") }
            TextButton(onClick = { navigate("memories") }) { Text("健康记忆") }
        }
        if (messages.isEmpty()) CardBox { Title("今天，想了解什么健康近况？"); Text("一起看看${store.member.s("name")}的健康记录和日常计划。"); listOf("最近的健康指标怎么样？", "今天的计划完成了吗？", "帮我记住：").forEach { question -> TextButton(onClick = { text = question }) { Text(question) } } }
        messages.forEach { row -> CardBox {
            Hint(if (row.s("role") == "user") "你" else "小康"); androidx.compose.foundation.text.selection.SelectionContainer { Text(row.s("content")) }
            row.a("attachments").forEach { file -> TextButton(onClick = { navigate("report:${file.i("report_id")}") }) { Text(file.s("name")) } }
            val proposal = row.o("memory_proposal")
            if (proposal.length() > 0 && !proposal.optBoolean("saved") && !proposal.optBoolean("too_long") && store.allows("write")) TextButton(onClick = { memory = row }) { Text("核对并保存到健康记忆") }
        } }
        ActionStatus(actions)
        Input("给小康发消息", text) { text = it }
        Button(enabled = !actions.busy && text.isNotBlank() && text.length <= 2000, onClick = { actions.run {
            if (conversation == 0) { val row = store.request(store.base + "/assistant/conversations", "POST", obj("title" to "新对话")) as JSONObject; conversation = row.i("id"); conversations = listOf(row) + conversations }
            val id = conversation; val body = obj("content" to text.trim(), "conversation_id" to id); reportId?.let { body.put("report_id", it) }
            val result = store.request(store.base + "/assistant/messages", "POST", body) as JSONObject
            if (store.epoch == actions.token && conversation == id) { messages = messages + result.a("messages"); text = "" }
        } }) { Text(if (actions.busy) "小康正在整理…" else "发送") }
        if (renaming) EditDialog("重命名对话", listOf(Field("title", "对话名称", conversations.firstOrNull { it.i("id") == conversation }?.s("title").orEmpty())), actions, onDismiss = { renaming = false }) { store.request(store.base + "/assistant/conversations/$conversation", "PATCH", it.json()) }
        memory?.let { row -> MemoryDialog(store, row.o("memory_proposal"), actions, row.i("id")) { memory = null } }
    }
}
