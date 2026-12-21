package com.phonework.grokbot

internal object AttentionMatcher {
    private val OTP_PATTERN = Regex(
        "验证码|动态口令|校验码|一次性密码|\\bOTP\\b|verification code|security code",
        RegexOption.IGNORE_CASE
    )

    fun advice(text: String): String = when {
        Regex("转账|汇款|付款码|收款码|借钱|垫付|银行卡|扫码|红包|领奖").containsMatchIn(text) ->
            "涉及钱款或扫码。先用熟悉的电话核实对方身份，别直接付款或提供个人信息。"
        Regex("https?://|下载|安装包|点开链接|登录", RegexOption.IGNORE_CASE).containsMatchIn(text) ->
            "先核实来源，再从官方应用查看。不要在陌生链接里输入账号或密码。"
        Regex("改期|延期|变更|调整|取消|推迟|提前").containsMatchIn(text) ->
            "先核对原安排和最新时间、地点，确认后再更新日历，并告知同行的人。"
        Regex("截止|提交|上交|作业|材料|报名").containsMatchIn(text) ->
            "先确认截止时间、提交入口和材料要求，给自己留出检查时间。"
        Regex("开会|会议|上课|答辩|考试|明天|今晚|[0-9]+[:：点]").containsMatchIn(text) ->
            "核对日期、时间和地点，看看是否和已有安排冲突，再回复能否参加。"
        Regex("文件|附件|文档|表格").containsMatchIn(text) ->
            "先确认文件来源和版本，再问清需要你核对的内容及交付时间。"
        Regex("在吗|在不在|有空吗|方便吗").containsMatchIn(text) ->
            "可以先问清事情和时间。建议回复「在的，具体是什么事？什么时候需要？」"
        Regex("收到|回复|确认|请问|[?？]").containsMatchIn(text) ->
            "对方可能在等你答复。先回应已看到，再说明哪些细节还需要确认。"
        else -> "先打开原对话查看上下文。通知可能只显示部分内容，确认是否需要你处理或回复。"
    }

    // true: explicit follow, false: legacy keyword guard, null: ignore
    fun match(text: String, filter: String?, legacy: List<String>): Boolean? {
        if (text.isBlank() || OTP_PATTERN.containsMatchIn(text)) return null
        if (filter != null && text.contains(filter, ignoreCase = true)) return true
        if (legacy.any { text.contains(it, ignoreCase = true) }) return false
        return null
    }
}
