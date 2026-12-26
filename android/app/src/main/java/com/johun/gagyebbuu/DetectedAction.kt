package com.johun.gagyebbuu

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException

/** 감지 알림의 [등록]·[무시] 버튼. 앱을 열지 않고 처리한다. */
class DetectedActionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val id = intent.getIntExtra(EXTRA_ID, 0)
        if (id <= 0) return
        val register = intent.action == ACTION_REGISTER
        val label = intent.getStringExtra(EXTRA_LABEL).orEmpty()
        // 버튼을 두 번 누르지 못하게 먼저 버튼 없는 알림으로 바꾼다
        if (register) Notifier.showDetectedResult(context, id, "등록하는 중이에요", label, done = false)
        else Notifier.cancelDetected(context, id)

        val req = OneTimeWorkRequestBuilder<DetectedActionWorker>()
            .setInputData(workDataOf(EXTRA_ID to id, EXTRA_LABEL to label, KEY_REGISTER to register))
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .build()
        WorkManager.getInstance(context).enqueueUniqueWork("detected-$id", ExistingWorkPolicy.KEEP, req)
    }

    companion object {
        const val ACTION_REGISTER = "com.johun.gagyebbuu.REGISTER"
        const val ACTION_IGNORE = "com.johun.gagyebbuu.IGNORE"
        const val EXTRA_ID = "id"
        const val EXTRA_LABEL = "label"
        const val KEY_REGISTER = "register"
    }
}

class DetectedActionWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {

    override suspend fun doWork(): Result {
        val id = inputData.getInt(DetectedActionReceiver.EXTRA_ID, 0)
        val label = inputData.getString(DetectedActionReceiver.EXTRA_LABEL).orEmpty()
        val register = inputData.getBoolean(DetectedActionReceiver.KEY_REGISTER, false)
        val token = Prefs(applicationContext).token

        val code = try {
            when {
                token == null -> 401
                register -> Api.post("/api/detected/register", token, JSONObject().put("ids", JSONArray().put(id))).first
                else -> Api.post("/api/detected/$id/delete", token, JSONObject()).first
            }
        } catch (e: IOException) {
            0
        }
        val failed = code == 0 || code >= 500
        if (failed && runAttemptCount < MAX_RETRY) return Result.retry()
        if (!register) return Result.success() // 무시하지 못했어도 7일 뒤 저절로 지워진다

        when {
            code in 200..299 -> Notifier.showDetectedResult(applicationContext, id, "가계부에 등록했어요", label, done = true)
            code == 404 -> Notifier.showDetectedResult(applicationContext, id, "이미 처리된 내역이에요", label, done = true)
            code == 401 -> Notifier.showDetectedResult(applicationContext, id, "로그인이 풀려 등록하지 못했어요", "눌러서 다시 로그인해 주세요", done = false)
            else -> Notifier.showDetectedResult(applicationContext, id, "등록하지 못했어요", "눌러서 앱에서 등록해 주세요 · $label", done = false)
        }
        return Result.success()
    }

    companion object {
        private const val MAX_RETRY = 3
    }
}
