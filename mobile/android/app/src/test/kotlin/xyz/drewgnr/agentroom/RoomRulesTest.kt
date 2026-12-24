package xyz.drewgnr.agentroom

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class RoomRulesTest {
    private val room = "https://room.example.net"

    private fun answer(kind: String, input: String): String = when (kind) {
        "address" -> when (val result = RoomRules.readAddress(input)) {
            is AddressResult.Valid -> result.room
            is AddressResult.Invalid -> result.problem.name
        }
        "page" -> RoomRules.decide(input, room, LinkSource.TAPPED).name
        "moved" -> RoomRules.decide(input, room, LinkSource.MOVED).name
        "frame" -> RoomRules.decide(input, room, LinkSource.FRAME).name
        "link" -> RoomRules.readLink(input)?.url ?: "NONE"
        "file" -> if (RoomRules.isForComputer(input)) "COMPUTER" else "PHONE"
        else -> error("unknown kind $kind")
    }

    @Test
    fun everySharedCaseHolds() {
        val cases = File(System.getProperty("addressCases").orEmpty()).readLines().filter { it.isNotEmpty() }.map { it.split("\t") }
        assertTrue(cases.size > 100)
        val wrong = cases.filter { (kind, input, expected) -> answer(kind, input) != expected }.map { (kind, input, expected) ->
            "$kind [$input] gave ${answer(kind, input)}, not $expected"
        }
        assertEquals(emptyList(), wrong)
    }

    @Test
    fun theStartingRoomIsAValidAddress() {
        assertEquals(AddressResult.Valid(RoomRules.DEFAULT_ROOM), RoomRules.readAddress(RoomRules.DEFAULT_ROOM))
    }

    @Test
    fun aLinkNamesItsOwnRoom() {
        assertEquals("https://other.example.net", RoomRules.readLink("https://other.example.net/room#invite=abc")?.room)
    }

    @Test
    fun onlyFilesMadeByTheRoomItselfAreRead() {
        assertTrue(RoomRules.isFileOf(room, "blob:https://room.example.net/1234"))
        assertFalse(RoomRules.isFileOf(room, "blob:null/1234"))
        assertFalse(RoomRules.isFileOf(room, "blob:https://room.example.net.evil.test/1234"))
        assertFalse(RoomRules.isFileOf(room, "https://room.example.net/1234"))
    }
}
