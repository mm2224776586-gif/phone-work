package com.phonework.grokbot.phone

/** Only an explicit command can start a demonstration. Never fuzzy-match device actions. */
internal object TeachingRules {
    const val ISDU = "cn.sduonline.isdu"
    val campuses = setOf("中心", "洪家楼", "趵突泉", "软件园", "兴隆山", "千佛山", "青岛", "威海")
    fun campusFor(label: String): String? =
        label.substringBefore("校区").takeIf { it in campuses && label.substringAfter("校区", "").isNotBlank() && safeLabel(label) }

    private val prefix = Regex("^(?:请|麻烦)?(?:帮我)?(?:执行|运行|调用)(?:手机)?技能")
    private val punctuation = Regex("[\\s，。！？、：,.!?:「」“”]")
    fun key(value: String) = value.replace(punctuation, "").lowercase()
    fun command(text: String): String? {
        val normalized = key(text)
        return prefix.find(normalized)?.let { normalized.removePrefix(it.value) }
    }

    private val privateLabel = Regex(
        "付费|订购|扣款|转款|签约|下单|预约提交|立即预约|汇款|重置|卸载|清除|永久|密码|口令|验证码|登录|登陆|注册|人脸|指纹|身份|银行卡|证件|手机号|验证码|实名|授权|隐私|条款|同意|权限|允许|拒绝|开启|关闭|切换账号|退出|注销|支付|付款|收款|转账|充值|提现|扣费|购买|下单|结算|结账|订单提交|提交|确认|确定|立即|预约成功|挂号成功|取消|删除|移除|清空|保存|修改|编辑|绑定|解除|发送|分享|发布|拨打|呼叫|添加|安装|下载|上传|复制|领取|开通|订阅|续费|验证|动态码|二维码|条形码|\\d{3}|https?|www\\.|@|[\\r\\n]|" +
            "password|passcode|login|sign in|verify|submit|confirm|allow|accept|agree|delete|remove|purchase|pay|transfer|checkout|buy|send|share|call|install|subscribe|save|cancel|^ok$",
        RegexOption.IGNORE_CASE
    )
    fun safeLabel(text: String) = text.length in 1..24 && !privateLabel.containsMatchIn(text) &&
        !privateLabel.containsMatchIn(key(text)) && (text.any { it.isLetter() } || text in setOf("+", "−", "-", "×", "÷", "=", "＋", "－", "…", "✓"))

    fun terminal(label: String) = label in setOf("医保码", "医保电子凭证", "乘车码")

    fun needsTap(wanted: Boolean?, current: Boolean?) = wanted == null || wanted != current

    enum class Decision { STOP, WAIT, SCROLL, CLICK }

    fun decide(label: String, matches: Int, retry: Int, scrolls: Int, canScroll: Boolean): Decision = when {
        !safeLabel(label) || matches > 1 -> Decision.STOP
        matches == 1 -> Decision.CLICK
        retry < 6 -> Decision.WAIT
        canScroll && scrolls < 3 -> Decision.SCROLL
        else -> Decision.STOP
    }

    fun aliases(name: String, alias: String) = listOf(name, alias).map(::key).filter { it.isNotBlank() }.toSet()

    /** Model annotations can describe the sequence but cannot insert, reorder or execute actions. */
    fun validPlan(expected: Int, descriptions: List<String>): Boolean =
        expected in 1..24 && descriptions.size == expected && descriptions.all { it.isNotBlank() && it.length <= 48 }
}
