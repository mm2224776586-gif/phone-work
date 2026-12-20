package com.phonework.grokbot.phone

import com.phonework.grokbot.phone.TeachingRules.Decision.*
import org.junit.Assert.*
import org.junit.Test

class TeachingRulesTest {
    @Test fun isduCampusRepairKeepsUserSteps() {
        val recorded = Lesson("one", TeachingRules.ISDU, "i山大",
            listOf(Tap("自习室", ""), Tap("青岛校区振声苑", "")))
        val fixed = recorded.withCampus()
        assertEquals(listOf("自习室", "青岛", "青岛校区振声苑"), fixed.taps.map { it.label })
        assertEquals(fixed, fixed.withCampus())
        assertEquals(2, recorded.taps.size)
        val repeated = fixed.copy(taps = listOf(Tap("青岛", ""), Tap("青岛", "")))
        assertEquals(2, repeated.withCampus().taps.size)
        assertEquals(recorded.taps, recorded.copy(pkg = "other").withCampus().taps)
        assertFalse(TeachingRules.needsTap(true, true))
        assertTrue(TeachingRules.needsTap(true, false))
    }

    @Test fun explicitCommandsOnly() {
        assertEquals("看课表", TeachingRules.command("请帮我执行手机技能： 看课表。"))
        assertEquals("看课表", TeachingRules.command("运行技能，看课表"))
        assertNull(TeachingRules.command("怎么执行技能，看课表"))
        assertNull(TeachingRules.command("看课表"))
        assertFalse("看" in TeachingRules.aliases("查看课表", "看课表"))
        assertEquals(setOf("abc"), TeachingRules.aliases("ABC", "a b c"))
    }

    @Test fun noCredentialOrFinalActionEvenWithApproval() {
        for (label in listOf("短信验证码", "确认挂号", "支 付", "发 送", "13800138000", "立即下单", "Password", "允许访问", "人脸验证", "提交", "删除", "验证码123456", "收款码")) {
            assertFalse(label, TeachingRules.safeLabel(label))
            assertEquals(STOP, TeachingRules.decide(label, 1, 0, 0, false))
        }
        assertTrue(TeachingRules.terminal("医保码"))
        assertTrue(TeachingRules.safeLabel("预约挂号"))
    }

    @Test fun onlyOneVisibleNavigationTargetCanAdvance() {
        assertEquals(CLICK, TeachingRules.decide("我的", 1, 0, 0, false))
        assertEquals(CLICK, TeachingRules.decide("世界时钟", 1, 0, 0, false))
        assertEquals(CLICK, TeachingRules.decide("秒表", 1, 0, 0, false))
        assertEquals(CLICK, TeachingRules.decide("开始", 1, 0, 0, false))
        assertEquals(STOP, TeachingRules.decide("我的", 2, 0, 0, true))
        assertEquals(CLICK, TeachingRules.decide("眼科", 1, 0, 0, false))
        assertEquals(CLICK, TeachingRules.decide("青岛", 1, 0, 0, false))
        assertEquals(WAIT, TeachingRules.decide("眼科", 0, 0, 0, true))
    }

    @Test fun scrollRequiresDemonstrationAndHasABudget() {
        assertEquals(WAIT, TeachingRules.decide("课表", 0, 1, 0, true))
        assertEquals(STOP, TeachingRules.decide("课表", 0, 6, 0, false))
        assertEquals(SCROLL, TeachingRules.decide("课表", 0, 6, 2, true))
        assertEquals(STOP, TeachingRules.decide("课表", 0, 6, 3, true))
    }

    @Test fun aiCannotChangePlanSize() {
        assertTrue(TeachingRules.validPlan(2, listOf("进入我的", "打开课表")))
        assertFalse(TeachingRules.validPlan(1, listOf("进入我的", "点击支付")))
        assertFalse(TeachingRules.validPlan(2, listOf("进入我的")))
        assertFalse(TeachingRules.validPlan(1, listOf(" ")))
    }
}
