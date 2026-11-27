package cn.jiahe.health

import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.pdf.PdfRenderer
import android.net.Uri
import android.os.ParcelFileDescriptor
import android.provider.OpenableColumns
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.core.content.FileProvider
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.UUID

private suspend fun readUpload(context: Context, uri: Uri): Triple<ByteArray, String, String> = withContext(Dispatchers.IO) {
    val mime = context.contentResolver.getType(uri) ?: "image/jpeg"
    require(mime in listOf("image/jpeg", "image/png", "application/pdf")) { "请选择 JPG、PNG 或 PDF" }
    val name = context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { cursor -> if (cursor.moveToFirst()) cursor.getString(0) else null } ?: "报告.jpg"
    val bytes = context.contentResolver.openInputStream(uri)?.use { stream ->
        val out = java.io.ByteArrayOutputStream(); val buffer = ByteArray(8192)
        while (true) { val n = stream.read(buffer); if (n < 0) break; require(out.size() + n <= 10 * 1024 * 1024) { "每份报告最多 10 MB" }; out.write(buffer, 0, n) }; out.toByteArray()
    } ?: error("无法读取文件")
    Triple(bytes, name, mime)
}

@Composable fun ReportsScreen(store: HealthStore, navigate: (String) -> Unit) {
    val context = LocalContext.current
    var trash by remember { mutableStateOf(false) }; var search by remember { mutableStateOf("") }
    var removing by remember { mutableStateOf<JSONObject?>(null) }
    val upload = rememberActions(store)
    var cameraUri by remember { mutableStateOf<Uri?>(null) }
    val client = store.api; val member = store.memberId
    val file = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri -> if (uri != null) upload.run {
        val (bytes, name, mime) = readUpload(context, uri); if (store.epoch == upload.token) { client!!.upload(member, bytes, name, mime); upload.reload() }
    } }
    val photo = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri -> if (uri != null) upload.run {
        val (bytes, name, mime) = readUpload(context, uri); if (store.epoch == upload.token) { client!!.upload(member, bytes, name, mime); upload.reload() }
    } }
    val camera = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { success ->
        val uri = cameraUri
        if (success && uri != null) upload.run { val (bytes, name, mime) = readUpload(context, uri); if (store.epoch == upload.token) { client!!.upload(member, bytes, name, mime); upload.reload() } }
    }
    key(upload.refresh) { DataPage(store, store.base + "/reports?trash=$trash") { data, actions ->
        ActionStatus(upload)
        Input("搜索报告名称", search) { search = it }
        OutlinedButton(onClick = { trash = !trash }, enabled = !actions.busy && !upload.busy) { Text(if (trash) "返回病历夹" else "查看回收站") }
        if (store.allows("write") && !trash) CardBox {
            Title("添加报告")
            Button(enabled = !upload.busy, onClick = { file.launch(arrayOf("application/pdf", "image/jpeg", "image/png")) }) { Text("选择 PDF 或图片文件") }
            OutlinedButton(enabled = !upload.busy, onClick = { photo.launch("image/*") }) { Text("从照片选择") }
            OutlinedButton(enabled = !upload.busy, onClick = {
                runCatching { val folder = File(context.cacheDir, "camera").apply { mkdirs() }; val capture = File(folder, "${UUID.randomUUID()}.jpg"); cameraUri = FileProvider.getUriForFile(context, context.packageName + ".files", capture); camera.launch(cameraUri!!) }.onFailure { store.error = "无法打开相机，可从照片或文件选择报告" }
            }) { Text("拍摄报告") }
            Hint("每份最多 10 MB；文件由当前家和服务保存和识别。")
        }
        if (data.rows().any { it.s("ocr_status") in listOf("queued", "processing", "analyzing") }) LaunchedEffect(actions.refresh) { delay(3000); actions.reload() }
        val reports = data.rows().filter { search.isBlank() || it.s("name").contains(search, true) || it.s("test_name").contains(search, true) }
        if (reports.isEmpty()) Hint(if (trash) "回收站为空" else "还没有匹配的报告")
        reports.forEach { row -> CardBox {
            Title(row.s("test_name").ifBlank { row.s("name") }); Hint(row.s("report_date").ifBlank { "报告日期待确认" }); Text("识别状态：" + ocrLabel(row.s("ocr_status")))
            if (!trash) Link("查看原件与校对指标") { navigate("report:${row.i("id")}") }
            if (store.allows("write")) TextButton(enabled = !actions.busy, onClick = { if (trash) actions.run { store.request(store.base + "/reports/${row.i("id")}/restore", "POST"); actions.reload() } else removing = row }) { Text(if (trash) "恢复到病历夹" else "移入回收站") }
        } }
        removing?.let { row -> AlertDialog(onDismissRequest = { removing = null }, title = { Text("将报告移入回收站？") }, text = { Text("已入档指标保留，报告可以恢复。") }, confirmButton = { TextButton(enabled = !actions.busy, onClick = { actions.run { store.request(store.base + "/reports/${row.i("id")}", "DELETE"); removing = null; actions.reload() } }) { Text("移入回收站") } }, dismissButton = { TextButton(onClick = { removing = null }) { Text("取消") } }) }
    } }
}
fun ocrLabel(value: String) = mapOf("queued" to "等待识别", "processing" to "正在识别", "analyzing" to "正在分析", "done" to "识别完成", "failed" to "识别失败，可重试或手动录入")[value] ?: value

@Composable fun ReportScreen(store: HealthStore, id: Int, navigate: (String) -> Unit) {
    val path = store.base + "/reports/$id"
    var reviewing by remember { mutableStateOf(false) }; var preview by remember { mutableStateOf(false) }
    var edit by remember { mutableStateOf(false) }
    if (reviewing) { ReviewScreen(store, id) { reviewing = false }; return }
    DataPage(store, path) { raw, actions ->
        val row = raw as JSONObject
        Title(row.s("test_name").ifBlank { row.s("name") }); Hint("原文件：${row.s("name")}")
        Text("报告日期：" + row.s("report_date").ifBlank { "待确认" }); Text(ocrLabel(row.s("ocr_status")))
        row.s("ocr_error").takeIf { it.isNotBlank() }?.let { Text(it) }
        Link("查看完整原件") { preview = true }
        Link("让小康解读报告") { navigate("chat:$id") }
        if (store.allows("write")) {
            Link("校对指标并入档") { reviewing = true }
            Link("修改报告日期与名称") { edit = true }
            if (row.s("ocr_status") == "failed") Button(enabled = !actions.busy, onClick = { actions.run { store.request(path + "/retry", "POST"); actions.reload() } }) { Text("重新识别") }
        }
        if (row.s("ocr_status") in listOf("queued", "processing", "analyzing")) LaunchedEffect(actions.refresh) { delay(3000); actions.reload() }
        if (preview) DocumentDialog(store, path + "/file", row.s("mime")) { preview = false }
        if (edit) EditDialog("报告资料", listOf(Field("report_date", "报告日期（YYYY-MM-DD）", row.s("report_date").ifBlank { today() }), Field("test_name", "检测名称", row.s("test_name"))), actions, onDismiss = { edit = false }) { values ->
            var updated = row
            if (values["report_date"] != row.s("report_date")) updated = store.request(path + "/date", "PATCH", obj("report_date" to values["report_date"], "revision" to row.i("revision"))) as JSONObject
            if (!values["test_name"].isNullOrBlank() && values["test_name"] != row.s("test_name")) store.request(path + "/test-name", "PATCH", obj("test_name" to values["test_name"], "revision" to updated.i("revision")))
        }
    }
}

class ReviewItem(row: JSONObject, already: Boolean = false) {
    var selected by mutableStateOf(!already && row.optBoolean("suggested", true))
    var code by mutableStateOf(row.s("code")); var value by mutableStateOf(row.s("value"))
    var unit by mutableStateOf(row.s("unit")); var condition by mutableStateOf(row.s("condition").ifBlank { "未注明" })
    var low by mutableStateOf(row.s("ref_low")); var high by mutableStateOf(row.s("ref_high"))
    val source = if (row.isNull("source_index")) null else row.i("source_index")
    val original = row.s("name") + " " + row.s("value") + " " + row.s("unit") + " " + row.s("reference")
    val existing = already
}
@Composable fun ReviewScreen(store: HealthStore, id: Int, close: () -> Unit) {
    val path = store.base + "/reports/$id"
    var preview by remember { mutableStateOf(false) }
    DataPage(store, path + "/review") { raw, actions ->
        val data = raw as JSONObject
        var date by remember(data) { mutableStateOf(data.s("report_date").ifBlank { today() }) }
        val existing = data.a("existing_records").map { it.s("code") }.toSet()
        val rows = remember(data) { mutableStateListOf<ReviewItem>().apply { addAll(data.a("candidates").map { ReviewItem(it, it.s("code") in existing) }) } }
        var acknowledged by remember(data) { mutableStateOf(false) }
        OutlinedButton(onClick = close) { Text("返回报告详情") }
        Title("指标校对")
        Link("对照完整原件") { preview = true }
        if (data.o("confirmation").length() > 0) { Hint("已确认入档，后续识别不会覆盖记录。"); data.o("confirmation").a("records").forEach { Text("${store.name(it.s("code"))}：${it.s("value")}") } }
        else if (data.s("ocr_status") != "done") { Hint("请等待识别完成；识别失败时可返回重试或在指标页手动录入。") }
        else {
            Input("报告日期（YYYY-MM-DD）", date) { date = it }
            if (data.o("duplicate").length() > 0) Hint("发现可能重复的报告：${data.o("duplicate").s("name")}，请先核对。")
            rows.forEach { item -> CardBox {
                Hint(item.original)
                if (item.existing) Text("此指标已录入") else {
                    Check("本次入档", item.selected) { item.selected = it }
                    Pick("指标", item.code, store.codes.associateWith { store.name(it) + " · " + store.catalog.o(it).s("unit") }) { item.code = it; item.unit = store.catalog.o(it).s("unit") }
                    Input("结果", item.value, true) { item.value = it }; Input("单位", item.unit) { item.unit = it }
                    Input("测量条件", item.condition) { item.condition = it }
                    Input("参考下限（选填）", item.low, true) { item.low = it }; Input("参考上限（选填）", item.high, true) { item.high = it }
                }
            } }
            OutlinedButton(onClick = { rows.add(ReviewItem(JSONObject())) }) { Text("补充一项") }
            Check("我已核对当前成员、原件、日期及所选指标，确认入档。", acknowledged) { acknowledged = it }
            Button(enabled = acknowledged && rows.any { it.selected && !it.existing } && !actions.busy, onClick = { actions.run {
                val items = rows.filter { it.selected && !it.existing }.map { item ->
                    require(item.unit == store.catalog.o(item.code).s("unit") && item.condition.isNotBlank()) { "请核对指标、单位和条件" }
                    val values = mapOf("value" to item.value, "low" to item.low, "high" to item.high)
                    obj("code" to item.code, "value" to (values.number("value") ?: error("请填写有效结果")), "unit" to item.unit, "condition" to item.condition, "ref_low" to values.number("low"), "ref_high" to values.number("high"), "source_index" to item.source)
                }
                store.request(path + "/confirm", "POST", obj("revision" to data.i("revision"), "report_date" to date, "confirmed" to true, "items" to JSONArray(items))); actions.reload()
            } }) { Text("确认并批量入档") }
        }
        if (preview) DocumentDialog(store, path + "/file", "") { preview = false }
    }
}

@Composable fun DocumentDialog(store: HealthStore, path: String, mime: String, fetch: (suspend () -> ByteArray)? = null, close: () -> Unit) {
    val context = LocalContext.current; val actions = rememberActions(store)
    var bytes by remember { mutableStateOf<ByteArray?>(null) }
    var image by remember { mutableStateOf<Bitmap?>(null) }; var renderer by remember { mutableStateOf<PdfRenderer?>(null) }
    var tempFile by remember { mutableStateOf<File?>(null) }; var page by remember { mutableIntStateOf(0) }
    LaunchedEffect(path) { actions.run {
        val data = fetch?.invoke() ?: store.api!!.bytes(path)
        if (store.epoch != actions.token) return@run
        bytes = data
        if (data.take(4).toByteArray().toString(Charsets.US_ASCII) == "%PDF") {
            val file = withContext(Dispatchers.IO) { File(context.cacheDir, "documents").apply { mkdirs() }.resolve("${UUID.randomUUID()}.pdf").apply { writeBytes(data) } }
            tempFile = file; renderer = PdfRenderer(ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY))
        } else image = withContext(Dispatchers.IO) { BitmapFactory.Options().let { opts -> opts.inJustDecodeBounds = true; BitmapFactory.decodeByteArray(data, 0, data.size, opts); opts.inSampleSize = (maxOf(opts.outWidth, opts.outHeight) / 1800).coerceAtLeast(1); opts.inJustDecodeBounds = false; BitmapFactory.decodeByteArray(data, 0, data.size, opts) } }
    } }
    LaunchedEffect(renderer, page) { renderer?.let { pdf ->
        // Page changes and disposal are serialized on the main dispatcher.
        pdf.openPage(page).use { sheet -> val width = 1200; val bitmap = Bitmap.createBitmap(width, (width.toFloat() / sheet.width * sheet.height).toInt().coerceIn(1, 5000), Bitmap.Config.ARGB_8888); bitmap.eraseColor(android.graphics.Color.WHITE); sheet.render(bitmap, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY); image = bitmap }
    } }
    DisposableEffect(Unit) { onDispose { renderer?.close(); tempFile?.delete() } }
    androidx.compose.ui.window.Dialog(onDismissRequest = close, properties = androidx.compose.ui.window.DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize(), color = Paper) { Page {
            TextButton(onClick = close) { Text("关闭原件") }; ActionStatus(actions)
            renderer?.let { pdf -> Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) { TextButton(enabled = page > 0, onClick = { page-- }) { Text("上一页") }; Text("${page + 1} / ${pdf.pageCount}"); TextButton(enabled = page + 1 < pdf.pageCount, onClick = { page++ }) { Text("下一页") } } }
            image?.let { Image(it.asImageBitmap(), "报告原件第 ${page + 1} 页", Modifier.fillMaxWidth().heightIn(min = 200.dp)) }
            if (bytes != null && image == null && renderer == null && !actions.busy) Hint("无法预览此文件，请确认文件有效。")
        } }
    }
}

@Composable fun ExportScreen(store: HealthStore) {
    val context = LocalContext.current; val actions = rememberActions(store)
    var start by remember { mutableStateOf(java.time.LocalDate.parse(today()).minusMonths(1).toString()) }; var end by remember { mutableStateOf(today()) }
    var indicators by remember { mutableStateOf(true) }; var reports by remember { mutableStateOf(true) }; var bytes by remember { mutableStateOf<ByteArray?>(null) }
    val save = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/pdf")) { uri -> if (uri != null && bytes != null) actions.run {
        val data = bytes!!; withContext(Dispatchers.IO) { context.contentResolver.openOutputStream(uri)?.use { it.write(data) } ?: error("无法保存文件") }; store.error = "复诊 PDF 已保存"
    } }
    Page {
        Title("${store.member.s("name")}的复诊资料")
        Input("开始日期（YYYY-MM-DD）", start) { start = it; bytes = null }; Input("结束日期（YYYY-MM-DD）", end) { end = it; bytes = null }
        Check("已入档指标", indicators) { indicators = it; bytes = null }; Check("报告目录", reports) { reports = it; bytes = null }
        Hint("包含起止日，按检查日期筛选。设备健康摘要不进入复诊 PDF。")
        ActionStatus(actions)
        Button(enabled = (indicators || reports) && !actions.busy, onClick = { actions.run { val result = store.api!!.bytes(store.base + "/visit.pdf?start=${query(start)}&end=${query(end)}&indicators=$indicators&report_list=$reports"); if (store.epoch == actions.token) { bytes = result; save.launch("复诊资料.pdf") } } }) { Text("生成 PDF 并保存") }
        if (bytes != null) OutlinedButton(enabled = !actions.busy, onClick = { actions.run {
            val file = withContext(Dispatchers.IO) { File(context.cacheDir, "documents").apply { mkdirs() }.resolve("复诊-${UUID.randomUUID()}.pdf").apply { writeBytes(bytes!!) } }
            if (store.epoch == actions.token) { val uri = FileProvider.getUriForFile(context, context.packageName + ".files", file); context.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("application/pdf").putExtra(Intent.EXTRA_STREAM, uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION), "分享复诊资料")) }
        } }) { Text("分享已生成的 PDF") }
    }
}
