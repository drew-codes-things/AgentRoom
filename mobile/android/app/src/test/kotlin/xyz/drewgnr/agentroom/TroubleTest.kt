package xyz.drewgnr.agentroom

import android.webkit.WebViewClient
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class TroubleTest {
    @Test
    fun aServerFaultMeansTheRoomIsDown() {
        for (status in listOf(500, 502, 503, 521, 530)) assertEquals(Trouble.DOWN, Trouble.ofStatus(status, isRoomPage = true))
    }

    @Test
    fun onlyTheRoomPageItselfCanBeMissing() {
        assertEquals(Trouble.NO_ROOM, Trouble.ofStatus(404, isRoomPage = true))
        assertNull(Trouble.ofStatus(404, isRoomPage = false))
    }

    @Test
    fun aCheckBeforeTheRoomStaysVisible() {
        assertNull(Trouble.ofStatus(403, isRoomPage = true))
    }

    @Test
    fun aFailedCertificateIsNotCalledANetworkProblem() {
        assertEquals(Trouble.INSECURE, Trouble.ofLoadError(WebViewClient.ERROR_FAILED_SSL_HANDSHAKE))
        assertEquals(Trouble.UNREACHABLE, Trouble.ofLoadError(WebViewClient.ERROR_HOST_LOOKUP))
    }
}
