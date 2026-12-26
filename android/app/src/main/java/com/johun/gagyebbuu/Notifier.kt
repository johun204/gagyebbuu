package com.johun.gagyebbuu

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat

object Notifier {
    private const val CHANNEL_DETECTED = "detected"
    private const val CHANNEL_PARTNER = "partner_push" // 서버(fcm.py)가 보내는 channel_id 와 같아야 한다
    private const val CHANNEL_HEALTH = "health"
    private const val ID_HEALTH = 1
    private const val ID_PARTNER = 2
    private const val ID_DETECTED = 1000 // + 감지 내역 id
    private const val RESULT_TIMEOUT_MS = 5000L

    fun ensureChannels(context: Context) {
        val nm = context.getSystemService(NotificationManager::class.java)
        fun channel(id: String, name: String, about: String, importance: Int) =
            nm.createNotificationChannel(NotificationChannel(id, name, importance).apply { description = about })
        channel(CHANNEL_DETECTED, "감지된 입출금", "문자·카드앱 알림에서 찾은 입출금을 알려드려요", NotificationManager.IMPORTANCE_HIGH)
        channel(CHANNEL_PARTNER, "상대방 활동", "상대방이 내역을 등록·수정·삭제하면 알려드려요", NotificationManager.IMPORTANCE_HIGH)
        channel(CHANNEL_HEALTH, "자동 감지 상태", "자동 감지가 멈추면 알려드려요", NotificationManager.IMPORTANCE_DEFAULT)
    }

    fun canNotify(context: Context) = Build.VERSION.SDK_INT < 33 ||
        ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

    /** 감지 알림. 누르면 웹앱의 등록 화면(url)이 열리고, 버튼으로 바로 등록하거나 무시할 수 있다. */
    fun showDetected(context: Context, id: Int, title: String, body: String, url: String, label: String, canRegister: Boolean) {
        val b = builder(context, CHANNEL_DETECTED, title, body)
            .setContentIntent(openPath(context, id, url))
        // 금액을 모르는 해외 결제는 앱에서 원화 금액을 입력해야 등록할 수 있다
        if (canRegister) b.addAction(0, "등록", action(context, id, DetectedActionReceiver.ACTION_REGISTER, label))
        b.addAction(0, "수정", openPath(context, id, url))
        b.addAction(0, "무시", action(context, id, DetectedActionReceiver.ACTION_IGNORE, label))
        post(context, null, ID_DETECTED + id, b)
    }

    /** [등록] 버튼의 진행·결과를 같은 알림 자리에 보여준다. done 이면 잠시 뒤 저절로 사라진다. */
    fun showDetectedResult(context: Context, id: Int, title: String, body: String, done: Boolean) {
        val b = builder(context, CHANNEL_DETECTED, title, body)
            .setContentIntent(openPath(context, id, if (done) "/transactions" else "/notifications?detected=$id"))
            .setOnlyAlertOnce(true)
        if (done) b.setTimeoutAfter(RESULT_TIMEOUT_MS)
        post(context, null, ID_DETECTED + id, b)
    }

    fun cancelDetected(context: Context, id: Int) = NotificationManagerCompat.from(context).cancel(ID_DETECTED + id)

    fun showPartner(context: Context, tag: String, title: String, body: String, url: String) =
        post(context, tag, ID_PARTNER, builder(context, CHANNEL_PARTNER, title, body)
            .setContentIntent(openPath(context, tag.hashCode(), url)))

    fun showHealth(context: Context, body: String) {
        val intent = Intent(context, SettingsActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        post(context, null, ID_HEALTH, builder(context, CHANNEL_HEALTH, "결제 자동 감지가 멈춰 있어요", body)
            .setContentIntent(PendingIntent.getActivity(context, 0, intent, IMMUTABLE)))
    }

    private fun builder(context: Context, channel: String, title: String, body: String) =
        NotificationCompat.Builder(context, channel)
            .setSmallIcon(R.drawable.ic_stat_coin)
            .setColor(context.getColor(R.color.brand))
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setAutoCancel(true)
            .setPriority(NotificationCompat.PRIORITY_HIGH)

    private fun openPath(context: Context, requestCode: Int, path: String): PendingIntent =
        PendingIntent.getActivity(context, requestCode, Intent(context, MainActivity::class.java)
            .setAction("open:$path") // 주소가 다르면 서로 다른 PendingIntent 가 되게
            .putExtra(MainActivity.EXTRA_PATH, path)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), IMMUTABLE)

    private fun action(context: Context, id: Int, action: String, label: String): PendingIntent =
        PendingIntent.getBroadcast(context, id, Intent(context, DetectedActionReceiver::class.java)
            .setAction(action)
            .putExtra(DetectedActionReceiver.EXTRA_ID, id)
            .putExtra(DetectedActionReceiver.EXTRA_LABEL, label), IMMUTABLE)

    private fun post(context: Context, tag: String?, id: Int, builder: NotificationCompat.Builder) {
        if (!canNotify(context)) return
        ensureChannels(context)
        NotificationManagerCompat.from(context).notify(tag, id, builder.build())
    }

    private const val IMMUTABLE = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
}
