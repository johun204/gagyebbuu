package com.johun.gagyebbuu

import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/** 가계쀼 서버 호출. (상태 코드, 응답 JSON) 을 돌려주고, 연결 문제는 IOException 으로 던진다. */
object Api {
    fun post(path: String, token: String, payload: JSONObject): Pair<Int, JSONObject> {
        val conn = URL(BuildConfig.BASE_URL + path).openConnection() as HttpURLConnection
        try {
            conn.requestMethod = "POST"
            conn.connectTimeout = 15_000
            conn.readTimeout = 20_000
            conn.doOutput = true
            conn.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            conn.setRequestProperty("Accept", "application/json")
            conn.setRequestProperty("X-Requested-With", "XMLHttpRequest")
            conn.setRequestProperty("Authorization", "Bearer $token")
            conn.outputStream.use { it.write(payload.toString().toByteArray(Charsets.UTF_8)) }
            val code = conn.responseCode
            val stream = if (code < 400) conn.inputStream else conn.errorStream
            val text = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
            val json = try { JSONObject(text) } catch (e: Exception) { JSONObject() }
            return code to json
        } finally {
            conn.disconnect()
        }
    }
}
