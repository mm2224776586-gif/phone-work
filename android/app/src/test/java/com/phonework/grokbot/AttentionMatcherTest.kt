package com.phonework.grokbot

import org.junit.Assert.*
import org.junit.Test

class AttentionMatcherTest {
    @Test fun suggestions() {
        assertTrue(AttentionMatcher.advice("今晚先转账").contains("核实"))
        assertTrue(AttentionMatcher.advice("答辩改期").contains("最新时间"))
        assertTrue(AttentionMatcher.advice("请提交作业").contains("截止"))
    }

    @Test fun explicitFollow() {
        assertEquals(true, AttentionMatcher.match("Alice\n答辩改期", "alice", emptyList()))
        assertEquals(true, AttentionMatcher.match("新邮件", "", emptyList()))
        assertNull(AttentionMatcher.match("无关消息", "答辩", emptyList()))
        assertNull(AttentionMatcher.match("新邮件", null, emptyList()))
    }

    @Test fun privacyAndLegacy() {
        assertNull(AttentionMatcher.match("验证码 123456", "", listOf("验证")))
        assertNull(AttentionMatcher.match("OTP 123456", "", emptyList()))
        assertEquals(false, AttentionMatcher.match("紧急通知", null, listOf("紧急")))
    }
}
