package com.johun.gagyebbuu

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject

/**
 * 로그인 토큰, 읽을 앱 목록, 서버로 보낼 감지 내역 대기열을 저장한다.
 *
 * 대기열은 JSON 문자열 하나로 저장돼 있다. 매번 JSONArray 로 다시 파싱하면 최대 200건에서
 * 제곱으로 느려지므로(알림이 몰릴 때), 마지막으로 읽은 문자열과 파싱 결과를 기억해 두고
 * 문자열이 그대로면 다시 파싱하지 않는다.
 */
class Prefs(context: Context) {
    private val sp = context.applicationContext.getSharedPreferences("gagyebbuu", Context.MODE_PRIVATE)

    /** 웹앱의 로그인 토큰(jwt_token). MainActivity 가 웹 화면에서 옮겨 온다. */
    var token: String?
        get() = sp.getString("token", null)
        set(v) = sp.edit().putString("token", v).apply()

    /** 상대방 활동 푸시를 받을지 (웹 설정 화면의 '푸시 알림' 스위치) */
    var partnerPush: Boolean
        get() = sp.getBoolean("partner_push", true)
        set(v) = sp.edit().putBoolean("partner_push", v).apply()

    /** 마지막으로 입출금을 감지한 시각 (0 = 없음) */
    var lastDetectedAt: Long
        get() = sp.getLong("last_detected_at", 0)
        set(v) = sp.edit().putLong("last_detected_at", v).apply()

    /** 자동 감지가 멈췄다고 이미 알렸는지 (같은 문제를 매일 알리지 않게) */
    var healthWarned: Boolean
        get() = sp.getBoolean("health_warned", false)
        set(v) = sp.edit().putBoolean("health_warned", v).apply()

    var watchedPackages: Set<String>
        get() = sp.getStringSet("watched", emptySet())!!.toSet()
        set(v) = sp.edit().putStringSet("watched", v).apply()

    var introShown: Boolean
        get() = sp.getBoolean("intro_shown", false)
        set(v) = sp.edit().putBoolean("intro_shown", v).apply()

    fun enqueue(item: JSONObject) = synchronized(LOCK) {
        val q = cachedQueue()
        q.put(item)
        // 너무 오래 오프라인이어도 무한히 쌓이지 않게 최근 200건만 유지
        if (q.length() > MAX_QUEUE) {
            val trimmed = JSONArray()
            for (i in q.length() - MAX_QUEUE until q.length()) trimmed.put(q.get(i))
            store(trimmed)
        } else {
            store(q)
        }
    }

    /** 대기열의 복사본. 다른 스레드(알림 수신)가 그 사이에 넣어도 안전하도록 사본을 준다. */
    fun queue(): JSONArray = synchronized(LOCK) { JSONArray(cachedQueue().toString()) }

    /** 처리한 항목(posted_at+key 로 식별)을 대기열에서 뺀다. */
    fun removeFromQueue(done: Set<String>) = synchronized(LOCK) {
        if (done.isEmpty()) return@synchronized
        val q = cachedQueue()
        val rest = JSONArray()
        for (i in 0 until q.length()) {
            val o = q.getJSONObject(i)
            if (o.optString("qid") !in done) rest.put(o)
        }
        if (rest.length() != q.length()) store(rest)
    }

    /** 같은 알림이 갱신되며 여러 번 올라오는 것을 걸러내기 위한 최근 본 알림 지문. */
    fun seenRecently(fingerprint: String, now: Long): Boolean = synchronized(LOCK) {
        val seen = JSONObject(sp.getString("seen", "{}"))
        val cutoff = now - SEEN_WINDOW_MS
        val keep = JSONObject()
        seen.keys().forEach { k -> if (seen.optLong(k) >= cutoff) keep.put(k, seen.getLong(k)) }
        val hit = keep.has(fingerprint)
        keep.put(fingerprint, now)
        sp.edit().putString("seen", keep.toString()).apply()
        hit
    }

    // ---- 대기열 캐시 (문자열이 바뀌었을 때만 다시 파싱) ----
    private fun cachedQueue(): JSONArray {
        val raw = sp.getString(KEY_QUEUE, null)
        val cached = queueCache
        if (cached != null && raw == queueCacheRaw) return cached
        val arr = if (raw.isNullOrEmpty()) JSONArray() else JSONArray(raw)
        queueCache = arr
        queueCacheRaw = raw
        return arr
    }

    private fun store(arr: JSONArray) {
        val text = arr.toString()
        sp.edit().putString(KEY_QUEUE, text).apply()
        queueCache = arr
        queueCacheRaw = text
    }

    companion object {
        // 알림 수신(리스너)·업로드(워커)가 각자 Prefs 를 만들어 쓰므로 인스턴스가 아닌 공용 잠금을 쓴다
        private val LOCK = Any()
        private const val KEY_QUEUE = "queue"
        private const val MAX_QUEUE = 200
        private const val SEEN_WINDOW_MS = 24 * 60 * 60 * 1000L
        private var queueCache: JSONArray? = null
        private var queueCacheRaw: String? = null
    }
}
