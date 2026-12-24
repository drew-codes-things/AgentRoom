package xyz.drewgnr.agentroom

import android.webkit.WebViewClient
import java.net.HttpURLConnection

enum class Trouble(val title: Int, val message: Int) {
    UNREACHABLE(R.string.trouble_unreachable_title, R.string.trouble_unreachable),
    DOWN(R.string.trouble_down_title, R.string.trouble_down),
    INSECURE(R.string.trouble_insecure_title, R.string.trouble_insecure),
    NO_ROOM(R.string.trouble_no_room_title, R.string.trouble_no_room),
    MOVED(R.string.trouble_moved_title, R.string.trouble_moved),
    STOPPED(R.string.trouble_stopped_title, R.string.trouble_stopped);

    companion object {
        fun ofLoadError(code: Int) = if (code == WebViewClient.ERROR_FAILED_SSL_HANDSHAKE) INSECURE else UNREACHABLE

        fun ofStatus(status: Int, isRoomPage: Boolean) = when {
            status >= HttpURLConnection.HTTP_INTERNAL_ERROR -> DOWN
            status == HttpURLConnection.HTTP_NOT_FOUND && isRoomPage -> NO_ROOM
            else -> null
        }
    }
}
