package xyz.drewgnr.agentroom

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.view.View
import android.webkit.CookieManager
import android.webkit.WebStorage
import android.widget.EditText
import android.widget.TextView

class SettingsActivity : Activity() {
    private lateinit var store: RoomStore
    private var isCleared = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        store = RoomStore(this)
        setContentView(R.layout.activity_settings)
        keepClearOfBarsAndKeyboard(findViewById(R.id.root))
        if (savedInstanceState?.getBoolean(CLEARED) == true) rememberCleared()
        showRoom(isFirstTime = savedInstanceState == null)
        showAbout()
        onTap(R.id.back) { finish() }
        onTap(R.id.invite_open) { openInvite() }
        onTap(R.id.room_use) { useTypedRoom() }
        onTap(R.id.room_default) { useRoom(RoomRules.DEFAULT_ROOM) }
        onTap(R.id.desktop_app) { openOutside(DESKTOP_APP_PAGE) }
        onTap(R.id.data_clear) { askToClear() }
        onTap(R.id.about_original) { openOutside(ORIGINAL_PROJECT_PAGE) }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putBoolean(CLEARED, isCleared)
    }

    private fun onTap(id: Int, action: () -> Unit) = findViewById<View>(id).setOnClickListener { action() }

    private fun typedText(id: Int) = findViewById<EditText>(id).text.toString()

    private fun showRoom(isFirstTime: Boolean) {
        if (isFirstTime) findViewById<EditText>(R.id.address).setText(store.room)
        findViewById<TextView>(R.id.room_default).apply {
            text = getString(R.string.room_default, RoomRules.DEFAULT_ROOM.removePrefix("https://"))
            visibility = if (store.room == RoomRules.DEFAULT_ROOM) View.GONE else View.VISIBLE
        }
    }

    private fun showAbout() {
        findViewById<TextView>(R.id.about_version).text = getString(R.string.about_version, BuildConfig.VERSION_NAME)
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) return
        findViewById<View>(R.id.links_open_here).visibility = View.VISIBLE
        onTap(R.id.links_open_here) {
            startActivity(Intent(Settings.ACTION_APP_OPEN_BY_DEFAULT_SETTINGS, Uri.parse("package:$packageName")))
        }
    }

    private fun openInvite() {
        val link = typedText(R.id.invite)
        if (RoomRules.readLink(link) == null) {
            findViewById<View>(R.id.invite_problem).visibility = View.VISIBLE
            return
        }
        setResult(RESULT_OK, answer().putExtra(LINK, link))
        finish()
    }

    private fun useTypedRoom() {
        when (val result = RoomRules.readAddress(typedText(R.id.address))) {
            is AddressResult.Valid -> useRoom(result.room)
            is AddressResult.Invalid -> findViewById<TextView>(R.id.address_problem).apply {
                setText(messageFor(result.problem))
                visibility = View.VISIBLE
            }
        }
    }

    private fun messageFor(problem: AddressProblem) = when (problem) {
        AddressProblem.EMPTY -> R.string.address_empty
        AddressProblem.NOT_HTTPS -> R.string.address_not_https
        AddressProblem.BAD_NAME -> R.string.address_bad_name
        AddressProblem.HAS_USERNAME -> R.string.address_has_username
    }

    private fun useRoom(room: String) {
        store.room = room
        finish()
    }

    private fun askToClear() {
        AlertDialog.Builder(this)
            .setMessage(R.string.data_question)
            .setNegativeButton(R.string.cancel, null)
            .setPositiveButton(R.string.data_clear) { _, _ -> clearData() }
            .show()
    }

    private fun clearData() {
        CookieManager.getInstance().apply {
            removeAllCookies(null)
            flush()
        }
        WebStorage.getInstance().deleteAllData()
        rememberCleared()
        toast(R.string.data_cleared)
    }

    private fun rememberCleared() {
        isCleared = true
        setResult(RESULT_OK, answer())
    }

    private fun answer() = Intent().putExtra(CLEARED, isCleared)

    companion object {
        const val LINK = "link"
        const val CLEARED = "cleared"
    }
}
