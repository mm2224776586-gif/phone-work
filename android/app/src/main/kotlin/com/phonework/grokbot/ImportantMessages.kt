package com.phonework.grokbot

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.SystemClock
import android.provider.Settings
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import com.getcapacitor.JSArray
import com.getcapacitor.JSObject
import java.security.MessageDigest
import org.json.JSONObject
import org.json.JSONArray

/**
 * Separate opt-in NotificationListenerService for high-priority user-selected notices.
 * Hard-filters OTP/verification codes, hides text on lock screen, and routes tapped notices
 * into MainActivity's reviewable ACTION_SEND flow (never auto-uploading silently).
 */
class ImportantMessages : NotificationListenerService() {
    companion object {
        private var listener: ImportantMessages? = null

        fun previewLatest(pkg: String): Boolean {
            val service = listener ?: return false
            val rules = JSONObject(service.getSharedPreferences(STORE, 0).getString("focus", "{}") ?: "{}")
            if (!rules.has(pkg)) return false
            return service.activeNotifications.orEmpty().filter { it.packageName == pkg }
                .sortedByDescending { it.postTime }.any { service.inspect(it, true) }
        }

        const val CHANNEL = "phonework_important_messages"
        const val STORE = "phonework_notice_rules"
        const val DEFAULT_TERMS = "截止、改期、取消、变更、紧急、务必、请确认、断网"
        fun isAccessGranted(ctx: Context): Boolean {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
                val nm = ctx.getSystemService(NotificationManager::class.java)
                if (nm != null) {
                    return nm.isNotificationListenerAccessGranted(
                        ComponentName(ctx, ImportantMessages::class.java)
                    )
                }
            }
            val flat = Settings.Secure.getString(ctx.contentResolver, "enabled_notification_listeners").orEmpty()
            return flat.contains(ComponentName(ctx, ImportantMessages::class.java).flattenToString())
        }

        fun config(ctx: Context): JSObject {
            val prefs = ctx.getSharedPreferences(STORE, Context.MODE_PRIVATE)
            val nm = ctx.getSystemService(NotificationManager::class.java)
            val pm = ctx.packageManager
            val apps = runCatching {
                pm.queryIntentActivities(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0)
                    .filter { it.activityInfo.packageName != ctx.packageName }
                    .distinctBy { it.activityInfo.packageName }
                    .sortedBy { it.loadLabel(pm).toString() }
            }.getOrDefault(emptyList())
            val list = JSArray()
            for (app in apps) {
                list.put(
                    JSObject()
                        .put("id", app.activityInfo.packageName)
                        .put("label", app.loadLabel(pm).toString())
                )
            }
            val postEnabled = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && nm != null) {
                nm.areNotificationsEnabled() &&
                    nm.getNotificationChannel(CHANNEL)?.importance != NotificationManager.IMPORTANCE_NONE
            } else {
                nm?.areNotificationsEnabled() ?: false
            }
            return JSObject()
                .put("apps", list)
                .put("focus", JSONObject(prefs.getString("focus", "{}") ?: "{}"))
                .put("reports", JSONArray(prefs.getString("reports", "[]") ?: "[]"))
                .put("selected", JSArray(prefs.getStringSet("apps", emptySet()).orEmpty().toList()))
                .put("terms", prefs.getString("terms", DEFAULT_TERMS) ?: DEFAULT_TERMS)
                .put("access", isAccessGranted(ctx))
                .put("post", postEnabled)
        }

        fun save(ctx: Context, selectedApps: Set<String>, terms: String): JSObject {
            val cleanTerms = terms.trim().take(300)
            ctx.getSharedPreferences(STORE, Context.MODE_PRIVATE)
                .edit()
                .putStringSet("apps", selectedApps)
                .putString("terms", cleanTerms)
                .apply()
            return config(ctx)
        }
    }

    private val recent = linkedMapOf<String, Long>()

    override fun onListenerConnected() { listener = this }
    override fun onListenerDisconnected() { if (listener === this) listener = null }
    override fun onDestroy() {
        if (listener === this) listener = null
        super.onDestroy()
    }

    override fun onNotificationPosted(sbn: StatusBarNotification) { inspect(sbn, false) }

    private fun inspect(sbn: StatusBarNotification, preview: Boolean): Boolean {
        val pkg = sbn.packageName
        if (pkg == packageName || sbn.isOngoing || (sbn.notification.flags and Notification.FLAG_GROUP_SUMMARY) != 0) {
            return false
        }
        val prefs = getSharedPreferences(STORE, Context.MODE_PRIVATE)
        val classic = prefs.getStringSet("apps", emptySet()).orEmpty().contains(pkg)
        val rules = JSONObject(prefs.getString("focus", "{}") ?: "{}")
        if (!classic && !rules.has(pkg)) return false
        val extras = sbn.notification.extras ?: return false
        val title = extras.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty()
        val body = (extras.getCharSequence(Notification.EXTRA_BIG_TEXT)
            ?: extras.getCharSequence(Notification.EXTRA_TEXT))?.toString()?.trim().orEmpty()
        if (body.isEmpty() && title.isBlank()) return false
        val text = (if (title.isNotBlank()) "$title\n$body" else body).take(2000)


        val terms = (prefs.getString("terms", DEFAULT_TERMS) ?: DEFAULT_TERMS)
            .split('、', ',', '，', '\n')
            .map { it.trim() }
            .filter { it.isNotEmpty() }
        val filter = if (rules.has(pkg)) rules.getString(pkg) else null
        val focused = AttentionMatcher.match(text, filter, if (classic) terms else emptyList()) ?: return false

        val key = MessageDigest.getInstance("SHA-256")
            .digest("$pkg\n$text".toByteArray())
            .joinToString("") { "%02x".format(it) }
        val label = runCatching {
            packageManager.getApplicationLabel(packageManager.getApplicationInfo(pkg, 0)).toString()
        }.getOrDefault(pkg)
        if (preview) {
            if (focused) FocusInbox.offer(this, key, pkg, label, text, sbn.postTime)
            return focused
        }
        val now = SystemClock.elapsedRealtime()
        recent.entries.removeAll { now - it.value > 600_000L }
        if (key in recent) return false

        val nm = getSystemService(NotificationManager::class.java) ?: return false
        if (focused) {
            FocusInbox.offer(this, key, pkg, label, text, sbn.postTime)
            val old = JSONArray(prefs.getString("reports", "[]") ?: "[]")
            val next = JSONArray().put(JSONObject().put("pkg", pkg).put("at", System.currentTimeMillis()))
            for (i in 0 until minOf(19, old.length())) next.put(old.getJSONObject(i))
            prefs.edit().putString("reports", next.toString()).apply()
        }
        if (recent.size >= 100) recent.remove(recent.keys.first())
        recent[key] = now
        if (focused) return true
        if (!nm.areNotificationsEnabled()) return false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL, "重要消息守卫", NotificationManager.IMPORTANCE_HIGH)
            )
            if (nm.getNotificationChannel(CHANNEL)?.importance == NotificationManager.IMPORTANCE_NONE) return false
        }

        val review = Intent(this, MainActivity::class.java).apply {
            action = Intent.ACTION_SEND
            type = "text/plain"
            addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            putExtra(Intent.EXTRA_TEXT, "【来自 $label 的重要通知，仅供核对】\n$text")
        }
        val tap = PendingIntent.getActivity(
            this,
            key.hashCode(),
            review,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, CHANNEL)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        val reminder = builder
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("Phone Bot · 重要消息")
            .setContentText("$label 有一条匹配关键词的消息，点开核对")
            .setVisibility(Notification.VISIBILITY_SECRET)
            .setAutoCancel(true)
            .setContentIntent(tap)
            .build()
        nm.notify(key, 7201, reminder)
        return true
    }
}
