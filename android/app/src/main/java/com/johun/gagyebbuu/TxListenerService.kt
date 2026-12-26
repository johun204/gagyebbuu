package com.johun.gagyebbuu

import android.app.Notification
import android.content.ComponentName
import android.content.pm.PackageManager
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import android.util.Log
import org.json.JSONObject
import java.time.Instant
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.concurrent.Executors

/**
 * 사용자가 고른 앱(문자, 카드앱 등)의 알림을 읽어 입출금 내역인지 기기에서 해석하고(TxParser),
 * 거래로 판단된 것만 서버로 보낸다. 그 밖의 알림은 기기 밖으로 나가지 않는다.
 *
 * onNotificationPosted 는 시스템(메인) 스레드에서 불린다. 여기서 SharedPreferences 를 읽고
 * 정규식 해석까지 하면 알림이 몰릴 때 화면이 멈출 수 있으므로(ANR), 알림에서 글자만 뽑아 두고
 * 나머지(Prefs 로드·해석·대기열 저장)는 작업 스레드 하나에서 차례로 처리한다.
 */
class TxListenerService : NotificationListenerService() {

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        if (sbn.packageName == packageName) return
        val n = sbn.notification ?: return
        if (n.flags and Notification.FLAG_GROUP_SUMMARY != 0) return

        val extras = n.extras
        val title = extras.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty()
        val text = (extras.getCharSequence(Notification.EXTRA_BIG_TEXT)
            ?: extras.getCharSequence(Notification.EXTRA_TEXT))?.toString().orEmpty()
        val pkg = sbn.packageName
        val postTime = sbn.postTime

        WORK.submit { handle(pkg, title, text, postTime) }
    }

    /** 시스템이 연결을 끊는 일이 있다(앱 업데이트·메모리 부족). 다시 붙지 않으면 감지가 조용히 멈춘다. */
    override fun onListenerDisconnected() = requestRebind(ComponentName(this, TxListenerService::class.java))

    /** 작업 스레드에서 부른다. 어떤 오류가 나도 알림 수신 서비스가 죽지 않게 한다. */
    private fun handle(pkg: String, title: String, text: String, postTime: Long) {
        try {
            val prefs = Prefs(this)
            if (pkg !in prefs.watchedPackages) return
            val all = "$title\n$text"

            // 서버의 날짜 계산과 맞도록 받은 시각을 한국 시간으로 바꿔 해석한다
            val postedAt = LocalDateTime.ofInstant(Instant.ofEpochMilli(postTime), SEOUL)
            val parsed = try {
                TxParser.parse(title, text, postedAt)
            } catch (e: Exception) {
                null
            }
            if (parsed == null || parsed.amount > TxParser.MAX_AMOUNT) return
            if (prefs.seenRecently("$pkg|${all.hashCode()}", System.currentTimeMillis())) return

            val label = try {
                packageManager.getApplicationLabel(packageManager.getApplicationInfo(pkg, 0)).toString()
            } catch (e: PackageManager.NameNotFoundException) {
                pkg
            }
            prefs.enqueue(JSONObject().apply {
                put("qid", "$postTime|${all.hashCode()}")
                put("package", pkg)
                put("app_label", label)
                put("title", title)
                put("text", text)
                put("posted_at", postTime)
                put("parsed", JSONObject().apply {
                    put("tx_type", parsed.txType)
                    put("amount", parsed.amount)
                    put("title", parsed.title)
                    put("datetime", parsed.datetime.format(ISO_SECONDS))
                })
            })
            prefs.lastDetectedAt = postTime
            UploadWorker.schedule(this)
        } catch (e: Exception) {
            Log.w(TAG, "알림 처리 실패: $pkg", e)
        }
    }

    companion object {
        private const val TAG = "TxListenerService"
        private val SEOUL = ZoneId.of("Asia/Seoul")
        private val ISO_SECONDS = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss")
        // 알림은 순서대로 처리해야 중복 판정(seenRecently)과 대기열이 꼬이지 않는다 → 스레드 하나
        private val WORK = Executors.newSingleThreadExecutor { r ->
            Thread(r, "gagyebbuu-tx").apply { isDaemon = true }
        }
    }
}
