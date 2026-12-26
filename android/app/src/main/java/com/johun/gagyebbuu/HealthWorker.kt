package com.johun.gagyebbuu

import android.content.ComponentName
import android.content.Context
import android.service.notification.NotificationListenerService
import androidx.core.app.NotificationManagerCompat
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import java.util.concurrent.TimeUnit

/**
 * 하루에 한 번 자동 감지와 푸시 등록이 살아 있는지 확인한다.
 * 알림 접근 권한이 꺼지거나 로그인이 풀리면 아무 표시 없이 감지가 멈추므로, 멈춘 것을 알게 되면 한 번 알린다.
 */
class HealthWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {

    override suspend fun doWork(): Result {
        val ctx = applicationContext
        val prefs = Prefs(ctx)
        PushSyncWorker.schedule(ctx) // 서버에서 구독이 지워졌더라도 하루 안에 다시 등록된다

        val listening = isListenerEnabled(ctx)
        if (listening) NotificationListenerService.requestRebind(ComponentName(ctx, TxListenerService::class.java))

        val problem = when {
            prefs.watchedPackages.isEmpty() -> null // 자동 감지를 쓰지 않는다
            !listening -> "알림 접근 권한이 꺼져 있어요. 눌러서 다시 켜 주세요."
            prefs.token == null -> "로그인이 풀려 있어요. 가계쀼 앱을 열어 다시 로그인해 주세요."
            else -> null
        }
        if (problem != null && !prefs.healthWarned) Notifier.showHealth(ctx, problem)
        prefs.healthWarned = problem != null
        return Result.success()
    }

    companion object {
        fun isListenerEnabled(context: Context) =
            NotificationManagerCompat.getEnabledListenerPackages(context).contains(context.packageName)

        fun schedule(context: Context) {
            WorkManager.getInstance(context).enqueueUniquePeriodicWork("health", ExistingPeriodicWorkPolicy.KEEP,
                PeriodicWorkRequestBuilder<HealthWorker>(1, TimeUnit.DAYS).build())
        }
    }
}
