package com.phonework.grokbot.phone

import org.json.JSONArray
import org.json.JSONObject
import java.net.URL
import javax.net.ssl.HttpsURLConnection

internal object ModelJson {
    fun ask(cfg: com.phonework.l2.L2ApiConfig, model: String, messages: JSONArray, timeout: Int = 65000): JSONObject {
        val request = JSONObject().put("model", model).put("messages", messages).put("temperature", 0)
            .put("max_tokens", 4096)
        if (URL(cfg.chatCompletionsUrl()).host.equals("api.deepseek.com", ignoreCase = true)) {
            request.put("response_format", JSONObject().put("type", "json_object"))
            if (model == "deepseek-flash") request.put("thinking", JSONObject().put("type", "disabled"))
        }
        val body = request.toString()
        val conn = URL(cfg.chatCompletionsUrl()).openConnection() as HttpsURLConnection
        try {
            conn.instanceFollowRedirects = false
            conn.connectTimeout = 8000
            conn.readTimeout = timeout
            conn.requestMethod = "POST"
            conn.doOutput = true
            conn.setRequestProperty("Authorization", "Bearer " + cfg.apiKey)
            conn.setRequestProperty("Content-Type", "application/json")
            conn.outputStream.use { it.write(body.toByteArray()) }
            check(conn.responseCode in 200..299) { "模型请求失败（HTTP ${conn.responseCode}），请检查 L2 配置" }
            val result = conn.inputStream.bufferedReader().use { it.readText() }
            val choice = JSONObject(result).optJSONArray("choices")?.optJSONObject(0)
                ?: error("模型没有返回可用结果，请检查手机 L2 配置")
            check(choice.optString("finish_reason") != "length") { "模型回复超长被截断，请精简文字或手动填写" }
            val text = choice.optJSONObject("message")?.optString("content").orEmpty()
            val start = text.indexOf('{')
            val end = text.lastIndexOf('}')
            check(start >= 0 && end > start) { "模型没有返回完整 JSON，请重试" }
            return JSONObject(text.substring(start, end + 1))
        } finally {
            conn.disconnect()
        }
    }
}
