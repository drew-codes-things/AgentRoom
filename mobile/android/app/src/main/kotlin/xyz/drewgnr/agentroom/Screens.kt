package xyz.drewgnr.agentroom

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.view.View
import android.view.WindowInsets
import android.widget.Toast

const val DESKTOP_APP_PAGE = "https://github.com/drew-codes-things/AgentRoom#the-desktop-app"
const val ORIGINAL_PROJECT_PAGE = "https://github.com/skep13/agent-room"

fun Activity.toast(message: Int) = Toast.makeText(this, message, Toast.LENGTH_LONG).show()

fun Activity.openOutside(address: String) {
    val uri = Uri.parse(address)
    val action = if (uri.scheme.equals("mailto", ignoreCase = true)) Intent.ACTION_SENDTO else Intent.ACTION_VIEW
    try {
        startActivity(Intent(action, uri))
    } catch (_: ActivityNotFoundException) {
        toast(R.string.no_app_for_link)
    }
}

fun Activity.keepClearOfBarsAndKeyboard(root: View) {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return
    @Suppress("DEPRECATION")
    window.setDecorFitsSystemWindows(false)
    root.setOnApplyWindowInsetsListener { view, insets ->
        val taken = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout() or WindowInsets.Type.ime())
        view.setPadding(taken.left, taken.top, taken.right, taken.bottom)
        WindowInsets.CONSUMED
    }
}
