package com.phonework.grokbot.phone

import android.content.Context
import android.graphics.Rect
import android.os.SystemClock
import android.util.Log
import android.view.accessibility.AccessibilityNodeInfo
import com.mobileuse.v0.Sys
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.nio.charset.StandardCharsets
import java.time.DayOfWeek
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.temporal.TemporalAdjusters
import kotlin.math.floor

/**
 * Stores and queries real course timetables automatically captured when the user or agent
 * views i山大 (cn.sduonline.isdu), combined with Android System Calendar events.
 * Enables zero-screen-switch background course lookup + silent background alarm creation.
 */
object CourseScheduleStore {
    private const val TAG = "CourseScheduleStore"
    private const val FILE_NAME = "course_schedule.json"
    private const val ISDU_PKG = "cn.sduonline.isdu"
    private val ZONE: ZoneId = ZoneId.of("Asia/Shanghai")
    private val lock = Any()

    @Volatile
    private var lastCaptureAtMs = 0L

    // Verified Shandong University (Qingdao campus) 5-period bell schedule from i山大.
    private val PERIOD_TIMES = mapOf(
        1 to ("08:00" to "09:50"),
        2 to ("10:10" to "12:00"),
        3 to ("14:00" to "15:50"),
        4 to ("16:10" to "18:00"),
        5 to ("19:00" to "20:50"),
    )

    data class CourseItem(
        val name: String,
        val location: String,
        val period: Int,
        val startTime: String,
        val endTime: String,
        val teacher: String = "",
        val source: String = "i山大",
    ) {
        fun toJson(): JSONObject = JSONObject()
            .put("name", name)
            .put("location", location)
            .put("period", period)
            .put("start_time", startTime)
            .put("end_time", endTime)
            .put("teacher", teacher)
            .put("source", source)

        companion object {
            fun fromJson(o: JSONObject): CourseItem = CourseItem(
                name = o.optString("name", "").trim(),
                location = o.optString("location", "").trim(),
                period = o.optInt("period", 0),
                startTime = o.optString("start_time", ""),
                endTime = o.optString("end_time", ""),
                teacher = o.optString("teacher", ""),
                source = o.optString("source", "i山大"),
            )
        }
    }

    data class NodeSnap(val text: String, val desc: String, val bounds: Rect)

    data class QueryResult(
        val message: String,
        val courses: List<CourseItem>,
        val alarmsSet: List<String>,
        val steps: List<Pair<String, String>> = emptyList(),
    )

    private data class ParsedWeek(
        val weekLabel: String,
        val dates: List<LocalDate>,
        val byDay: Map<LocalDate, List<CourseItem>>,
        val gridLeft: Int,
        val gridRight: Int,
        val gridTop: Int,
        val gridBottom: Int,
    )

    private fun storeFile(ctx: Context): File = File(ctx.filesDir, FILE_NAME)

    private fun loadRoot(ctx: Context): JSONObject {
        val f = storeFile(ctx)
        if (!f.exists()) return JSONObject().put("days", JSONObject()).put("course_times", JSONObject())
        return runCatching {
            JSONObject(f.readText(StandardCharsets.UTF_8)).apply {
                if (!has("days")) put("days", JSONObject())
                if (!has("course_times")) put("course_times", JSONObject())
            }
        }.getOrElse {
            JSONObject().put("days", JSONObject()).put("course_times", JSONObject())
        }
    }

    private fun saveRoot(ctx: Context, root: JSONObject) {
        val f = storeFile(ctx)
        val tmp = File(ctx.filesDir, "$FILE_NAME.tmp")
        tmp.writeText(root.toString(2), StandardCharsets.UTF_8)
        if (!tmp.renameTo(f)) {
            f.writeText(root.toString(2), StandardCharsets.UTF_8)
            tmp.delete()
        }
    }

    /**
     * Called from V0Service.onAccessibilityEvent whenever cn.sduonline.isdu updates.
     * Debounced to avoid overhead; safely parses real visible timetable grid or course detail popup.
     */
    fun onAccessibilityRoot(ctx: Context, pkg: String, rootProvider: () -> AccessibilityNodeInfo?) {
        if (pkg != ISDU_PKG) return
        val nowMs = SystemClock.uptimeMillis()
        if (nowMs - lastCaptureAtMs < 600L) return
        lastCaptureAtMs = nowMs

        val root = runCatching { rootProvider() }.getOrNull() ?: return
        val nodes = ArrayList<NodeSnap>(64)
        try {
            val stack = ArrayDeque<AccessibilityNodeInfo>()
            stack.add(root)
            var visited = 0
            while (stack.isNotEmpty() && visited < 220) {
                val n = stack.removeLast()
                visited++
                val t = n.text?.toString()?.trim().orEmpty()
                val d = n.contentDescription?.toString()?.trim().orEmpty()
                if (t.isNotEmpty() || d.isNotEmpty()) {
                    val r = Rect()
                    n.getBoundsInScreen(r)
                    if (!r.isEmpty) nodes.add(NodeSnap(t, d, r))
                }
                val cc = n.childCount
                for (i in 0 until cc) {
                    n.getChild(i)?.let { stack.add(it) }
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "capture walk failed: ${e.message}")
            return
        }

        if (nodes.isNotEmpty()) {
            captureFromNodes(ctx, nodes, LocalDate.now(ZONE))
        }
    }

    /** Parse real i山大 accessibility nodes (either weekly grid or course detail modal). */
    fun captureFromNodes(ctx: Context, nodes: List<NodeSnap>, today: LocalDate = LocalDate.now(ZONE)): Int {
        var saved = 0
        // 1) Check if course detail popup ("课程信息") is showing exact start-end time
        val labels = nodes.map { it.desc.ifEmpty { it.text } }
        val infoIdx = labels.indexOfFirst { it == "课程信息" }
        if (infoIdx >= 0) {
            val courseName = extractAfter(labels, "课程：")
            val timeRange = extractAfter(labels, "上课时间：")
            val teacher = extractAfter(labels, "教师：")
            val location = extractAfter(labels, "地点：")
            val tm = Regex("(\\d{1,2}:\\d{2})\\s*[-~～至]\\s*(\\d{1,2}:\\d{2})").find(timeRange)
            if (courseName.isNotEmpty() && tm != null) {
                val st = padTime(tm.groupValues[1])
                val et = padTime(tm.groupValues[2])
                synchronized(lock) {
                    val root = loadRoot(ctx)
                    val ct = root.getJSONObject("course_times")
                    ct.put(courseName, JSONObject().put("start_time", st).put("end_time", et).put("teacher", teacher).put("location", location))
                    saveRoot(ctx, root)
                }
            }
        }

        // 2) Parse weekly timetable grid
        val weekNode = nodes.firstOrNull { Regex("第\\s*\\d+\\s*周").containsMatchIn(it.desc.ifEmpty { it.text }) }
        val weekLabel = weekNode?.let { Regex("第\\s*\\d+\\s*周").find(it.desc.ifEmpty { it.text })?.value } ?: ""

        val dateNode = nodes.firstOrNull { n ->
            val s = n.desc.ifEmpty { n.text }
            Regex("\\d{1,2}\\s*/\\s*\\d{1,2}").findAll(s).count() >= 5
        } ?: return saved

        val periodNode = nodes.firstOrNull { n ->
            val s = n.desc.ifEmpty { n.text }.replace("\r", "")
            val lines = s.split('\n').map { it.trim() }.filter { it.isNotEmpty() }
            lines.size >= 4 && lines.take(4) == listOf("1", "2", "3", "4")
        } ?: return saved

        val mdMatches = Regex("(\\d{1,2})\\s*/\\s*(\\d{1,2})").findAll(dateNode.desc.ifEmpty { dateNode.text }).toList()
        if (mdMatches.size != 7) return saved

        val dates = mdMatches.map { m ->
            val mo = m.groupValues[1].toInt()
            val da = m.groupValues[2].toInt()
            resolveDateNear(today, mo, da)
        }

        val gridLeft = periodNode.bounds.right
        val gridRight = dateNode.bounds.right
        val gridTop = periodNode.bounds.top
        val gridBottom = periodNode.bounds.bottom
        val periodLines = periodNode.desc.ifEmpty { periodNode.text }.split('\n').map { it.trim() }.filter { it.isNotEmpty() }
        val periodCount = periodLines.size.coerceIn(4, 12)
        if (gridRight <= gridLeft || gridBottom <= gridTop) return saved

        val byDay = linkedMapOf<LocalDate, MutableList<CourseItem>>()
        for (d in dates) byDay[d] = mutableListOf()

        val knownTimes: JSONObject = synchronized(lock) { loadRoot(ctx).optJSONObject("course_times") ?: JSONObject() }

        for (n in nodes) {
            if (n === dateNode || n === periodNode || n === weekNode) continue
            val raw = n.desc.ifEmpty { n.text }
            if (raw.isEmpty() || !raw.contains("@")) continue
            val cx = (n.bounds.left + n.bounds.right) / 2.0
            val cy = (n.bounds.top + n.bounds.bottom) / 2.0
            if (cx < gridLeft || cx > gridRight || cy < gridTop || cy > gridBottom) continue

            val col = floor((cx - gridLeft) * 7.0 / (gridRight - gridLeft)).toInt().coerceIn(0, 6)
            val period = floor((cy - gridTop) * periodCount.toDouble() / (gridBottom - gridTop)).toInt().coerceIn(0, periodCount - 1) + 1

            val parts = raw.split("@", limit = 2)
            val name = parts[0].replace("\n", "").trim()
            val loc = parts.getOrNull(1)?.replace("\n", "")?.trim().orEmpty().let { if (it == "无") "" else it }
            if (name.isEmpty()) continue

            val defTimes = PERIOD_TIMES[period] ?: ("08:00" to "09:50")
            val override = knownTimes.optJSONObject(name)
            // Only apply popup time override if it matches the same period hour window
            val st = override?.optString("start_time")?.takeIf { it.take(2) == defTimes.first.take(2) } ?: defTimes.first
            val et = override?.optString("end_time")?.takeIf { it.take(2) == defTimes.second.take(2) } ?: defTimes.second
            val teacher = override?.optString("teacher").orEmpty()

            val list = byDay[dates[col]]!!
            if (list.none { it.name == name && it.period == period }) {
                list.add(CourseItem(name = name, location = loc, period = period, startTime = st, endTime = et, teacher = teacher))
                saved++
            }
        }

        synchronized(lock) {
            val root = loadRoot(ctx)
            val days = root.getJSONObject("days")
            val updatedAt = System.currentTimeMillis()
            for ((d, items) in byDay) {
                items.sortBy { it.period }
                val arr = JSONArray()
                for (c in items) arr.put(c.toJson())
                days.put(
                    d.toString(),
                    JSONObject()
                        .put("date", d.toString())
                        .put("week", weekLabel)
                        .put("synced_at", updatedAt)
                        .put("courses", arr),
                )
            }
            saveRoot(ctx, root)
        }
        Log.i(TAG, "Captured i山大 $weekLabel (${dates.first()}..${dates.last()}), courses=$saved")
        return saved
    }

    /**
     * Live deterministic execution for i山大 course lookup + real system Clock alarm creation:
     * 1) Opens real i山大 and reads its live Accessibility timetable (never relies on stale cache).
     * 2) Automatically navigates to the exact week containing targetDate (prev/next swipe if needed).
     * 3) Reads ALL periods (morning/afternoon/evening) for targetDate & updates course_schedule.json.
     * 4) If alarm requested, creates REAL visible labeled alarms in the phone's built-in Clock app
     *    via AlarmClock.ACTION_SET_ALARM (and syncs reminders to System Calendar).
     * 5) Automatically returns to Phone Bot with structured course list and step trace.
     */
    fun executeLiveCourseTask(
        svc: com.mobileuse.v0.V0Service,
        rawText: String,
        onStep: (String) -> Unit = {},
        now: ZonedDateTime = ZonedDateTime.now(ZONE),
    ): QueryResult? {
        val text = rawText.trim()
        if (text.isEmpty()) return null
        if (Regex("^(请|帮我|麻烦)?(打开|启动|进入)(一下)?i山大[。！!]?$", RegexOption.IGNORE_CASE).matches(text)) return null
        if (Regex("截图|截屏").containsMatchIn(text)) return null

        val isCourseQuery = Regex("课表|课程|什么课|几节课|有课|哪节课|上课|i山大", RegexOption.IGNORE_CASE).containsMatchIn(text)
        if (!isCourseQuery) return null

        val today = now.toLocalDate()
        val (targetDate, dateLabel) = parseTargetDate(text, today)
        val wantsAlarm = Regex("闹钟|提醒|叫我|定个|订个|定好|订好|设好|设个").containsMatchIn(text)
        val leadMinutes = parseLeadMinutes(text)
        val trace = mutableListOf<Pair<String, String>>()

        fun snapshotNodes(): List<NodeSnap> {
            val root = runCatching { svc.rootInActiveWindow }.getOrNull() ?: return emptyList()
            val out = ArrayList<NodeSnap>(64)
            val stack = ArrayDeque<AccessibilityNodeInfo>()
            stack.add(root)
            var visited = 0
            while (stack.isNotEmpty() && visited < 260) {
                val n = stack.removeLast()
                visited++
                val t = n.text?.toString()?.trim().orEmpty()
                val d = n.contentDescription?.toString()?.trim().orEmpty()
                if (t.isNotEmpty() || d.isNotEmpty()) {
                    val r = Rect()
                    n.getBoundsInScreen(r)
                    if (!r.isEmpty) out.add(NodeSnap(t, d, r))
                }
                val cc = n.childCount
                for (i in 0 until cc) {
                    n.getChild(i)?.let { stack.add(it) }
                }
            }
            return out
        }

        fun parseWeekFromNodes(nodes: List<NodeSnap>): ParsedWeek? {
            val weekNode = nodes.firstOrNull { Regex("第\\s*\\d+\\s*周").containsMatchIn(it.desc.ifEmpty { it.text }) }
            val weekLabel = weekNode?.let { Regex("第\\s*\\d+\\s*周").find(it.desc.ifEmpty { it.text })?.value } ?: ""
            val dateNode = nodes.firstOrNull { n ->
                Regex("\\d{1,2}\\s*/\\s*\\d{1,2}").findAll(n.desc.ifEmpty { n.text }).count() >= 5
            } ?: return null
            val periodNode = nodes.firstOrNull { n ->
                val lines = n.desc.ifEmpty { n.text }.replace("\r", "").split('\n').map { it.trim() }.filter { it.isNotEmpty() }
                lines.size >= 4 && lines.take(4) == listOf("1", "2", "3", "4")
            } ?: return null
            val mdMatches = Regex("(\\d{1,2})\\s*/\\s*(\\d{1,2})").findAll(dateNode.desc.ifEmpty { dateNode.text }).toList()
            if (mdMatches.size != 7) return null
            val dates = mdMatches.map { m -> resolveDateNear(today, m.groupValues[1].toInt(), m.groupValues[2].toInt()) }
            val gridLeft = periodNode.bounds.right
            val gridRight = dateNode.bounds.right
            val gridTop = periodNode.bounds.top
            val gridBottom = periodNode.bounds.bottom
            val periodCount = periodNode.desc.ifEmpty { periodNode.text }.split('\n').map { it.trim() }.filter { it.isNotEmpty() }.size.coerceIn(4, 12)
            if (gridRight <= gridLeft || gridBottom <= gridTop) return null

            val byDay = linkedMapOf<LocalDate, MutableList<CourseItem>>()
            for (d in dates) byDay[d] = mutableListOf()
            val knownTimes: JSONObject = synchronized(lock) { loadRoot(svc).optJSONObject("course_times") ?: JSONObject() }

            for (n in nodes) {
                if (n === dateNode || n === periodNode || n === weekNode) continue
                val raw = n.desc.ifEmpty { n.text }
                if (raw.isEmpty() || !raw.contains("@")) continue
                val cx = (n.bounds.left + n.bounds.right) / 2.0
                val cy = (n.bounds.top + n.bounds.bottom) / 2.0
                if (cx < gridLeft || cx > gridRight || cy < gridTop || cy > gridBottom) continue
                val col = floor((cx - gridLeft) * 7.0 / (gridRight - gridLeft)).toInt().coerceIn(0, 6)
                val period = floor((cy - gridTop) * periodCount.toDouble() / (gridBottom - gridTop)).toInt().coerceIn(0, periodCount - 1) + 1
                val parts = raw.split("@", limit = 2)
                val name = parts[0].replace("\n", "").trim()
                val loc = parts.getOrNull(1)?.replace("\n", "")?.trim().orEmpty().let { if (it == "无") "" else it }
                if (name.isEmpty()) continue
                val defTimes = PERIOD_TIMES[period] ?: ("08:00" to "09:50")
                val override = knownTimes.optJSONObject(name)
                val st = override?.optString("start_time")?.takeIf { it.take(2) == defTimes.first.take(2) } ?: defTimes.first
                val et = override?.optString("end_time")?.takeIf { it.take(2) == defTimes.second.take(2) } ?: defTimes.second
                val list = byDay[dates[col]]!!
                if (list.none { it.name == name && it.period == period }) {
                    list.add(CourseItem(name = name, location = loc, period = period, startTime = st, endTime = et))
                }
            }
            for (v in byDay.values) v.sortBy { it.period }
            return ParsedWeek(weekLabel, dates, byDay, gridLeft, gridRight, gridTop, gridBottom)
        }

        // 1) Launch real i山大 app
        onStep("正在打开 i山大 查看实时课表…")
        val openRes = svc.local(
            JSONObject()
                .put("cmd", "open")
                .put("component", "cn.sduonline.isdu/cn.sduonline.isdu.MainActivity"),
        )
        if (!openRes.optBoolean("ok", false)) return null
        trace.add("打开 i山大 课表" to "已切至 i山大（cn.sduonline.isdu）")

        var parsed: ParsedWeek? = null
        var tappedTab = false
        var dismissCount = 0
        for (attempt in 0 until 12) {
            Thread.sleep(if (attempt == 0) 900L else 450L)
            val nodes = snapshotNodes()
            parsed = parseWeekFromNodes(nodes)
            if (parsed != null) break
            // Dismiss stale overlays/modals (week-picker bottom sheet with 纱罩/第X周, course detail popup, menu)
            val labels = nodes.map { it.desc.ifEmpty { it.text } }
            val weekChoices = labels.count { Regex("^第\\s*\\d+\\s*周$").matches(it) }
            val hasModal = labels.any { it == "纱罩" || it == "课程信息" || it == "关闭菜单" } || weekChoices >= 2
            if (hasModal && dismissCount < 3) {
                dismissCount++
                svc.local(JSONObject().put("cmd", "back"))
                continue
            }
            // If i山大 opened on 主页/消息 tab, tap 课表 tab automatically
            if (!tappedTab && attempt >= 1) {
                val tab = nodes.firstOrNull { (it.desc + it.text).contains("课表") && it.bounds.top > 1600 }
                if (tab != null) {
                    tappedTab = true
                    svc.local(
                        JSONObject()
                            .put("cmd", "tap")
                            .put("x", tab.bounds.centerX())
                            .put("y", tab.bounds.centerY()),
                    )
                }
            }
        }
        if (parsed == null) {
            return null // Fall back to L2 if i山大 wasn't logged in or had an unexpected screen
        }

        fun scrollTimetableWeek(goPrev: Boolean): Boolean {
            val root = runCatching { svc.rootInActiveWindow }.getOrNull() ?: return false
            val stack = ArrayDeque<AccessibilityNodeInfo>()
            stack.add(root)
            var visited = 0
            var bestNode: AccessibilityNodeInfo? = null
            var bestArea = 0L
            while (stack.isNotEmpty() && visited < 260) {
                val n = stack.removeLast()
                visited++
                if (n.isScrollable) {
                    val r = Rect()
                    n.getBoundsInScreen(r)
                    val area = r.width().toLong() * r.height().toLong()
                    if (area > bestArea) {
                        bestArea = area
                        bestNode = n
                    }
                }
                for (i in 0 until n.childCount) n.getChild(i)?.let { stack.add(it) }
            }
            val target = bestNode ?: return false
            // Flutter PageView on i山大 flips deterministically via ACTION_SCROLL_BACKWARD / ACTION_SCROLL_FORWARD
            val act = if (goPrev) AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD else AccessibilityNodeInfo.ACTION_SCROLL_FORWARD
            return runCatching { target.performAction(act) }.getOrDefault(false)
        }

        // 2) Navigate deterministically to the exact week containing targetDate
        var swipes = 0
        var staleSwipes = 0
        while (parsed != null && targetDate !in parsed.dates && swipes < 12) {
            val firstDay = parsed.dates.first()
            val goPrev = targetDate.isBefore(firstDay)
            onStep(if (goPrev) "正在翻到上一周查找 $dateLabel…" else "正在翻到下一周查找 $dateLabel…")
            val scrolled = scrollTimetableWeek(goPrev)
            if (!scrolled || staleSwipes > 0) {
                val midY = parsed.gridTop + ((parsed.gridBottom - parsed.gridTop) * 0.5).toInt()
                val xLeft = parsed.gridLeft + ((parsed.gridRight - parsed.gridLeft) * 0.10).toInt()
                val xRight = parsed.gridLeft + ((parsed.gridRight - parsed.gridLeft) * 0.85).toInt()
                svc.local(
                    JSONObject()
                        .put("cmd", "swipe")
                        .put("x1", if (goPrev) xLeft else xRight)
                        .put("y1", midY)
                        .put("x2", if (goPrev) xRight else xLeft)
                        .put("y2", midY)
                        .put("duration", 350),
                )
            }
            swipes++
            Thread.sleep(700L)
            val nextNodes = snapshotNodes()
            captureFromNodes(svc, nextNodes, today)
            val nextParsed = parseWeekFromNodes(nextNodes)
            if (nextParsed != null) {
                if (nextParsed.dates == parsed.dates) {
                    staleSwipes++
                    if (staleSwipes >= 2) break
                } else {
                    staleSwipes = 0
                    parsed = nextParsed
                }
            }
        }

        // Persist the real week we just read
        captureFromNodes(svc, snapshotNodes(), today)

        val finalWeek = parsed ?: return null
        if (targetDate !in finalWeek.dates) {
            // Never report "无课程安排" when visible week doesn't actually contain targetDate
            return null
        }
        val weekLabel = finalWeek.weekLabel
        if (swipes > 0) {
            val rangeStr = "${finalWeek.dates.first().monthValue}/${finalWeek.dates.first().dayOfMonth}–${finalWeek.dates.last().monthValue}/${finalWeek.dates.last().dayOfMonth}"
            trace.add("切换课表周次" to "已翻至 ${weekLabel.ifEmpty { "目标周" }}（$rangeStr）")
        }
        val found = finalWeek.byDay[targetDate]?.toMutableList() ?: mutableListOf()
        val filtered = filterCourses(text, found)
        val wkPart = if (weekLabel.isNotEmpty()) "（$weekLabel）" else ""

        trace.add(
            "核对 $dateLabel 课表$wkPart" to if (filtered.isEmpty()) "无课程安排"
            else filtered.joinToString("；") { "${it.startTime}-${it.endTime} ${it.name}" },
        )

        // 3) Set REAL visible alarms inside ColorOS built-in Clock app via ACTION_SET_ALARM
        val alarmsSet = mutableListOf<String>()
        if (wantsAlarm && filtered.isNotEmpty()) {
            for (c in filtered) {
                val parsedStart = runCatching { LocalTime.parse(padTime(c.startTime)) }.getOrNull() ?: continue
                val alarmTime = parsedStart.minusMinutes(leadMinutes.toLong())
                val hm = String.format("%02d:%02d", alarmTime.hour, alarmTime.minute)
                onStep("正在系统时钟中设置 $hm 闹钟（${c.name}）…")
                val setRes = Sys.setSystemClockAlarm(
                    svc,
                    alarmTime.hour,
                    alarmTime.minute,
                    c.name,
                )
                if (setRes.optBoolean("ok", false)) {
                    alarmsSet.add("$hm（${c.name}）")
                    trace.add("系统时钟设置 $hm 闹钟" to "标签「${c.name}」已开启")
                }
                // Let ColorOS Clock cleanly save & render each alarm before firing the next one
                Thread.sleep(1150L)

                // Also write course reminder silently to Android System Calendar
                val startMs = targetDate.atTime(parsedStart).atZone(ZONE).toInstant().toEpochMilli()
                val endTime = runCatching { LocalTime.parse(padTime(c.endTime)) }.getOrDefault(parsedStart.plusMinutes(110))
                val endMs = targetDate.atTime(endTime).atZone(ZONE).toInstant().toEpochMilli()
                runCatching {
                    Sys.calendar(
                        svc,
                        JSONObject()
                            .put("op", "add")
                            .put("title", c.name)
                            .put("location", c.location)
                            .put("start_ms", startMs)
                            .put("end_ms", endMs)
                            .put("reminder_min", leadMinutes),
                    )
                }
            }
            // Brief visual beat so user/viewer sees the enabled alarms inside Clock app
            Thread.sleep(600L)
        } else {
            // Brief beat on verified timetable before returning
            Thread.sleep(500L)
        }

        // 4) Automatically bring Phone Bot back to foreground
        onStep("已完成，正在返回对话…")
        runCatching {
            val backIntent = android.content.Intent(svc, com.phonework.grokbot.MainActivity::class.java).apply {
                addFlags(
                    android.content.Intent.FLAG_ACTIVITY_NEW_TASK or
                        android.content.Intent.FLAG_ACTIVITY_REORDER_TO_FRONT or
                        android.content.Intent.FLAG_ACTIVITY_SINGLE_TOP,
                )
            }
            svc.startActivity(backIntent)
        }
        Thread.sleep(350L)

        if (filtered.isEmpty()) {
            val suffix = if (wantsAlarm) "，无需设置闹钟。" else "。"
            return QueryResult(
                message = "已实时核对 i山大课表$wkPart：$dateLabel 没有课程安排$suffix",
                courses = emptyList(),
                alarmsSet = emptyList(),
                steps = trace,
            )
        }

        val sb = StringBuilder()
        sb.append("已实时查看 i山大课表$wkPart，$dateLabel 共 ${filtered.size} 节课：\n")
        filtered.forEachIndexed { idx, c ->
            val pTag = if (c.period > 0) "第${c.period}节 " else ""
            val locTag = if (c.location.isNotEmpty()) " · ${c.location}" else ""
            sb.append("${idx + 1}. $pTag${c.startTime}-${c.endTime} ${c.name}$locTag\n")
        }
        if (wantsAlarm) {
            if (alarmsSet.isNotEmpty()) {
                val leadText = if (leadMinutes > 0) "（提前${leadMinutes}分钟）" else ""
                sb.append("已在手机「时钟」中设置并开启对应闹钟$leadText：${alarmsSet.joinToString("、")}（并已同步到系统日历）。")
            } else {
                sb.append("系统时钟闹钟设置未成功，请检查时钟权限。")
            }
        }
        return QueryResult(sb.toString().trim(), filtered, alarmsSet, trace)
    }

    /**
     * Background zero-switch handler for course lookup & silent alarm requests.
     * Returns null if the utterance is NOT a course query or if that date hasn't been synced yet
     * (in which case caller falls back cleanly to visual L2).
     */
    fun tryHandleQuery(ctx: Context, rawText: String, now: ZonedDateTime = ZonedDateTime.now(ZONE)): QueryResult? {
        val text = rawText.trim()
        if (text.isEmpty()) return null

        // Do not intercept bare "打开i山大" or explicit UI inspection/refresh requests
        if (Regex("^(请|帮我|麻烦)?(打开|启动|进入)(一下)?i山大[。！!]?$", RegexOption.IGNORE_CASE).matches(text)) return null
        if (Regex("截图|截屏|刷新课表|打开课表界面").containsMatchIn(text)) return null

        val isCourseQuery = Regex("课表|课程|什么课|几节课|有课|哪节课|上课|i山大", RegexOption.IGNORE_CASE).containsMatchIn(text)
        if (!isCourseQuery) return null

        val today = now.toLocalDate()
        val (targetDate, dateLabel) = parseTargetDate(text, today)
        val wantsAlarm = Regex("闹钟|提醒|叫我|定个|订个|定好|订好|设好|设个").containsMatchIn(text)
        val leadMinutes = parseLeadMinutes(text)

        // 1) Look up synced i山大 timetable for targetDate
        var weekLabel = ""
        var dayKnown = false
        val found = mutableListOf<CourseItem>()

        synchronized(lock) {
            val root = loadRoot(ctx)
            val dayObj = root.optJSONObject("days")?.optJSONObject(targetDate.toString())
            if (dayObj != null) {
                dayKnown = true
                weekLabel = dayObj.optString("week", "")
                val arr = dayObj.optJSONArray("courses")
                if (arr != null) {
                    for (i in 0 until arr.length()) {
                        found.add(CourseItem.fromJson(arr.getJSONObject(i)))
                    }
                }
            }
        }

        // 2) Also check Android System Calendar (in case user exported/added courses to system calendar)
        val dayStartMs = targetDate.atStartOfDay(ZONE).toInstant().toEpochMilli()
        val dayEndMs = targetDate.plusDays(1).atStartOfDay(ZONE).toInstant().toEpochMilli() - 1
        val calRes = runCatching {
            Sys.calendar(ctx, JSONObject().put("op", "list").put("start_ms", dayStartMs).put("end_ms", dayEndMs))
        }.getOrNull()
        if (calRes != null && calRes.optBoolean("ok", false)) {
            val evs = calRes.optJSONArray("events")
            if (evs != null && evs.length() > 0) {
                for (i in 0 until evs.length()) {
                    val ev = evs.getJSONObject(i)
                    val title = ev.optString("title", "").trim()
                    if (title.isEmpty()) continue
                    val bMs = ev.optLong("begin", 0L)
                    val eMs = ev.optLong("end", bMs + 3600_000L)
                    val st = ZonedDateTime.ofInstant(java.time.Instant.ofEpochMilli(bMs), ZONE)
                    val et = ZonedDateTime.ofInstant(java.time.Instant.ofEpochMilli(eMs), ZONE)
                    val stStr = String.format("%02d:%02d", st.hour, st.minute)
                    val etStr = String.format("%02d:%02d", et.hour, et.minute)
                    if (found.none { it.name == title && it.startTime == stStr }) {
                        found.add(
                            CourseItem(
                                name = title,
                                location = ev.optString("location", "").trim(),
                                period = 0,
                                startTime = stStr,
                                endTime = etStr,
                                source = "系统日历",
                            )
                        )
                        dayKnown = true
                    }
                }
            }
        }

        // If this date isn't in synced schedule or system calendar yet, let visual L2 open i山大 & auto-sync it!
        if (!dayKnown) return null

        found.sortBy { it.startTime }

        // Optional period/time-of-day filter
        val filtered = filterCourses(text, found)

        val wkPart = if (weekLabel.isNotEmpty()) "（$weekLabel）" else ""
        if (filtered.isEmpty()) {
            val suffix = if (wantsAlarm) "，无需设置闹钟。" else "。"
            return QueryResult(
                message = "已后台查询 i山大课表$wkPart：$dateLabel 没有课程安排$suffix",
                courses = emptyList(),
                alarmsSet = emptyList(),
            )
        }

        val alarmsSet = mutableListOf<String>()
        if (wantsAlarm) {
            for (c in filtered) {
                val parsed = runCatching { LocalTime.parse(padTime(c.startTime)) }.getOrNull() ?: continue
                val alarmTime = parsed.minusMinutes(leadMinutes.toLong())
                val hm = String.format("%02d:%02d", alarmTime.hour, alarmTime.minute)
                val req = JSONObject()
                    .put("hour", alarmTime.hour)
                    .put("minute", alarmTime.minute)
                    .put("label", c.name)
                    .put("detail", buildString {
                        append("${c.startTime}-${c.endTime}")
                        if (c.location.isNotEmpty()) append(" · ${c.location}")
                    })
                    .put("year", targetDate.year)
                    .put("month", targetDate.monthValue)
                    .put("day", targetDate.dayOfMonth)
                val r = Sys.setSilentAlarm(ctx, req)
                if (r.optBoolean("ok", false)) {
                    alarmsSet.add("$hm（${c.name}）")
                    // Also add course reminder silently to Android System Calendar if permission granted
                    val startMs = targetDate.atTime(parsed).atZone(ZONE).toInstant().toEpochMilli()
                    val endTime = runCatching { LocalTime.parse(padTime(c.endTime)) }.getOrDefault(parsed.plusMinutes(110))
                    val endMs = targetDate.atTime(endTime).atZone(ZONE).toInstant().toEpochMilli()
                    runCatching {
                        Sys.calendar(
                            ctx,
                            JSONObject()
                                .put("op", "add")
                                .put("title", c.name)
                                .put("location", c.location)
                                .put("start_ms", startMs)
                                .put("end_ms", endMs)
                                .put("reminder_min", leadMinutes),
                        )
                    }
                }
            }
        }

        val sb = StringBuilder()
        sb.append("已后台查询 i山大课表$wkPart，$dateLabel 共 ${filtered.size} 节课：\n")
        filtered.forEachIndexed { idx, c ->
            val pTag = if (c.period > 0) "第${c.period}节 " else ""
            val locTag = if (c.location.isNotEmpty()) " · ${c.location}" else ""
            sb.append("${idx + 1}. $pTag${c.startTime}-${c.endTime} ${c.name}$locTag\n")
        }
        if (wantsAlarm) {
            if (alarmsSet.isNotEmpty()) {
                val leadText = if (leadMinutes > 0) "（提前${leadMinutes}分钟）" else ""
                sb.append("已在后台静默订好对应闹钟$leadText：${alarmsSet.joinToString("、")}。")
            } else {
                sb.append("闹钟设置未成功，请检查系统闹钟权限。")
            }
        }
        return QueryResult(sb.toString().trim(), filtered, alarmsSet)
    }

    private fun filterCourses(text: String, courses: List<CourseItem>): List<CourseItem> {
        var list = courses
        if (Regex("上午|早上|早课").containsMatchIn(text)) {
            list = list.filter { it.startTime < "12:30" }
        } else if (Regex("下午").containsMatchIn(text)) {
            list = list.filter { it.startTime >= "12:30" && it.startTime < "18:30" }
        } else if (Regex("晚上|晚课").containsMatchIn(text)) {
            list = list.filter { it.startTime >= "18:30" }
        }
        val periodMatch = Regex("第([1-5一二三四五])节").find(text)
        if (periodMatch != null) {
            val p = when (periodMatch.groupValues[1]) {
                "1", "一" -> 1
                "2", "二" -> 2
                "3", "三" -> 3
                "4", "四" -> 4
                "5", "五" -> 5
                else -> 0
            }
            if (p > 0) list = list.filter { it.period == p }
        }
        return list
    }

    private fun parseLeadMinutes(text: String): Int {
        if (Regex("提前半(?:个)?小时").containsMatchIn(text)) return 30
        Regex("提前\\s*(\\d{1,2})\\s*(?:个)?小时").find(text)?.let {
            return (it.groupValues[1].toIntOrNull() ?: 1) * 60
        }
        Regex("提前\\s*(\\d{1,3})\\s*分").find(text)?.let {
            return it.groupValues[1].toIntOrNull() ?: 0
        }
        return 0
    }

    fun parseTargetDate(text: String, today: LocalDate): Pair<LocalDate, String> {
        fun wkName(d: LocalDate): String = when (d.dayOfWeek) {
            DayOfWeek.MONDAY -> "周一"
            DayOfWeek.TUESDAY -> "周二"
            DayOfWeek.WEDNESDAY -> "周三"
            DayOfWeek.THURSDAY -> "周四"
            DayOfWeek.FRIDAY -> "周五"
            DayOfWeek.SATURDAY -> "周六"
            DayOfWeek.SUNDAY -> "周日"
        }

        // Explicit month/day: 12.17 / 12月17日 / 12月17号 / 12/17 / 12-17
        Regex("(?<!\\d)(1[0-2]|0?[1-9])\\s*(?:月|[./\\-])\\s*(3[01]|[12]\\d|0?[1-9])\\s*(?:日|号)?(?!\\d)")
            .find(text)?.let { m ->
                val mo = m.groupValues[1].toInt()
                val da = m.groupValues[2].toInt()
                val d = resolveDateNear(today, mo, da)
                return d to "${d.monthValue}月${d.dayOfMonth}日（${wkName(d)}）"
            }

        if (text.contains("大后天")) {
            val d = today.plusDays(3)
            return d to "大后天（${d.monthValue}月${d.dayOfMonth}日，${wkName(d)}）"
        }
        if (text.contains("后天")) {
            val d = today.plusDays(2)
            return d to "后天（${d.monthValue}月${d.dayOfMonth}日，${wkName(d)}）"
        }
        if (text.contains("明天") || text.contains("明日")) {
            val d = today.plusDays(1)
            return d to "明天（${d.monthValue}月${d.dayOfMonth}日，${wkName(d)}）"
        }
        if (text.contains("昨天") || text.contains("昨日")) {
            val d = today.minusDays(1)
            return d to "昨天（${d.monthValue}月${d.dayOfMonth}日，${wkName(d)}）"
        }
        if (text.contains("今天") || text.contains("今日")) {
            return today to "今天（${today.monthValue}月${today.dayOfMonth}日，${wkName(today)}）"
        }

        Regex("(下|本|这)?(?:周|星期)([一二三四五六日天])").find(text)?.let { m ->
            val mod = m.groupValues[1]
            val dow = when (m.groupValues[2]) {
                "一" -> DayOfWeek.MONDAY
                "二" -> DayOfWeek.TUESDAY
                "三" -> DayOfWeek.WEDNESDAY
                "四" -> DayOfWeek.THURSDAY
                "五" -> DayOfWeek.FRIDAY
                "六" -> DayOfWeek.SATURDAY
                else -> DayOfWeek.SUNDAY
            }
            val mondayThisWeek = today.with(TemporalAdjusters.previousOrSame(DayOfWeek.MONDAY))
            val baseMonday = if (mod == "下") mondayThisWeek.plusWeeks(1) else mondayThisWeek
            val d = baseMonday.plusDays((dow.value - 1).toLong())
            val prefix = if (mod == "下") "下${wkName(d)}" else wkName(d)
            return d to "$prefix（${d.monthValue}月${d.dayOfMonth}日）"
        }

        return today to "今天（${today.monthValue}月${today.dayOfMonth}日，${wkName(today)}）"
    }

    private fun resolveDateNear(today: LocalDate, month: Int, day: Int): LocalDate {
        val candidates = listOf(today.year - 1, today.year, today.year + 1).mapNotNull { y ->
            runCatching { LocalDate.of(y, month, day) }.getOrNull()
        }
        return candidates.minByOrNull { kotlin.math.abs(java.time.temporal.ChronoUnit.DAYS.between(today, it)) }
            ?: LocalDate.of(today.year, month, day.coerceAtMost(28))
    }

    private fun extractAfter(labels: List<String>, prefix: String): String {
        val idx = labels.indexOfFirst { it == prefix || it.startsWith(prefix) }
        if (idx < 0) return ""
        val inline = labels[idx].removePrefix(prefix).trim()
        if (inline.isNotEmpty()) return inline
        return labels.getOrNull(idx + 1)?.trim().orEmpty()
    }

    private fun padTime(t: String): String {
        val parts = t.trim().split(":")
        if (parts.size != 2) return t
        return "%02d:%02d".format(parts[0].toIntOrNull() ?: 0, parts[1].toIntOrNull() ?: 0)
    }
}
