package cn.jiahe.health

import android.content.Context
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.records.*
import androidx.health.connect.client.request.AggregateRequest
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import org.json.JSONArray
import org.json.JSONObject
import java.time.*

object HealthMath {
    /** Clip to the device's calendar day, then merge overlaps from multiple sleep sources. */
    fun sleepHours(intervals: List<Pair<Instant, Instant>>, start: Instant, end: Instant): Double? {
        val clipped = intervals.map { maxOf(it.first, start) to minOf(it.second, end) }.filter { it.second > it.first }.sortedBy { it.first }
        if (clipped.isEmpty()) return null
        var low = clipped.first().first; var high = clipped.first().second; var seconds = 0L
        clipped.drop(1).forEach { (a, b) -> if (a <= high) high = maxOf(high, b) else { seconds += Duration.between(low, high).seconds; low = a; high = b } }
        return (seconds + Duration.between(low, high).seconds) / 3600.0
    }
}
val healthNames = linkedMapOf("steps" to "步数", "activeEnergy" to "活动能量", "exerciseTime" to "运动时长", "sleep" to "睡眠", "heartRate" to "心率", "bodyMass" to "体重")
val healthUnits = mapOf("steps" to "步", "activeEnergy" to "千卡", "exerciseTime" to "分钟", "sleep" to "小时", "heartRate" to "次/分", "bodyMass" to "kg")
class HealthConnectService(context: Context) {
    val client = HealthConnectClient.getOrCreate(context)
    val permissions = mapOf("steps" to HealthPermission.getReadPermission(StepsRecord::class), "activeEnergy" to HealthPermission.getReadPermission(ActiveCaloriesBurnedRecord::class), "exerciseTime" to HealthPermission.getReadPermission(ExerciseSessionRecord::class), "sleep" to HealthPermission.getReadPermission(SleepSessionRecord::class), "heartRate" to HealthPermission.getReadPermission(HeartRateRecord::class), "bodyMass" to HealthPermission.getReadPermission(WeightRecord::class))
    private suspend inline fun <reified T : Record> read(start: Instant, end: Instant): List<T> {
        val all = mutableListOf<T>(); var token: String? = null
        do { val response = client.readRecords(ReadRecordsRequest(T::class, TimeRangeFilter.between(start, end), pageSize = 1000, pageToken = token)); all.addAll(response.records); token = response.pageToken; require(all.size <= 20000) { "设备记录较多，请稍后重试" } } while (token != null)
        return all
    }
    suspend fun snapshot(scopes: Set<String>, consentId: String): JSONObject {
        val granted = client.permissionController.getGrantedPermissions()
        val allowed = scopes.filter { permissions[it] in granted }.toSet()
        val zone = ZoneId.systemDefault(); val last = LocalDate.now(zone); val first = last.minusDays(6)
        val start = first.atStartOfDay(zone).toInstant(); val end = minOf(last.plusDays(1).atStartOfDay(zone).toInstant(), Instant.now())
        val hearts = if ("heartRate" in allowed) read<HeartRateRecord>(start, end).flatMap { it.samples } else emptyList()
        val weights = if ("bodyMass" in allowed) read<WeightRecord>(start, end) else emptyList()
        val asleep = setOf(SleepSessionRecord.STAGE_TYPE_SLEEPING, SleepSessionRecord.STAGE_TYPE_LIGHT, SleepSessionRecord.STAGE_TYPE_DEEP, SleepSessionRecord.STAGE_TYPE_REM)
        // A session with no sleep stages remains unknown; time in bed is not fabricated as sleep.
        val intervals = if ("sleep" in allowed) read<SleepSessionRecord>(start.minus(Duration.ofDays(1)), end).flatMap { session -> session.stages.filter { it.stage in asleep }.map { it.startTime to it.endTime } } else emptyList()
        val records = JSONArray()
        repeat(7) { offset ->
            val day = first.plusDays(offset.toLong()); val a = day.atStartOfDay(zone).toInstant(); val b = minOf(day.plusDays(1).atStartOfDay(zone).toInstant(), end)
            fun add(code: String, value: Double?) { if (value != null && value.isFinite()) records.put(obj("code" to code, "day" to day.toString(), "value" to value)) }
            val range = TimeRangeFilter.between(a, b)
            if ("steps" in allowed) add("steps", client.aggregate(AggregateRequest(setOf(StepsRecord.COUNT_TOTAL), range))[StepsRecord.COUNT_TOTAL]?.toDouble())
            if ("activeEnergy" in allowed) add("activeEnergy", client.aggregate(AggregateRequest(setOf(ActiveCaloriesBurnedRecord.ACTIVE_CALORIES_TOTAL), range))[ActiveCaloriesBurnedRecord.ACTIVE_CALORIES_TOTAL]?.inKilocalories)
            if ("exerciseTime" in allowed) add("exerciseTime", client.aggregate(AggregateRequest(setOf(ExerciseSessionRecord.EXERCISE_DURATION_TOTAL), range))[ExerciseSessionRecord.EXERCISE_DURATION_TOTAL]?.let { it.seconds / 60.0 })
            add("heartRate", hearts.filter { it.time >= a && it.time < b }.maxByOrNull { it.time }?.beatsPerMinute?.toDouble())
            add("bodyMass", weights.filter { it.time >= a && it.time < b }.maxByOrNull { it.time }?.weight?.inKilograms)
            add("sleep", HealthMath.sleepHours(intervals, a, b))
        }
        // Recheck after reads. A permission change during the request must not upload stale values.
        check(granted == client.permissionController.getGrantedPermissions()) { "健康读取权限已变化，请重新同步" }
        return obj("consent_id" to consentId, "window_start" to first.toString(), "window_end" to last.toString(),
            "timezone" to zone.id, "records" to records, "granted_scopes" to JSONArray(allowed.toList()))
    }
}
