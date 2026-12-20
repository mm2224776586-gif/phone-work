package com.phonework.grokbot.phone

import android.app.KeyguardManager
import android.content.Intent
import android.graphics.drawable.GradientDrawable
import android.graphics.PixelFormat
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo as Node
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import com.mobileuse.v0.V0Service
import java.util.UUID

/** All state transitions and node actions run on the accessibility service's main thread. */
internal class PhoneTeaching(private val service: V0Service) {
    private val main = Handler(Looper.getMainLooper())
    private val windows = service.getSystemService(WindowManager::class.java)
    private val keyguard = service.getSystemService(KeyguardManager::class.java)
    private var bar: LinearLayout? = null
    private var status: TextView? = null
    private var recording: Lesson? = null
    private var playing: Lesson? = null
    private var scrolled = false
    private var studyRoomOpen = false
    private var seenCampus: String? = null
    private var lastClick: Pair<Long, String>? = null
    @Volatile var active = false
        private set

    companion object {
        // Draft survives a service reconnect, but is never written until the user saves it.
        internal var draft: Lesson? = null
        internal var notice = ""
    }

    private fun show(text: String, action: String, click: () -> Unit) {
        removeBar()
        val panel = LinearLayout(service).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(20, 6, 10, 6)
            background = GradientDrawable().apply { setColor(0xF5232530.toInt()); cornerRadius = 38f }
        }
        status = TextView(service).apply {
            setTextColor(-1)
            textSize = 14f
            maxWidth = (service.resources.displayMetrics.widthPixels * .46).toInt()
            this.text = text
            panel.addView(this)
        }
        fun button(label: String, fn: () -> Unit) {
            panel.addView(Button(service).apply {
                this.text = label
                textSize = 14f
                setOnClickListener {
                    if (bar === panel) runCatching { fn() }.onFailure { stop("操作中断，请重试") }
                }
            })
        }
        if (action.isNotEmpty()) button(action, click)
        button(if (recording != null) "放弃" else "停止") { stop("已停止") }
        val params = WindowManager.LayoutParams(-2, -2, WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,
            PixelFormat.TRANSLUCENT).apply {
            gravity = Gravity.TOP or Gravity.CENTER_HORIZONTAL
            y = (8 * service.resources.displayMetrics.density).toInt()
        }
        windows.addView(panel, params)
        bar = panel
        // Move the controls away from top or bottom navigation when tapped.
        status?.setOnClickListener {
            params.gravity = (if (params.gravity and Gravity.TOP == Gravity.TOP) Gravity.BOTTOM else Gravity.TOP) or Gravity.CENTER_HORIZONTAL
            windows.updateViewLayout(panel, params)
        }
    }

    private fun removeBar() {
        bar?.let { runCatching { windows.removeViewImmediate(it) } }
        bar = null
        status = null
    }

    fun stop(message: String = "") {
        if (!active) return
        main.removeCallbacksAndMessages(null)
        recording = null
        playing = null
        scrolled = false
        studyRoomOpen = false
        seenCampus = null
        lastClick = null
        removeBar()
        active = false
        notice = message
        if (message.isNotBlank()) Toast.makeText(service, message, Toast.LENGTH_LONG).show()
    }

    private fun launch(pkg: String) {
        require(pkg != service.packageName && !keyguard.isDeviceLocked) { "请先解锁手机并选择其他应用" }
        val intent = service.packageManager.getLaunchIntentForPackage(pkg) ?: error("无法打开该应用")
        service.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    private fun begin() {
        check(!active && !service.l0.busy()) { "手机正在执行任务，请先结束" }
        check(!keyguard.isDeviceLocked) { "请先解锁手机" }
        active = true
        notice = ""
        main.postDelayed({ stop("已超时，操作已停止") }, 180_000)
    }

    private fun atStart(pkg: String): Boolean {
        if (!keyguard.isDeviceLocked && !service.l0.busy() &&
            service.rootInActiveWindow?.packageName?.toString() == pkg) return true
        Toast.makeText(service, "请先进入选定应用的起始页面", Toast.LENGTH_SHORT).show()
        return false
    }

    fun record(pkg: String) {
        check(draft == null) { "请先处理上一次示范" }
        val pm = service.packageManager
        val name = pm.getApplicationLabel(pm.getApplicationInfo(pkg, 0)).toString()
        begin()
        try {
            show("到达起点后\n开始录制", "开始") {
                if (atStart(pkg)) {
                    recording = Lesson(UUID.randomUUID().toString(), pkg, name, emptyList())
                    show("教学中 · 0 步", "完成") { finishRecording(true) }
                    if (pkg == TeachingRules.ISDU) observeStudyRoom(initial = true)
                }
            }
            launch(pkg)
        } catch (e: Exception) {
            stop()
            throw e
        }
    }

    // Flutter sometimes changes the list without firing a click or exposing isSelected.
    // Only look at campus controls and building labels in the selected study-room app.
    private fun observeStudyRoom(initial: Boolean = false) {
        val lesson = recording ?: return
        val root = service.rootInActiveWindow
        if (root != null && root.packageName?.toString() == TeachingRules.ISDU && !keyguard.isDeviceLocked) {
            val nodes = ArrayDeque<Node>()
            nodes.add(root)
            val campuses = mutableSetOf<String>()
            val buildings = mutableSetOf<String>()
            var room = false
            var count = 0
            while (nodes.isNotEmpty() && count++ < 150) {
                val n = nodes.removeFirst()
                if (blocked(n)) continue
                val value = n.contentDescription?.toString()?.trim().orEmpty()
                if (n.isVisibleToUser) {
                    if (value == "自习室" && !n.isClickable) room = true
                    if (value in TeachingRules.campuses && n.isClickable) campuses.add(value)
                    if (TeachingRules.campusFor(value) != null) buildings.add(value)
                }
                for (i in 0 until n.childCount.coerceAtMost(150)) n.getChild(i)?.let { nodes.add(it) }
            }
            val last = lesson.taps.lastOrNull()?.label
            val campus = buildings.mapNotNull(TeachingRules::campusFor).distinct().singleOrNull()
            if (room && campuses.size >= 2) {
                if (!initial && !studyRoomOpen && last != "自习室") append(Tap("自习室", ""), inferred = true)
                studyRoomOpen = true
                if (!initial && campus != null && campus != seenCampus && campus != recording?.taps?.lastOrNull()?.label)
                    append(Tap(campus, ""), inferred = true)
                seenCampus = campus
            } else if (studyRoomOpen && !room && buildings.size == 1) {
                val building = buildings.single()
                if (building != last) append(Tap(building, "", true), inferred = true)
                studyRoomOpen = false
                seenCampus = null
            }
        }
        if (recording != null) main.postDelayed({
            runCatching { observeStudyRoom() }.onFailure { stop("页面已变化，请重试") }
        }, 380)
    }

    private fun append(tap: Tap, inferred: Boolean = false) {
        val session = recording ?: return
        val previous = session.taps.lastOrNull()?.label
        if (inferred && session.pkg == TeachingRules.ISDU && previous == tap.label &&
            (tap.label == "自习室" || tap.label in TeachingRules.campuses || TeachingRules.campusFor(tap.label) != null)) return
        val next = session.copy(taps = session.taps + tap).withCampus()
        recording = next
        scrolled = false
        status?.text = "教学中 · ${next.taps.size} 步"
        if (next.taps.size >= 24 || TeachingRules.terminal(tap.label)) finishRecording(false, "教学结束，请返回教我做核对")
    }

    private fun finishRecording(back: Boolean, reason: String = "") {
        val captured = recording ?: return
        draft = captured.withCampus().takeIf { it.taps.isNotEmpty() }
        stop(reason.ifEmpty { if (draft == null) "没有可识别的点击，请重新示范" else "已结束，请核对步骤" })
        if (back) runCatching { launchSelf() }
    }

    private fun launchSelf() {
        val intent = service.packageManager.getLaunchIntentForPackage(service.packageName) ?: return
        service.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_REORDER_TO_FRONT))
    }

    private fun blocked(n: Node) = n.isEditable || n.isPassword ||
        n.className?.toString()?.substringAfterLast('.') in setOf("EditText", "SeekBar")

    private fun label(n: Node): String {
        if (blocked(n)) return ""
        val value = n.text?.toString()?.trim().orEmpty().ifEmpty { n.contentDescription?.toString()?.trim().orEmpty() }
        return value.takeIf(TeachingRules::safeLabel).orEmpty()
    }

    // Some layouts expose only an unlabeled clickable container around one text child.
    private fun childLabel(node: Node): String {
        if (node.childCount !in 1..8 || !node.text.isNullOrBlank() || !node.contentDescription.isNullOrBlank()) return ""
        val labels = (0 until node.childCount).mapNotNull { node.getChild(it) }
            .filter { it.isVisibleToUser && !it.isClickable && !blocked(it) }
            .map { label(it) }.filter { it.isNotBlank() }.distinct()
        return labels.singleOrNull().orEmpty()
    }

    private fun choiceLabel(node: Node): String {
        if (!node.isCheckable) return ""
        val parent = node.parent ?: return ""
        return childLabel(parent)
    }

    fun event(e: AccessibilityEvent) {
        if (keyguard.isDeviceLocked) return stop()
        if (playing != null && e.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) {
            val foreground = service.rootInActiveWindow?.packageName?.toString()
            if (foreground != null && foreground != playing?.pkg) stop("已离开目标应用，技能停止")
        }
        val session = recording ?: return
        val pkg = e.packageName?.toString() ?: return
        if (pkg != session.pkg) {
            if (e.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED &&
                service.rootInActiveWindow?.packageName?.toString() != session.pkg)
                finishRecording(false, "已离开目标应用，教学停止")
            return
        }
        when (e.eventType) {
            AccessibilityEvent.TYPE_VIEW_SCROLLED -> scrolled = true
            AccessibilityEvent.TYPE_VIEW_TEXT_CHANGED -> {
                // Counters, filters and other live labels also produce text-change events.
                if (e.isPassword || e.source?.let { blocked(it) } == true)
                    finishRecording(false, "不录制输入，请手动继续")
            }
            AccessibilityEvent.TYPE_VIEW_CLICKED -> {
                val node = e.source
                if (e.isPassword || (node != null && (node.packageName?.toString() != pkg || blocked(node))))
                    return finishRecording(false, "遇到输入或无法核对的控件，已停止")
                val fromEvent = e.text.singleOrNull()?.toString()?.trim().orEmpty()
                val text = if (node == null) {
                    fromEvent.takeIf(TeachingRules::safeLabel).orEmpty()
                } else {
                    label(node).ifEmpty {
                        if (!node.text.isNullOrBlank() || !node.contentDescription.isNullOrBlank()) ""
                        else choiceLabel(node).ifEmpty { childLabel(node) }
                            .ifEmpty { fromEvent.takeIf(TeachingRules::safeLabel).orEmpty() }
                    }
                }
                if (text.isEmpty() && session.pkg == TeachingRules.ISDU &&
                    node?.text.isNullOrBlank() && node?.contentDescription.isNullOrBlank() && fromEvent.isBlank()) return
                if (text.isEmpty()) return finishRecording(false, "敏感或无标签按钮未录制，请核对已录步骤")
                val checked = if (node?.isCheckable == true) node.isChecked else null
                val tap = Tap(text, node?.viewIdResourceName.orEmpty(), scrolled, checked, node == null || checked != null)
                val key = e.eventTime to (tap.viewId + ":" + tap.label)
                if (lastClick == key) return
                lastClick = key
                append(tap)
            }
        }
    }

    fun request(text: String): String {
        if (active) {
            if (TeachingRules.key(text) in setOf("停止", "停止技能", "取消执行")) {
                stop("已停止")
                return "已停止"
            }
            return "教学或技能执行中，请先停止"
        }
        val key = TeachingRules.command(text) ?: return "请输入执行技能和技能名"
        val lesson = TeachingStore.list(service).singleOrNull { key in TeachingRules.aliases(it.name, it.alias) }
            ?: return "未找到唯一的手机技能，请核对技能名"
        return offer(lesson)
    }

    fun offer(lesson: Lesson): String {
        begin()
        try {
            show("回到示范起点\n${lesson.name} · ${lesson.taps.size} 步", "开始") {
                if (atStart(lesson.pkg)) {
                    playing = lesson
                    show("正在核对起点", "") {}
                    schedule(0, 0, 0, 350)
                }
            }
            launch(lesson.pkg)
            main.postDelayed({ if (playing == null) stop("确认已超时") }, 30_000)
        } catch (e: Exception) {
            stop()
            throw e
        }
        return "请在手机上确认执行「${lesson.name}」"
    }

    private fun schedule(index: Int, retry: Int, scrolls: Int, delay: Long) {
        main.postDelayed({
            runCatching { advance(index, retry, scrolls) }.onFailure { stop("页面无法读取，请手动继续") }
        }, delay)
    }

    /** Never inject a coordinate. Resolve the exact visible target again after any wait. */
    private fun advance(index: Int, retry: Int, scrolls: Int) {
        val lesson = playing ?: return
        if (keyguard.isDeviceLocked || service.l0.busy()) return stop("手机已锁定或有其他任务，已停止")
        val tap = lesson.taps[index]
        if (!TeachingRules.safeLabel(tap.label)) return stop("请手动处理此步骤")
        status?.text = "${index + 1}/${lesson.taps.size} · ${tap.label}"
        val root = service.rootInActiveWindow
        if (root == null && retry < 3) return schedule(index, retry + 1, scrolls, 350)
        if (root == null || root.packageName?.toString() != lesson.pkg) return stop("已离开目标应用，请手动继续")
        val queue = ArrayDeque<Node>()
        queue.add(root)
        val targets = mutableSetOf<Node>()
        val lists = mutableListOf<Node>()
        var count = 0
        while (queue.isNotEmpty()) {
            if (++count > 600) return stop("页面过于复杂，请手动继续")
            val n = queue.removeFirst()
            if (n.packageName?.toString() != lesson.pkg) continue
            if (n.isVisibleToUser && n.isPassword) return stop("遇到验证页面，请手动继续")
            if (n.isVisibleToUser && n.isEnabled) {
                if (n.isScrollable && !blocked(n)) lists.add(n)
                if (label(n) == tap.label || (n.isCheckable && label(n).isEmpty() &&
                        n.text.isNullOrBlank() && n.contentDescription.isNullOrBlank() && choiceLabel(n) == tap.label)) {
                    var target = n
                    repeat(3) { if (!target.isClickable) target = target.parent ?: target }
                    if (target.isClickable && target.isEnabled && target.isVisibleToUser && !blocked(target) &&
                        target.packageName?.toString() == lesson.pkg &&
                        (tap.viewId.isEmpty() || n.viewIdResourceName == tap.viewId || target.viewIdResourceName == tap.viewId) &&
                        (target == n || (target.text.isNullOrBlank() && target.contentDescription.isNullOrBlank()))) {
                        targets.add(target)
                    }
                }
            }
            for (i in 0 until n.childCount.coerceAtMost(601)) n.getChild(i)?.let { queue.add(it) }
        }
        val single = targets.singleOrNull()
        if (single != null && tap.checked != null) {
            if (!single.isCheckable) return stop("选项类型已变化，请手动继续")
            if (!TeachingRules.needsTap(tap.checked, single.isChecked)) {
                if (index + 1 == lesson.taps.size) return stop("选项已是目标状态，请核对结果")
                return schedule(index + 1, 0, 0, 350)
            }
        }
        val decision = TeachingRules.decide(tap.label, targets.size, retry, scrolls, tap.scroll && lists.size == 1)
        when (decision) {
            TeachingRules.Decision.STOP -> return stop("无法唯一定位「${tap.label}」，请手动继续")
            TeachingRules.Decision.WAIT -> return schedule(index, retry + 1, scrolls, 350)
            TeachingRules.Decision.SCROLL -> {
                if (!lists.single().performAction(Node.ACTION_SCROLL_FORWARD)) return stop("无法继续滚动，请手动继续")
                return schedule(index, 4, scrolls + 1, 800)
            }
            TeachingRules.Decision.CLICK -> {
                val button = targets.single()
                if (button.isCheckable && (tap.checked == null || lesson.pkg == "com.android.settings"))
                    return stop("请本人核对开关状态")
                if (!button.performAction(Node.ACTION_CLICK)) return stop("点击失败，请手动继续")
            }
        }
        if (index + 1 == lesson.taps.size || TeachingRules.terminal(tap.label))
            return stop("已执行最后一次点击，请核对结果")
        schedule(index + 1, 0, 0, 900)
    }
}
