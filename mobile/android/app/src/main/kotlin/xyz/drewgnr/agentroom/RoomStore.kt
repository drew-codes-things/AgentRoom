package xyz.drewgnr.agentroom

import android.content.Context

class RoomStore(context: Context) {
    private val saved = context.getSharedPreferences("room", Context.MODE_PRIVATE)

    var room: String
        get() = (RoomRules.readAddress(saved.getString(ROOM, null).orEmpty()) as? AddressResult.Valid)?.room ?: RoomRules.DEFAULT_ROOM
        set(value) = saved.edit().putString(ROOM, value).apply()

    private companion object {
        const val ROOM = "address"
    }
}
