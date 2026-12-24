package xyz.drewgnr.agentroom

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class PageProgressTest {
    private val progress = PageProgress()

    @Test
    fun aRedirectElsewhereAfterAFailureIsSaid() {
        progress.finish()
        progress.fail(Trouble.DOWN)
        progress.load()
        assertFalse(progress.isRoomOnShow)
    }

    @Test
    fun aRefusedAddressLeavesTheOpenRoomOnShow() {
        progress.finish()
        progress.load()
        assertTrue(progress.isRoomOnShow)
    }

    @Test
    fun aFailedPageIsNotTheRoomWhenItFinishes() {
        progress.fail(Trouble.DOWN)
        assertFalse(progress.finish())
        assertEquals(Trouble.DOWN, progress.trouble)
        assertFalse(progress.isRoomOnShow)
    }

    @Test
    fun aGoodPageAfterAFailureIsTheRoomAgain() {
        progress.fail(Trouble.DOWN)
        progress.load()
        assertTrue(progress.finish())
        assertNull(progress.trouble)
        assertTrue(progress.isRoomOnShow)
    }

    @Test
    fun anotherRoomStartsWithNothingOnShow() {
        progress.finish()
        progress.startOver()
        assertFalse(progress.isRoomOnShow)
    }
}
