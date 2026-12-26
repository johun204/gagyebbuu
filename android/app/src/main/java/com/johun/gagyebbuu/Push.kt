package com.johun.gagyebbuu

import android.content.Context
import android.util.Log
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.google.android.gms.tasks.Tasks
import com.google.firebase.FirebaseApp
import com.google.firebase.messaging.FirebaseMessaging
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.ExecutionException

/** 상대방 활동 푸시(FCM). 앱이 꺼져 있을 때는 시스템이 알림을 직접 띄우므로 여기까지 오지 않는다. */
class PushService : FirebaseMessagingService() {

    /** 앱을 보고 있는 동안 온 푸시는 시스템이 띄워 주지 않아 직접 띄운다. */
    override fun onMessageReceived(message: RemoteMessage) {
        val n = message.notification ?: return
        Notifier.showPartner(this, message.messageId.orEmpty(), n.title.orEmpty(), n.body.orEmpty(),
            message.data[MainActivity.EXTRA_PATH] ?: "/home")
    }

    override fun onNewToken(token: String) = PushSyncWorker.schedule(this)
}

/**
 * 이 기기의 푸시 등록을 지금 상태(로그인 여부, 설정의 푸시 알림 스위치)에 맞춘다.
 * 켜져 있으면 FCM 토큰을 서버에 등록하고, 꺼졌거나 로그아웃했으면 토큰을 없앤다.
 * 없앤 토큰은 서버가 다음에 보낼 때 UNREGISTERED 응답을 받고 알아서 지운다.
 *
 * getToken/deleteToken 은 새 방식(register, FID)이 나오며 deprecated 표시가 붙었지만 계속 지원되고, 결과를 바로 받을 수 있어
 * 이쪽이 단순하다. 종료가 예고되면 register()/onRegistered() 로 옮긴다.
 */
class PushSyncWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {

    override suspend fun doWork(): Result {
        if (FirebaseApp.getApps(applicationContext).isEmpty()) {
            Log.w("PushSyncWorker", "google-services.json 없이 빌드돼 푸시를 쓸 수 없다")
            return Result.success()
        }
        val prefs = Prefs(applicationContext)
        val login = prefs.token
        return try {
            if (login == null || !prefs.partnerPush) {
                Tasks.await(FirebaseMessaging.getInstance().deleteToken())
                return Result.success()
            }
            val fcmToken = Tasks.await(FirebaseMessaging.getInstance().token)
            val (code, _) = Api.post("/api/push/subscribe", login, JSONObject().put("fcm_token", fcmToken))
            when {
                code == 401 -> { prefs.token = null; Result.success() } // 다시 로그인하면 등록한다
                code >= 500 -> Result.retry()
                else -> Result.success()
            }
        } catch (e: IOException) {
            Result.retry()
        } catch (e: ExecutionException) { // 구글 서비스에 연결하지 못함
            Log.w("PushSyncWorker", "FCM 토큰 처리 실패", e)
            Result.retry()
        }
    }

    companion object {
        fun schedule(context: Context) {
            val req = OneTimeWorkRequestBuilder<PushSyncWorker>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork("push-sync", ExistingWorkPolicy.APPEND_OR_REPLACE, req)
        }
    }
}
