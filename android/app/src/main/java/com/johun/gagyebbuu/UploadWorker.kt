package com.johun.gagyebbuu

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import org.json.JSONObject
import java.io.IOException

/** 대기열의 감지 내역(기기에서 거래로 해석된 알림)을 서버(/api/detected)로 보낸다. 네트워크가 없으면 연결될 때까지 기다렸다가 보낸다. */
class UploadWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {

    override suspend fun doWork(): Result {
        val prefs = Prefs(applicationContext)
        val token = prefs.token ?: return Result.success() // 다시 로그인하면 MainActivity 가 예약한다
        val queue = prefs.queue()
        val done = mutableSetOf<String>()
        val expire = System.currentTimeMillis() - 7L * 24 * 60 * 60 * 1000

        try {
            for (i in 0 until queue.length()) {
                val item = queue.getJSONObject(i)
                val qid = item.optString("qid")
                if (item.optLong("posted_at") < expire) { done += qid; continue }

                val (code, body) = Api.post("/api/detected", token, JSONObject(item.toString()).apply { remove("qid") })
                when {
                    code in 200..299 -> {
                        done += qid
                        body.optJSONObject("notify")?.let {
                            val parsed = item.optJSONObject("parsed")
                            val amount = parsed?.optLong("amount") ?: 0
                            Notifier.showDetected(applicationContext, body.optInt("id"),
                                it.optString("title"), it.optString("body"), it.optString("url"),
                                label = "%,d원 · %s".format(amount, parsed?.optString("title").orEmpty().ifEmpty { item.optString("app_label") }),
                                canRegister = amount > 0)
                        }
                    }
                    code == 401 -> { prefs.token = null; break } // 다시 로그인하면 이어서 보낸다
                    code in 400..499 -> done += qid // 잘못된 항목은 버린다
                    else -> { prefs.removeFromQueue(done); return Result.retry() }
                }
            }
        } catch (e: IOException) {
            prefs.removeFromQueue(done)
            return Result.retry()
        }
        prefs.removeFromQueue(done)
        return Result.success()
    }

    companion object {
        fun schedule(context: Context) {
            val req = OneTimeWorkRequestBuilder<UploadWorker>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork("upload", ExistingWorkPolicy.APPEND_OR_REPLACE, req)
        }
    }
}
