package cn.jiahe.health

import androidx.compose.material3.*
import androidx.compose.runtime.*
import org.json.JSONArray
import org.json.JSONObject

@Composable fun FamilyScreen(store: HealthStore) {
    val actions = rememberActions(store); val selected = remember { mutableStateListOf<Int>() }; val choices = remember { mutableStateMapOf<String, Int>() }
    var result by remember { mutableStateOf<JSONObject?>(null) }; var relationship by remember { mutableStateOf<JSONObject?>(null) }
    var dirty by remember { mutableStateOf(false) }; var source by remember { mutableStateOf<String?>(null) }
    fun compare() { actions.run { result = store.request("/family/lpa/compare", "POST", obj("member_ids" to JSONArray(selected), "record_choices" to JSONObject(choices.toMap()))) as JSONObject; dirty = false } }
    Page {
        Title("家庭 Lp(a) 对照"); Hint("选择 2～6 位有查看权限的成员。只使用已确认记录，称呼不作为血缘证据。")
        store.members.filter { it.hasScope("read") }.forEach { member -> Check(member.s("name"), member.i("id") in selected) { checked -> if (!actions.busy) { if (!checked) selected.remove(member.i("id")) else if (selected.size < 6) selected.add(member.i("id")); choices.clear(); result = null } } }
        ActionStatus(actions)
        Button(enabled = selected.size >= 2 && !actions.busy, onClick = { compare() }) { Text("对照 Lp(a) 记录") }
        result?.let { data ->
            data.a("members").forEach { person -> CardBox {
                Title(person.s("name")); Text(person.s("note"))
                val record = person.o("record")
                if (record.length() > 0) { Text("${record.s("value")} ${record.s("unit")} · ${record.s("measured_at")}"); Hint(record.o("assessment").s("lab_label") + " · " + record.o("assessment").s("risk_label")); if (record.s("source_url").contains("/reports/")) TextButton(onClick = { source = record.s("source_url").substringBefore('?').removePrefix("/api/v1") }) { Text("查看来源报告") } }
                if (person.a("options").isNotEmpty()) Pick("来源记录", (choices[person.s("id")] ?: record.i("id")).toString(), mapOf("0" to "请选择记录") + person.a("options").associate { it.i("id").toString() to "${it.s("measured_at").take(10)} · ${it.s("value")} ${it.s("unit")}" }) { if (!actions.busy) { if (it == "0") choices.remove(person.s("id")) else choices[person.s("id")] = it.toInt(); dirty = true } }
            } }
            if (dirty) Hint("来源选择已变化，请重新对照以更新提示。") else {
                data.a("relationships").forEach { pair -> CardBox {
                    val names = listOf(pair.i("first_member_id"), pair.i("second_member_id")).map { id -> store.members.firstOrNull { it.i("id") == id }?.s("name").orEmpty() }
                    Text(names.joinToString(" / ")); Hint(data.o("relationship_options").s(pair.s("kind")))
                    if (pair.optBoolean("can_edit")) TextButton(onClick = { relationship = pair }) { Text("核实或修改关系") }
                } }
                data.a("signals").forEach { signal -> CardBox { Title(signal.s("title")); Text(signal.s("text")); Text(signal.s("next_step")); Hint(signal.s("unit_note")) } }
                Hint(data.s("note")); data.a("references").forEach { SourceLink(it.s("title"), it.s("url")) }
            }
            relationship?.let { pair ->
                val options = data.o("relationship_options"); val map = options.keys().asSequence().associateWith { options.s(it) }
                EditDialog("核实关系并确认保存", listOf(Field("kind", "已核实的关系", pair.s("kind"), map)), actions, confirmText = "已核实，确认保存", onDismiss = { relationship = null }) { values ->
                    store.request("/family/relationships/${pair.i("first_member_id")}/${pair.i("second_member_id")}", "PUT", obj("kind" to values["kind"], "confirmed" to true, "revision" to pair.i("revision")))
                    result = store.request("/family/lpa/compare", "POST", obj("member_ids" to JSONArray(selected), "record_choices" to JSONObject(choices.toMap()))) as JSONObject
                }
            }
        }
        source?.let { url -> if (Regex("^/members/\\d+/reports/\\d+(/file)?$").matches(url)) DocumentDialog(store, url.removeSuffix("/file") + "/file", "") { source = null } }
    }
}
