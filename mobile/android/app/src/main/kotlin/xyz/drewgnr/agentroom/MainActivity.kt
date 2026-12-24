package xyz.drewgnr.agentroom

import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.app.DownloadManager
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.res.Configuration
import android.net.Uri
import android.net.http.SslError
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsetsController
import android.webkit.CookieManager
import android.webkit.JsPromptResult
import android.webkit.JsResult
import android.webkit.RenderProcessGoneDetail
import android.webkit.SslErrorHandler
import android.webkit.URLUtil
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.FrameLayout
import android.widget.PopupMenu
import android.widget.TextView
import java.io.IOException

class MainActivity : Activity() {
    private lateinit var store: RoomStore
    private lateinit var page: WebView
    private lateinit var room: String
    private lateinit var wantedPage: String
    private val progress = PageProgress()
    private var isNight = false
    private var fileToSave: PageFile? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        store = RoomStore(this)
        isNight = isNight(resources.configuration)
        page = newPage()
        showScreen()
        enterRoom()
        if (savedInstanceState == null && !isFromRecents(intent)) openLinkOf(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        openLinkOf(intent)
    }

    override fun onResume() {
        super.onResume()
        page.onResume()
    }

    override fun onPause() {
        page.onPause()
        CookieManager.getInstance().flush()
        super.onPause()
    }

    override fun onDestroy() {
        discardPage()
        super.onDestroy()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        if (isNight(newConfig) == isNight) return
        isNight = !isNight
        showScreen()
    }

    @Deprecated("Back on API 29 to 35 arrives here")
    override fun onBackPressed() {
        if (page.canGoBack()) {
            forgetTrouble()
            page.goBack()
        } else {
            @Suppress("DEPRECATION")
            super.onBackPressed()
        }
    }

    @Deprecated("The platform's own way without a library")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        when (requestCode) {
            SETTINGS_REQUEST -> leaveSettings(data)
            SAVE_REQUEST -> writeFile(data?.data)
            else -> @Suppress("DEPRECATION") super.onActivityResult(requestCode, resultCode, data)
        }
    }

    private fun isNight(configuration: Configuration) =
        configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES

    private fun isFromRecents(intent: Intent) = intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY != 0

    private fun showScreen() {
        (page.parent as? ViewGroup)?.removeView(page)
        setContentView(R.layout.activity_main)
        keepClearOfBarsAndKeyboard(findViewById(R.id.root))
        colourSystemBars()
        findViewById<FrameLayout>(R.id.page_holder).addView(page, 0)
        findViewById<Button>(R.id.menu).setOnClickListener { showMenu(it) }
        findViewById<Button>(R.id.retry).setOnClickListener { load(wantedPage) }
        findViewById<Button>(R.id.trouble_settings).setOnClickListener { openSettings() }
        if (::room.isInitialized) showRoomName()
        showProgress()
    }

    private fun colourSystemBars() {
        val background = getColor(R.color.background)
        window.decorView.setBackgroundColor(background)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val dark = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
            window.insetsController?.setSystemBarsAppearance(if (isNight) 0 else dark, dark)
        } else {
            @Suppress("DEPRECATION")
            window.decorView.systemUiVisibility = if (isNight) 0 else View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR or View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR
        }
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.VANILLA_ICE_CREAM) {
            @Suppress("DEPRECATION")
            window.statusBarColor = background
            @Suppress("DEPRECATION")
            window.navigationBarColor = background
        }
    }

    private fun showRoomName() {
        val name = room.removePrefix("https://")
        findViewById<TextView>(R.id.room_name).apply {
            text = name
            contentDescription = getString(R.string.room_shown, name)
        }
    }

    private fun showMenu(anchor: View) {
        PopupMenu(this, anchor).apply {
            menu.add(R.string.reload).setOnMenuItemClickListener { reload() }
            menu.add(R.string.settings).setOnMenuItemClickListener { openSettings() }
            show()
        }
    }

    private fun reload(): Boolean {
        if (progress.trouble == null) page.reload() else load(wantedPage)
        return true
    }

    private fun openSettings(): Boolean {
        @Suppress("DEPRECATION")
        startActivityForResult(Intent(this, SettingsActivity::class.java), SETTINGS_REQUEST)
        return true
    }

    private fun leaveSettings(answer: Intent?) {
        val link = answer?.getStringExtra(SettingsActivity.LINK)?.let { RoomRules.readLink(it) }
        val isCleared = answer?.getBooleanExtra(SettingsActivity.CLEARED, false) == true
        if (isCleared) page.clearCache(true)
        if (isCleared || store.room != room) startOver()
        if (link != null) open(link)
    }

    private fun startOver() {
        discardPage()
        page = newPage()
        findViewById<FrameLayout>(R.id.page_holder).addView(page, 0)
        enterRoom()
    }

    private fun enterRoom() {
        room = store.room
        progress.startOver()
        showRoomName()
        load(RoomRules.startPage(room))
    }

    private fun load(address: String) {
        wantedPage = address
        forgetTrouble()
        page.loadUrl(address)
    }

    private fun forgetTrouble() {
        progress.load()
        findViewById<TextView>(R.id.trouble_title).setText(R.string.connecting)
        findViewById<TextView>(R.id.trouble_message).text = ""
        findViewById<View>(R.id.retry).isEnabled = false
    }

    private fun openLinkOf(intent: Intent) {
        if (intent.action != Intent.ACTION_VIEW) return
        RoomRules.readLink(intent.dataString.orEmpty())?.let { open(it) }
    }

    private fun open(link: RoomLink) {
        if (link.room == room) return load(link.url)
        AlertDialog.Builder(this)
            .setTitle(R.string.switch_title)
            .setMessage(getString(R.string.switch_message, link.room.removePrefix("https://"), room.removePrefix("https://")))
            .setNegativeButton(R.string.switch_no, null)
            .setPositiveButton(R.string.switch_yes) { _, _ ->
                store.room = link.room
                startOver()
                load(link.url)
            }
            .show()
    }

    private fun showTrouble(problem: Trouble) {
        progress.fail(problem)
        showProgress()
    }

    private fun showProgress() {
        val problem = progress.trouble
        findViewById<View>(R.id.trouble).visibility = if (problem == null) View.GONE else View.VISIBLE
        page.visibility = if (problem == null) View.VISIBLE else View.INVISIBLE
        if (problem == null) return
        findViewById<TextView>(R.id.trouble_title).setText(problem.title)
        findViewById<TextView>(R.id.trouble_message).setText(problem.message)
        findViewById<View>(R.id.retry).isEnabled = true
    }

    private fun discardPage() {
        (page.parent as? ViewGroup)?.removeView(page)
        page.destroy()
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun newPage() = WebView(this).apply {
        settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            builtInZoomControls = true
            displayZoomControls = false
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            setGeolocationEnabled(false)
            setSupportMultipleWindows(false)
        }
        setBackgroundColor(getColor(R.color.background))
        CookieManager.getInstance().setAcceptThirdPartyCookies(this, false)
        webViewClient = RoomPages()
        webChromeClient = QuietDialogs()
        setDownloadListener { url, _, disposition, type, _ -> keepFile(url, disposition.orEmpty(), type.orEmpty()) }
    }

    private fun keepFile(url: String, disposition: String, type: String) {
        if (RoomRules.isFileOf(room, url)) {
            page.evaluateJavascript(PageFiles.readingScript(url)) { answer ->
                val file = PageFiles.fromAnswer(answer)
                if (file == null) toast(R.string.file_not_saved) else offerFile(file.name) { choosePlace(file) }
            }
            return
        }
        if (RoomRules.decide(url, room, LinkSource.MOVED) != LinkDecision.IN_APP) return toast(R.string.file_not_saved)
        val name = URLUtil.guessFileName(url, disposition, type)
        offerFile(name) { download(url, name, type) }
    }

    private fun offerFile(name: String, save: () -> Unit) {
        if (!RoomRules.isForComputer(name)) return save()
        AlertDialog.Builder(this)
            .setTitle(R.string.computer_title)
            .setMessage(R.string.computer_message)
            .setPositiveButton(R.string.save_file) { _, _ -> save() }
            .setNeutralButton(R.string.desktop_app) { _, _ -> openOutside(DESKTOP_APP_PAGE) }
            .setNegativeButton(R.string.cancel, null)
            .show()
    }

    private fun choosePlace(file: PageFile) {
        fileToSave = file
        val picker = Intent(Intent.ACTION_CREATE_DOCUMENT)
            .addCategory(Intent.CATEGORY_OPENABLE)
            .setType("application/json")
            .putExtra(Intent.EXTRA_TITLE, file.name)
        try {
            @Suppress("DEPRECATION")
            startActivityForResult(picker, SAVE_REQUEST)
        } catch (_: ActivityNotFoundException) {
            toast(R.string.file_not_saved)
        }
    }

    private fun writeFile(place: Uri?) {
        val file = fileToSave
        fileToSave = null
        if (place == null) return
        val isSaved = file != null && try {
            contentResolver.openOutputStream(place, "wt")?.use { it.write(file.text.toByteArray()) } != null
        } catch (_: IOException) {
            false
        }
        toast(if (isSaved) R.string.file_saved else R.string.file_not_saved)
    }

    private fun download(url: String, name: String, type: String) {
        val request = DownloadManager.Request(Uri.parse(url))
            .setMimeType(type)
            .setTitle(name)
            .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
            .setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name)
        val isStarted = try {
            getSystemService(DownloadManager::class.java).enqueue(request)
            true
        } catch (_: IllegalArgumentException) {
            false
        }
        toast(if (isStarted) R.string.download_started else R.string.file_not_saved)
    }

    private inner class RoomPages : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            val url = request.url.toString()
            val source = when {
                !request.isForMainFrame -> LinkSource.FRAME
                request.hasGesture() -> LinkSource.TAPPED
                else -> LinkSource.MOVED
            }
            when (RoomRules.decide(url, room, source)) {
                LinkDecision.IN_APP -> return false
                LinkDecision.OUTSIDE -> openOutside(url)
                LinkDecision.REFUSED -> if (request.isForMainFrame && !progress.isRoomOnShow) showTrouble(Trouble.MOVED)
            }
            return true
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (request.isForMainFrame) failed(request, Trouble.ofLoadError(error.errorCode))
        }

        override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, response: WebResourceResponse) {
            if (!request.isForMainFrame) return
            Trouble.ofStatus(response.statusCode, isRoomPage = request.url.path == "/room")?.let { failed(request, it) }
        }

        private fun failed(request: WebResourceRequest, problem: Trouble) {
            val address = request.url.toString().substringBefore('#')
            if (address != wantedPage.substringBefore('#')) wantedPage = address
            showTrouble(problem)
        }

        override fun onReceivedSslError(view: WebView, handler: SslErrorHandler, error: SslError) {
            handler.cancel()
            if (error.url == wantedPage.substringBefore('#')) showTrouble(Trouble.INSECURE)
        }

        override fun onPageFinished(view: WebView, url: String) {
            CookieManager.getInstance().flush()
            if (progress.finish()) showProgress()
        }

        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            if (view === page) {
                startOver()
                if (detail.didCrash()) stopWithTrouble()
            }
            return true
        }
    }

    private fun stopWithTrouble() {
        page.stopLoading()
        showTrouble(Trouble.STOPPED)
    }

    private class QuietDialogs : WebChromeClient() {
        override fun onJsAlert(view: WebView, url: String?, message: String?, result: JsResult) = refuse(result)

        override fun onJsConfirm(view: WebView, url: String?, message: String?, result: JsResult) = refuse(result)

        override fun onJsPrompt(view: WebView, url: String?, message: String?, defaultValue: String?, result: JsPromptResult) = refuse(result)

        private fun refuse(result: JsResult): Boolean {
            result.cancel()
            return true
        }
    }

    private companion object {
        const val SETTINGS_REQUEST = 1
        const val SAVE_REQUEST = 2
    }
}
