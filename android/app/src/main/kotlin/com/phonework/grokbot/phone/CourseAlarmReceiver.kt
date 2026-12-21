package com.phonework.grokbot.phone

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.RingtoneManager
import android.os.Build
import androidx.core.app.NotificationCompat
import com.phonework.grokbot.MainActivity
import com.phonework.grokbot.R

/**
 * Receives background course/task alarms scheduled via AlarmManager.setAlarmClock
 * without ever switching away from Phone Bot's UI when the alarm is created.
 */
class CourseAlarmReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val action = intent.action ?: return
        val nm = context.getSystemService(NotificationManager::class.java) ?: return
        val notifId = intent.getIntExtra(EXTRA_NOTIF_ID, 4200)

        if (action == ACTION_DISMISS) {
            nm.cancel(notifId)
            return
        }

        val label = intent.getStringExtra(EXTRA_LABEL)?.takeIf { it.isNotBlank() } ?: "课程闹钟"
        val timeText = intent.getStringExtra(EXTRA_TIME_TEXT).orEmpty()
        val detail = intent.getStringExtra(EXTRA_DETAIL).orEmpty()

        ensureChannel(nm)

        val openIntent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val openPi = PendingIntent.getActivity(
            context, notifId, openIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val dismissIntent = Intent(context, CourseAlarmReceiver::class.java).apply {
            this.action = ACTION_DISMISS
            putExtra(EXTRA_NOTIF_ID, notifId)
        }
        val dismissPi = PendingIntent.getBroadcast(
            context, notifId + 10000, dismissIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val title = if (timeText.isNotEmpty()) "闹钟提醒 · $timeText" else "闹钟提醒"
        val body = if (detail.isNotEmpty()) "$label（$detail）" else label

        val notif = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setCategory(NotificationCompat.CATEGORY_ALARM)
            .setAutoCancel(true)
            .setDefaults(NotificationCompat.DEFAULT_VIBRATE)
            .setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM))
            .setContentIntent(openPi)
            .addAction(0, "知道了", dismissPi)
            .build()

        nm.notify(notifId, notif)
    }

    companion object {
        const val ACTION_FIRE = "com.phonework.grokbot.COURSE_ALARM_FIRE"
        const val ACTION_DISMISS = "com.phonework.grokbot.COURSE_ALARM_DISMISS"
        const val EXTRA_LABEL = "label"
        const val EXTRA_TIME_TEXT = "time_text"
        const val EXTRA_DETAIL = "detail"
        const val EXTRA_NOTIF_ID = "notif_id"
        private const val CHANNEL_ID = "grokbot_course_alarms"

        fun ensureChannel(nm: NotificationManager) {
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
            if (nm.getNotificationChannel(CHANNEL_ID) != null) return
            val soundUri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)
                ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION)
            val attrs = AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_ALARM)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                .build()
            val ch = NotificationChannel(CHANNEL_ID, "课程与后台闹钟", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "Phone Bot 后台静默设置的课程与任务闹钟"
                enableVibration(true)
                setSound(soundUri, attrs)
                lockscreenVisibility = android.app.Notification.VISIBILITY_PUBLIC
            }
            nm.createNotificationChannel(ch)
        }
    }
}
