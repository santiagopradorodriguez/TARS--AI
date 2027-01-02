package com.tars.assistant

import android.Manifest
import android.annotation.SuppressLint
import android.annotation.TargetApi
import android.app.Activity
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.content.pm.PackageManager
import android.net.Uri
import android.net.http.SslError
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.PermissionRequest
import android.webkit.SslErrorHandler
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebStorage
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.Inet4Address
import java.net.InetSocketAddress
import java.net.NetworkInterface
import java.net.Socket
import java.net.URL
import java.util.Locale
import javax.net.ssl.HttpsURLConnection

class MainActivity : AppCompatActivity() {

    private lateinit var webView: WebView
    private lateinit var swipeRefresh: SwipeRefreshLayout
    private lateinit var loadingLayout: LinearLayout
    private lateinit var loadingText: TextView
    private lateinit var prefs: SharedPreferences

    private var speechRecognizer: SpeechRecognizer? = null
    private var recognitionIntent: Intent? = null
    private var isWakeWordListening = false
    private val mainHandler = Handler(Looper.getMainLooper())
    private var callWakeLock: PowerManager.WakeLock? = null
    private var isCallWakeLockActive: Boolean = false
    private var callSpeakerEnabled: Boolean = true

    private val activityScope = CoroutineScope(Dispatchers.Main + SupervisorJob())

    private var filePathCallback: ValueCallback<Array<Uri>>? = null
    private var pendingWebPermissionRequest: PermissionRequest? = null
    private var pendingWakeWordAfterPermission: Boolean = false

    private var pageLoadWatchdogJob: Job? = null
    private var connectJob: Job? = null
    private var subnetScanJob: Job? = null
    private var activeSettingsDialog: AlertDialog? = null
    private var activeDialog: AlertDialog? = null

    private val initialPermissionsLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) {
        // Permisos solicitados de forma no bloqueante; la app sigue funcionando si se deniegan
    }

    private val audioPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        val pendingReq = pendingWebPermissionRequest
        pendingWebPermissionRequest = null
        if (pendingReq != null) {
            try {
                if (granted && isAllowedTarsOrigin(pendingReq.origin)) {
                    val allowed = pendingReq.resources
                        .filter { it == PermissionRequest.RESOURCE_AUDIO_CAPTURE }
                        .toTypedArray()
                    if (allowed.isNotEmpty()) {
                        pendingReq.grant(allowed)
                    } else {
                        pendingReq.deny()
                    }
                } else {
                    pendingReq.deny()
                }
            } catch (e: Exception) {}
        }

        if (pendingWakeWordAfterPermission) {
            pendingWakeWordAfterPermission = false
            if (granted) {
                startNativeWakeWord()
            } else {
                isWakeWordListening = false
                if (!isFinishing && !isDestroyed) {
                    Toast.makeText(
                        this,
                        "Se requiere permiso de microfono para el control por voz.",
                        Toast.LENGTH_SHORT
                    ).show()
                }
            }
        }
    }

    private val notificationPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) {
        // Resultado de POST_NOTIFICATIONS manejado de forma segura sin excepciones
    }

    private val fileChooserLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        val callback = filePathCallback ?: return@registerForActivityResult
        filePathCallback = null
        val data = result.data
        val uris: Array<Uri>? = if (result.resultCode == Activity.RESULT_OK && data != null) {
            val clip = data.clipData
            val single = data.data
            when {
                clip != null -> {
                    val list = mutableListOf<Uri>()
                    for (i in 0 until clip.itemCount) {
                        clip.getItemAt(i)?.uri?.let { list.add(it) }
                    }
                    if (list.isNotEmpty()) list.toTypedArray() else null
                }
                single != null -> arrayOf(single)
                else -> null
            }
        } else {
            null
        }
        try {
            callback.onReceiveValue(uris)
        } catch (e: Exception) {}
    }

    private val cameraPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) {
            startQrScannerInternal()
        } else if (!isFinishing && !isDestroyed) {
            Toast.makeText(this, "Se requiere permiso de camara para escanear el codigo QR.", Toast.LENGTH_LONG).show()
        }
    }

    private fun launchQrScanner() {
        if (isFinishing || isDestroyed) return
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            startQrScannerInternal()
        } else {
            cameraPermissionLauncher.launch(Manifest.permission.CAMERA)
        }
    }

    private fun startQrScannerInternal() {
        if (isFinishing || isDestroyed) return
        try {
            val opts = ScanOptions().apply {
                setDesiredBarcodeFormats(ScanOptions.QR_CODE)
                setPrompt("Apunta al codigo QR de TARS en tu PC")
                setBeepEnabled(true)
                setOrientationLocked(false)
            }
            qrScannerLauncher.launch(opts)
        } catch (e: Exception) {
            Toast.makeText(this, "No se pudo abrir el escaner QR.", Toast.LENGTH_SHORT).show()
        }
    }

    private val qrScannerLauncher = registerForActivityResult(ScanContract()) { result ->
        if (isFinishing || isDestroyed) return@registerForActivityResult
        val raw = result?.contents?.trim()
        if (!raw.isNullOrBlank()) {
            try {
                val uri = Uri.parse(raw)
                if (!isAllowedTarsOrigin(uri)) {
                    Toast.makeText(this, "QR no valido para TARS: debe ser HTTPS local o Tailscale.", Toast.LENGTH_LONG).show()
                    return@registerForActivityResult
                }
                val port = if (uri.port != -1) uri.port else 8443
                val host = uri.host ?: return@registerForActivityResult
                val baseUrl = "https://$host:$port"
                val token = uri.getQueryParameter("token")?.trim() ?: ""
                val certFp = uri.getQueryParameter("fp")?.trim() ?: ""

                val editor = prefs.edit().putString(KEY_LAST_WORKING_URL, baseUrl)
                if (token.isNotBlank()) {
                    editor.putString(KEY_AUTH_TOKEN, token)
                }
                if (TarsTlsPinning.isPrivateLanHost(host)) {
                    editor.putString(KEY_LOCAL_IP, baseUrl)
                } else {
                    editor.putString(KEY_TS_DOMAIN, baseUrl)
                }
                editor.apply()

                if (TarsTlsPinning.isValidFingerprint(certFp)) {
                    TarsTlsPinning.savePinnedFingerprint(prefs, certFp)
                }

                dismissActiveDialogs()
                TarsSyncService.startService(this@MainActivity)

                val loadTarget = if (token.isNotBlank()) "$baseUrl/?token=${Uri.encode(token)}" else baseUrl
                showLoadingOverlay(getString(R.string.connecting))
                webView.loadUrl(loadTarget)
                startPageLoadWatchdog(baseUrl)
                Toast.makeText(this, "Vinculado por QR: $host", Toast.LENGTH_SHORT).show()
            } catch (e: Exception) {
                Toast.makeText(this, "Error leyendo QR: ${e.message}", Toast.LENGTH_LONG).show()
            }
        }
    }

    companion object {
        private const val PREFS_NAME = "tars_app_config"
        private const val KEY_LOCAL_IP = "local_ip"
        private const val KEY_TS_DOMAIN = "ts_domain"
        private const val KEY_LAST_WORKING_URL = "last_working_url"
        private const val KEY_AUTH_TOKEN = "auth_token"
        private const val TARS_MSG_NOTIFICATION_ID = 1001
        private val WAKE_WORD_REGEX = Regex(
            """\b(?:hola\s+|che\s+|oye\s+|ey\s+)?(?:tars|tas|tar|tor|star|task)\b(.*)""",
            RegexOption.IGNORE_CASE
        )
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setupEdgeToEdge()
        setContentView(R.layout.activity_main)

        val rootContainer = findViewById<View>(R.id.rootContainer)
        applySystemWindowInsets(rootContainer)

        prefs = getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

        webView = findViewById(R.id.webView)
        swipeRefresh = findViewById(R.id.swipeRefresh)
        loadingLayout = findViewById(R.id.loadingLayout)
        loadingText = findViewById(R.id.loadingText)

        findViewById<View>(R.id.btnCancelConnecting)?.setOnClickListener {
            pageLoadWatchdogJob?.cancel()
            connectJob?.cancel()
            subnetScanJob?.cancel()
            hideLoadingOverlay(immediate = true)
            val savedLocal = prefs.getString(KEY_LOCAL_IP, "") ?: ""
            val savedTs = prefs.getString(KEY_TS_DOMAIN, "") ?: ""
            showConnectionFailedDialog(if (savedLocal.isNotBlank()) savedLocal else savedTs)
        }

        setupWebView()
        setupBackNavigation()
        setupSwipeRefresh()
        requestAppPermissions()

        val savedLocal = prefs.getString(KEY_LOCAL_IP, "") ?: ""
        val savedTs = prefs.getString(KEY_TS_DOMAIN, "") ?: ""

        if (savedLocal.isBlank() && savedTs.isBlank()) {
            hideLoadingOverlay(immediate = true)
            showSettingsDialog(isFirstRun = true)
        } else {
            connectToBestNetwork(savedLocal, savedTs)
        }
    }

    private fun setupEdgeToEdge() {
        WindowCompat.setDecorFitsSystemWindows(window, false)
        val insetsController = WindowCompat.getInsetsController(window, window.decorView)
        insetsController.isAppearanceLightStatusBars = false
        insetsController.isAppearanceLightNavigationBars = false
    }

    private fun applySystemWindowInsets(targetView: View) {
        ViewCompat.setOnApplyWindowInsetsListener(targetView) { view, windowInsets ->
            val insets = windowInsets.getInsets(
                WindowInsetsCompat.Type.systemBars() or
                    WindowInsetsCompat.Type.displayCutout() or
                    WindowInsetsCompat.Type.ime()
            )
            view.setPadding(insets.left, insets.top, insets.right, insets.bottom)
            WindowInsetsCompat.CONSUMED
        }
    }

    private fun showLoadingOverlay(message: String) {
        if (isFinishing || isDestroyed) return
        loadingLayout.animate().cancel()
        loadingLayout.alpha = 1f
        loadingLayout.visibility = View.VISIBLE
        loadingText.text = message
    }

    private fun hideLoadingOverlay(immediate: Boolean = false) {
        if (isFinishing || isDestroyed) return
        loadingLayout.animate().cancel()
        if (immediate || loadingLayout.visibility != View.VISIBLE) {
            loadingLayout.visibility = View.GONE
            loadingLayout.alpha = 1f
            return
        }
        loadingLayout.animate()
            .alpha(0f)
            .setDuration(200L)
            .withEndAction {
                if (!isFinishing && !isDestroyed) {
                    loadingLayout.visibility = View.GONE
                    loadingLayout.alpha = 1f
                }
            }
            .start()
    }

    private fun dismissActiveDialogs() {
        try {
            activeSettingsDialog?.dismiss()
        } catch (e: Exception) {}
        activeSettingsDialog = null
        try {
            activeDialog?.dismiss()
        } catch (e: Exception) {}
        activeDialog = null
    }

    override fun onResume() {
        super.onResume()
        val curUrl = webView.url
        val isBusy = connectJob?.isActive == true || subnetScanJob?.isActive == true
        val hasDialog = activeSettingsDialog?.isShowing == true || activeDialog?.isShowing == true
        if ((curUrl.isNullOrBlank() || curUrl == "about:blank") && !isBusy && !hasDialog) {
            val savedLocal = prefs.getString(KEY_LOCAL_IP, "") ?: ""
            val savedTs = prefs.getString(KEY_TS_DOMAIN, "") ?: ""
            if (savedLocal.isNotBlank() || savedTs.isNotBlank()) {
                connectToBestNetwork(savedLocal, savedTs)
            }
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun setupWebView() {
        webView.setBackgroundColor(ContextCompat.getColor(this, R.color.background))

        val s = webView.settings
        s.javaScriptEnabled = true
        s.domStorageEnabled = true
        s.databaseEnabled = true
        s.mediaPlaybackRequiresUserGesture = false
        s.allowFileAccess = false
        s.cacheMode = WebSettings.LOAD_DEFAULT
        s.mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
        s.setSupportMultipleWindows(true)
        s.javaScriptCanOpenWindowsAutomatically = false
        s.userAgentString = s.userAgentString + " TARS-Android-Shell/1.0"
        CookieManager.getInstance().setAcceptCookie(true)
        CookieManager.getInstance().setAcceptThirdPartyCookies(webView, false)

        webView.addJavascriptInterface(AndroidBridge(this), "AndroidBridge")

        webView.setDownloadListener { url, _, _, _, _ ->
            if (!url.isNullOrBlank()) {
                openExternalIntent(url)
            }
        }

        webView.webChromeClient = object : WebChromeClient() {
            override fun onPermissionRequest(request: PermissionRequest?) {
                val req = request ?: return
                runOnUiThread {
                    if (isFinishing || isDestroyed || !isAllowedTarsOrigin(req.origin)) {
                        try {
                            req.deny()
                        } catch (e: Exception) {}
                        return@runOnUiThread
                    }
                    val allowed = req.resources
                        .filter { r -> r == PermissionRequest.RESOURCE_AUDIO_CAPTURE }
                        .toTypedArray()
                    if (allowed.isEmpty()) {
                        try {
                            req.deny()
                        } catch (e: Exception) {}
                        return@runOnUiThread
                    }
                    val hasMic = ContextCompat.checkSelfPermission(
                        this@MainActivity,
                        Manifest.permission.RECORD_AUDIO
                    ) == PackageManager.PERMISSION_GRANTED
                    if (hasMic) {
                        try {
                            req.grant(allowed)
                        } catch (e: Exception) {}
                    } else {
                        try {
                            pendingWebPermissionRequest?.deny()
                        } catch (e: Exception) {}
                        pendingWebPermissionRequest = req
                        audioPermissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
                    }
                }
            }

            override fun onProgressChanged(view: WebView?, newProgress: Int) {
                if (newProgress >= 85) {
                    pageLoadWatchdogJob?.cancel()
                    hideLoadingOverlay()
                    swipeRefresh.isRefreshing = false
                }
            }

            override fun onShowFileChooser(
                webView: WebView?,
                filePathCallback: ValueCallback<Array<Uri>>?,
                fileChooserParams: FileChooserParams?
            ): Boolean {
                try {
                    this@MainActivity.filePathCallback?.onReceiveValue(null)
                } catch (e: Exception) {}
                this@MainActivity.filePathCallback = filePathCallback

                val intent = fileChooserParams?.createIntent() ?: Intent(Intent.ACTION_GET_CONTENT).apply {
                    type = "*/*"
                    addCategory(Intent.CATEGORY_OPENABLE)
                }
                return try {
                    fileChooserLauncher.launch(intent)
                    true
                } catch (e: Exception) {
                    try {
                        this@MainActivity.filePathCallback?.onReceiveValue(null)
                    } catch (e2: Exception) {}
                    this@MainActivity.filePathCallback = null
                    false
                }
            }

            override fun onCreateWindow(
                view: WebView?,
                isDialog: Boolean,
                isUserGesture: Boolean,
                resultMsg: android.os.Message?
            ): Boolean {
                val transport = resultMsg?.obj as? WebView.WebViewTransport ?: return false
                val tempWebView = WebView(this@MainActivity)
                var destroyed = false
                val destroyTemp = Runnable {
                    if (!destroyed) {
                        destroyed = true
                        try {
                            tempWebView.stopLoading()
                            tempWebView.webViewClient = WebViewClient()
                            tempWebView.destroy()
                        } catch (e: Exception) {}
                    }
                }
                mainHandler.postDelayed(destroyTemp, 5000L)
                tempWebView.webViewClient = object : WebViewClient() {
                    override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                        val url = request?.url?.toString()
                        if (!url.isNullOrBlank()) {
                            openExternalIntent(url)
                        }
                        mainHandler.removeCallbacks(destroyTemp)
                        mainHandler.post(destroyTemp)
                        return true
                    }

                    @Deprecated("Deprecated in Java")
                    override fun shouldOverrideUrlLoading(view: WebView?, url: String?): Boolean {
                        if (!url.isNullOrBlank()) {
                            openExternalIntent(url)
                        }
                        mainHandler.removeCallbacks(destroyTemp)
                        mainHandler.post(destroyTemp)
                        return true
                    }
                }
                transport.webView = tempWebView
                resultMsg.sendToTarget()
                return true
            }
        }

        webView.webViewClient = object : WebViewClient() {
            override fun onReceivedSslError(view: WebView?, handler: SslErrorHandler?, error: SslError?) {
                // Pinning SHA-256 estricto del certificado vinculado por QR para redes locales autofirmadas
                if (TarsTlsPinning.matchesPinnedSslError(error, prefs)) {
                    handler?.proceed()
                } else {
                    handler?.cancel()
                    pageLoadWatchdogJob?.cancel()
                    hideLoadingOverlay(immediate = true)
                    swipeRefresh.isRefreshing = false
                    if (!isFinishing && !isDestroyed) {
                        Toast.makeText(
                            this@MainActivity,
                            "Certificado HTTPS no verificado. Escanea el codigo QR en tu PC para vincular el certificado local.",
                            Toast.LENGTH_LONG
                        ).show()
                        showConnectionFailedDialog(error?.url ?: "")
                    }
                }
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                super.onPageFinished(view, url)
                try {
                    CookieManager.getInstance().flush()
                } catch (e: Exception) {}
                pageLoadWatchdogJob?.cancel()
                hideLoadingOverlay()
                swipeRefresh.isRefreshing = false
            }

            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val uri = request?.url ?: return false
                return handleUriNavigation(uri)
            }

            @Deprecated("Deprecated in Java")
            override fun shouldOverrideUrlLoading(view: WebView?, url: String?): Boolean {
                if (url.isNullOrBlank()) return false
                return handleUriNavigation(Uri.parse(url))
            }

            @Deprecated("Deprecated in Java")
            override fun onReceivedError(view: WebView?, errorCode: Int, description: String?, failingUrl: String?) {
                super.onReceivedError(view, errorCode, description, failingUrl)
                if (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) {
                    pageLoadWatchdogJob?.cancel()
                    hideLoadingOverlay(immediate = true)
                    swipeRefresh.isRefreshing = false
                    showConnectionFailedDialog(failingUrl ?: "")
                }
            }

            @TargetApi(Build.VERSION_CODES.M)
            override fun onReceivedError(view: WebView?, request: WebResourceRequest?, error: WebResourceError?) {
                super.onReceivedError(view, request, error)
                if (request?.isForMainFrame == true) {
                    pageLoadWatchdogJob?.cancel()
                    hideLoadingOverlay(immediate = true)
                    swipeRefresh.isRefreshing = false
                    showConnectionFailedDialog(request.url?.toString() ?: "")
                }
            }
        }
    }

    private fun resolveAbsoluteUrl(rawUrl: String): String {
        var clean = rawUrl.trim()
        if (clean.startsWith("file:///api/")) {
            clean = "/" + clean.removePrefix("file://").removePrefix("/")
        }
        if (clean.startsWith("http://") || clean.startsWith("https://")) {
            return clean
        }
        val currentBase = webView.url ?: ""
        return if (clean.startsWith("/")) {
            try {
                val baseUri = Uri.parse(currentBase)
                if (!baseUri.scheme.isNullOrBlank() && !baseUri.authority.isNullOrBlank()) {
                    "${baseUri.scheme}://${baseUri.authority}$clean"
                } else {
                    clean
                }
            } catch (e: Exception) {
                clean
            }
        } else {
            clean
        }
    }

    private fun openExternalIntent(rawUrl: String) {
        if (isFinishing || isDestroyed) return
        val url = resolveAbsoluteUrl(rawUrl)
        val parsed = try { Uri.parse(url) } catch (e: Exception) { return }
        val scheme = parsed.scheme?.lowercase(Locale.US) ?: return
        if (scheme != "https" && scheme != "http") {
            return
        }
        try {
            val intent = Intent(Intent.ACTION_VIEW, parsed).apply {
                flags = Intent.FLAG_ACTIVITY_NEW_TASK
            }
            startActivity(intent)
        } catch (e: Exception) {
            try {
                val browserIntent = Intent(Intent.ACTION_VIEW, parsed)
                startActivity(browserIntent)
            } catch (e2: Exception) {
                Toast.makeText(this@MainActivity, "No se pudo abrir el enlace: ${e2.message}", Toast.LENGTH_SHORT).show()
            }
        }
    }

    private fun isAllowedTarsHost(hostRaw: String?): Boolean {
        return TarsTlsPinning.isAllowedTarsHost(hostRaw)
    }

    private fun isAllowedTarsOrigin(origin: Uri?): Boolean {
        return TarsTlsPinning.isAllowedTarsOrigin(origin)
    }

    private fun handleUriNavigation(uri: Uri): Boolean {
        val urlStr = uri.toString()
        val scheme = uri.scheme?.lowercase(Locale.US) ?: return false
        if (scheme == "intent") {
            // Bloquear Intent Redirection (F-19): solo permitir browsable https sin component ni selector
            return try {
                val intent = Intent.parseUri(urlStr, Intent.URI_INTENT_SCHEME)
                intent.addCategory(Intent.CATEGORY_BROWSABLE)
                intent.component = null
                intent.selector = null
                val dataScheme = intent.data?.scheme?.lowercase(Locale.US)
                if (dataScheme == "https") {
                    startActivity(intent)
                }
                true
            } catch (e: Exception) {
                true
            }
        }
        if (urlStr.endsWith(".apk") || uri.path?.contains("/api/download") == true) {
            openExternalIntent(urlStr)
            return true
        }
        val isTarsHost = scheme == "https" && isAllowedTarsHost(uri.host)
        if (!isTarsHost && (scheme == "http" || scheme == "https")) {
            openExternalIntent(urlStr)
            return true
        }
        return false
    }

    private fun setupBackNavigation() {
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (webView.canGoBack()) {
                    webView.goBack()
                } else {
                    showExitOrSettingsDialog()
                }
            }
        })
    }

    private fun setupSwipeRefresh() {
        swipeRefresh.setColorSchemeResources(R.color.primary)
        swipeRefresh.isEnabled = false
        swipeRefresh.setOnRefreshListener {
            webView.reload()
        }
    }

    private fun requestAppPermissions() {
        val permissions = mutableListOf(Manifest.permission.RECORD_AUDIO)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            permissions.add(Manifest.permission.POST_NOTIFICATIONS)
        }
        val needed = permissions.filter {
            ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED
        }
        if (needed.isNotEmpty()) {
            initialPermissionsLauncher.launch(needed.toTypedArray())
        }
    }

    inner class AndroidBridge(private val context: Context) {
        @JavascriptInterface
        fun showNotification(title: String?, message: String?) {
            val safeTitle = title ?: ""
            val safeMessage = message ?: ""
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                triggerNativeNotification(safeTitle, safeMessage)
            }
        }

        @JavascriptInterface
        fun clearNotifications() {
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                try {
                    val notificationManager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
                    notificationManager.cancel(TARS_MSG_NOTIFICATION_ID)
                } catch (e: Exception) {}
            }
        }

        @JavascriptInterface
        fun isNotificationPermissionGranted(): Boolean {
            return try {
                val notificationManager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
                if (!notificationManager.areNotificationsEnabled()) {
                    return false
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    val channel = notificationManager.getNotificationChannel("tars_messages_channel")
                    if (channel != null && channel.importance == NotificationManager.IMPORTANCE_NONE) {
                        return false
                    }
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    ContextCompat.checkSelfPermission(
                        this@MainActivity,
                        Manifest.permission.POST_NOTIFICATIONS
                    ) == PackageManager.PERMISSION_GRANTED
                } else {
                    true
                }
            } catch (e: Exception) {
                false
            }
        }

        @JavascriptInterface
        fun requestNotificationPermission() {
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    if (ContextCompat.checkSelfPermission(
                            this@MainActivity,
                            Manifest.permission.POST_NOTIFICATIONS
                        ) != PackageManager.PERMISSION_GRANTED
                    ) {
                        notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                    }
                }
            }
        }

        @JavascriptInterface
        fun openNotificationSettings() {
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                try {
                    val intent = Intent().apply {
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                            action = android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS
                            putExtra(android.provider.Settings.EXTRA_APP_PACKAGE, packageName)
                        } else {
                            action = "android.settings.APP_NOTIFICATION_SETTINGS"
                            putExtra("app_package", packageName)
                            putExtra("app_uid", applicationInfo.uid)
                        }
                        flags = Intent.FLAG_ACTIVITY_NEW_TASK
                    }
                    startActivity(intent)
                } catch (e: Exception) {
                    try {
                        val intent = Intent(android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS).apply {
                            data = Uri.fromParts("package", packageName, null)
                            flags = Intent.FLAG_ACTIVITY_NEW_TASK
                        }
                        startActivity(intent)
                    } catch (e2: Exception) {}
                }
            }
        }

        @JavascriptInterface
        fun isSpeechAvailable(): Boolean {
            return try {
                SpeechRecognizer.isRecognitionAvailable(context)
            } catch (e: Exception) {
                false
            }
        }

        @JavascriptInterface
        fun startWakeWord(): Boolean {
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                startNativeWakeWord()
            }
            return true
        }

        @JavascriptInterface
        fun stopWakeWord(): Boolean {
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                stopNativeWakeWord()
            }
            return true
        }

        @JavascriptInterface
        fun openUrl(url: String?) {
            val safeUrl = url ?: return
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                openExternalIntent(safeUrl)
            }
        }

        @JavascriptInterface
        fun downloadFile(url: String?, filename: String?) {
            val safeUrl = url ?: return
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                openExternalIntent(safeUrl)
            }
        }

        @JavascriptInterface
        fun acquireCallWakeLock() {
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                acquireCallWakeLockInternal()
            }
        }

        @JavascriptInterface
        fun releaseCallWakeLock() {
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                releaseCallWakeLockInternal()
            }
        }

        @JavascriptInterface
        fun setCallSpeakerphone(enabled: Boolean): Boolean {
            callSpeakerEnabled = enabled
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                configureCallAudioRouting(active = true, preferSpeaker = enabled)
            }
            return callSpeakerEnabled
        }

        @JavascriptInterface
        fun isCallSpeakerphoneOn(): Boolean {
            return callSpeakerEnabled
        }

        @JavascriptInterface
        fun openQrScanner() {
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                launchQrScanner()
            }
        }

        @JavascriptInterface
        fun openConnectionSettings() {
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                showSettingsDialog(isFirstRun = false)
            }
        }

        @JavascriptInterface
        fun clearConnectionData() {
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                pageLoadWatchdogJob?.cancel()
                connectJob?.cancel()
                subnetScanJob?.cancel()
                releaseCallWakeLockInternal()
                TarsSyncService.stopService(this@MainActivity)
                prefs.edit()
                    .remove(KEY_LOCAL_IP)
                    .remove(KEY_TS_DOMAIN)
                    .remove(KEY_LAST_WORKING_URL)
                    .remove(KEY_AUTH_TOKEN)
                    .remove(TarsTlsPinning.KEY_CERT_FP)
                    .apply()
                try {
                    CookieManager.getInstance().removeAllCookies(null)
                    CookieManager.getInstance().flush()
                    WebStorage.getInstance().deleteAllData()
                } catch (e: Exception) {}
                webView.loadUrl("about:blank")
                hideLoadingOverlay(immediate = true)
                showSettingsDialog(isFirstRun = true)
            }
        }
    }

    @SuppressLint("WakelockTimeout")
    private fun acquireCallWakeLockInternal() {
        try {
            if (callWakeLock == null) {
                val powerManager = getSystemService(Context.POWER_SERVICE) as PowerManager
                callWakeLock = powerManager.newWakeLock(
                    PowerManager.PARTIAL_WAKE_LOCK,
                    "TARS::VoiceCallWakeLock"
                ).apply {
                    setReferenceCounted(false)
                }
            }
            if (callWakeLock?.isHeld == false) {
                callWakeLock?.acquire(10 * 60 * 1000L)
            }
            isCallWakeLockActive = true
            configureCallAudioRouting(active = true, preferSpeaker = null)
            TarsSyncService.setCallActive(this, true)
        } catch (e: Exception) {}
    }

    private fun releaseCallWakeLockInternal() {
        try {
            if (callWakeLock?.isHeld == true) {
                callWakeLock?.release()
            }
            if (isCallWakeLockActive) {
                isCallWakeLockActive = false
                configureCallAudioRouting(active = false, preferSpeaker = null)
                TarsSyncService.setCallActive(this, false)
            }
        } catch (e: Exception) {}
    }

    private fun configureCallAudioRouting(active: Boolean, preferSpeaker: Boolean? = null) {
        try {
            val audioManager = getSystemService(Context.AUDIO_SERVICE) as android.media.AudioManager
            if (!active) {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    audioManager.clearCommunicationDevice()
                } else {
                    @Suppress("DEPRECATION")
                    audioManager.isSpeakerphoneOn = false
                }
                audioManager.mode = android.media.AudioManager.MODE_NORMAL
                return
            }

            audioManager.mode = android.media.AudioManager.MODE_IN_COMMUNICATION
            val outputs = audioManager.getDevices(android.media.AudioManager.GET_DEVICES_OUTPUTS)
            val hasExternalHeadset = outputs.any { dev ->
                dev.type == android.media.AudioDeviceInfo.TYPE_WIRED_HEADSET ||
                    dev.type == android.media.AudioDeviceInfo.TYPE_WIRED_HEADPHONES ||
                    dev.type == android.media.AudioDeviceInfo.TYPE_BLUETOOTH_SCO ||
                    dev.type == android.media.AudioDeviceInfo.TYPE_BLUETOOTH_A2DP ||
                    dev.type == android.media.AudioDeviceInfo.TYPE_USB_HEADSET ||
                    (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S &&
                        dev.type == android.media.AudioDeviceInfo.TYPE_BLE_HEADSET)
            }

            val useSpeaker = preferSpeaker ?: !hasExternalHeadset
            callSpeakerEnabled = useSpeaker

            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                val commDevices = audioManager.availableCommunicationDevices
                val targetDevice = if (useSpeaker) {
                    commDevices.firstOrNull { it.type == android.media.AudioDeviceInfo.TYPE_BUILTIN_SPEAKER }
                } else {
                    commDevices.firstOrNull {
                        it.type == android.media.AudioDeviceInfo.TYPE_BLUETOOTH_SCO ||
                            it.type == android.media.AudioDeviceInfo.TYPE_BLE_HEADSET ||
                            it.type == android.media.AudioDeviceInfo.TYPE_WIRED_HEADSET ||
                            it.type == android.media.AudioDeviceInfo.TYPE_USB_HEADSET
                    } ?: commDevices.firstOrNull {
                        it.type == android.media.AudioDeviceInfo.TYPE_BUILTIN_EARPIECE
                    }
                }
                if (targetDevice != null) {
                    audioManager.setCommunicationDevice(targetDevice)
                } else {
                    audioManager.clearCommunicationDevice()
                }
            } else {
                @Suppress("DEPRECATION")
                audioManager.isSpeakerphoneOn = useSpeaker
            }
        } catch (e: Exception) {}
    }

    private fun initNativeSpeechRecognizer() {
        if (speechRecognizer != null) return
        if (!SpeechRecognizer.isRecognitionAvailable(this)) return

        speechRecognizer = SpeechRecognizer.createSpeechRecognizer(this).apply {
            setRecognitionListener(object : RecognitionListener {
                override fun onReadyForSpeech(params: Bundle?) {}
                override fun onBeginningOfSpeech() {}
                override fun onRmsChanged(rmsdB: Float) {}
                override fun onBufferReceived(buffer: ByteArray?) {}
                override fun onEndOfSpeech() {}
                override fun onError(error: Int) {
                    if (error == SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS) {
                        isWakeWordListening = false
                        return
                    }
                    if (isWakeWordListening && !isFinishing && !isDestroyed) {
                        val backoffMs = if (error == SpeechRecognizer.ERROR_RECOGNIZER_BUSY) 900L else 500L
                        mainHandler.postDelayed({
                            if (isWakeWordListening && !isFinishing && !isDestroyed) {
                                try {
                                    speechRecognizer?.startListening(recognitionIntent)
                                } catch (e: Exception) {}
                            }
                        }, backoffMs)
                    }
                }
                override fun onResults(results: Bundle?) {
                    handleSpeechRecognition(results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION), isFinal = true)
                }
                override fun onPartialResults(partialResults: Bundle?) {
                    handleSpeechRecognition(partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION), isFinal = false)
                }
                override fun onEvent(eventType: Int, params: Bundle?) {}
            })
        }

        recognitionIntent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "es-AR")
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 3)
        }
    }

    private fun handleSpeechRecognition(matches: ArrayList<String>?, isFinal: Boolean) {
        if (matches.isNullOrEmpty() || !isWakeWordListening || isFinishing || isDestroyed) return
        for (phrase in matches) {
            val lower = phrase.lowercase(Locale.ROOT).trim()
            val match = WAKE_WORD_REGEX.find(lower)
            if (match != null) {
                val command = match.groupValues.getOrNull(1)?.trim() ?: ""
                val quoted = JSONObject.quote(command)
                stopNativeWakeWord()
                webView.post {
                    if (!isFinishing && !isDestroyed) {
                        webView.evaluateJavascript("window.onNativeWakeWordDetected($quoted);", null)
                    }
                }
                return
            }
        }
        if (isFinal && isWakeWordListening) {
            mainHandler.postDelayed({
                if (isWakeWordListening && !isFinishing && !isDestroyed) {
                    try {
                        speechRecognizer?.startListening(recognitionIntent)
                    } catch (e: Exception) {}
                }
            }, 350L)
        }
    }

    private fun startNativeWakeWord() {
        val hasMic = ContextCompat.checkSelfPermission(
            this,
            Manifest.permission.RECORD_AUDIO
        ) == PackageManager.PERMISSION_GRANTED
        if (!hasMic) {
            isWakeWordListening = false
            pendingWakeWordAfterPermission = true
            audioPermissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
            return
        }
        isWakeWordListening = true
        initNativeSpeechRecognizer()
        try {
            speechRecognizer?.startListening(recognitionIntent)
        } catch (e: Exception) {
            isWakeWordListening = false
        }
    }

    private fun stopNativeWakeWord() {
        isWakeWordListening = false
        pendingWakeWordAfterPermission = false
        try {
            speechRecognizer?.stopListening()
        } catch (e: Exception) {}
    }

    private fun triggerNativeNotification(title: String, message: String) {
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                val granted = ContextCompat.checkSelfPermission(
                    this,
                    Manifest.permission.POST_NOTIFICATIONS
                ) == PackageManager.PERMISSION_GRANTED
                if (!granted) return
            }

            val channelId = "tars_messages_channel"
            val notificationManager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            if (!notificationManager.areNotificationsEnabled()) return

            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                val channel = NotificationChannel(
                    channelId,
                    "Mensajes de TARS",
                    NotificationManager.IMPORTANCE_HIGH
                ).apply {
                    description = "Notificaciones de respuestas de TARS"
                    enableVibration(true)
                    vibrationPattern = longArrayOf(0, 250, 100, 250)
                }
                notificationManager.createNotificationChannel(channel)
            }

            val intent = Intent(this, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
            }
            val pendingIntent = PendingIntent.getActivity(
                this,
                0,
                intent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )

            val notification = NotificationCompat.Builder(this, channelId)
                .setSmallIcon(R.drawable.ic_launcher_foreground)
                .setContentTitle(if (title.isNotBlank()) title else "TARS")
                .setContentText(message)
                .setStyle(NotificationCompat.BigTextStyle().bigText(message))
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setDefaults(NotificationCompat.DEFAULT_ALL)
                .setAutoCancel(true)
                .setContentIntent(pendingIntent)
                .build()

            notificationManager.notify(TARS_MSG_NOTIFICATION_ID, notification)
        } catch (e: Exception) {
            // Manejo seguro si la notificacion no puede ser despachada
        }
    }

    private fun normalizeUrl(raw: String, defaultPort: Int = 8443): String {
        var input = raw.trim().trimEnd('/')
        if (input.isBlank()) return ""
        if (input.startsWith("http://", ignoreCase = true)) {
            input = "https://" + input.substring(7)
        } else if (!input.startsWith("https://", ignoreCase = true)) {
            input = "https://$input"
        }
        return try {
            val uri = URL(input)
            val host = uri.host ?: return ""
            if (!isAllowedTarsHost(host)) return ""
            val port = if (uri.port == -1) defaultPort else uri.port
            "https://$host:$port"
        } catch (e: Exception) {
            ""
        }
    }

    private fun connectToBestNetwork(localIp: String, tsDomain: String) {
        val targetLocal = normalizeUrl(localIp)
        val targetTs = normalizeUrl(tsDomain)
        val lastWorking = normalizeUrl(prefs.getString(KEY_LAST_WORKING_URL, "") ?: "")

        pageLoadWatchdogJob?.cancel()
        connectJob?.cancel()
        showLoadingOverlay(getString(R.string.connecting))

        connectJob = activityScope.launch {
            val chosenUrl = withContext(Dispatchers.IO) {
                val candidates = mutableListOf<String>()
                if (targetLocal.isNotBlank()) candidates.add(targetLocal)
                if (targetTs.isNotBlank() && !candidates.contains(targetTs)) candidates.add(targetTs)
                if (lastWorking.isNotBlank() && !candidates.contains(lastWorking)) candidates.add(lastWorking)

                if (candidates.isEmpty()) return@withContext null

                val deferredProbes = candidates.map { url ->
                    async {
                        val host = try { Uri.parse(url).host } catch (e: Exception) { null }
                        val isLocal = TarsTlsPinning.isPrivateLanHost(host)
                        val timeout = if (isLocal) 900 else 1500
                        if (testEndpointReachable(url, timeoutMs = timeout)) url else null
                    }
                }

                val reachable = deferredProbes.awaitAll().filterNotNull()
                if (reachable.isEmpty()) return@withContext null

                if (targetLocal in reachable) return@withContext targetLocal
                if (targetTs in reachable) return@withContext targetTs
                reachable.first()
            }

            if (isFinishing || isDestroyed) return@launch

            if (chosenUrl != null && chosenUrl.isNotBlank()) {
                prefs.edit().putString(KEY_LAST_WORKING_URL, chosenUrl).apply()
                TarsSyncService.startService(this@MainActivity)
                val savedToken = prefs.getString(KEY_AUTH_TOKEN, "") ?: ""
                val urlWithToken = if (savedToken.isNotBlank() && !chosenUrl.contains("token=")) {
                    "${chosenUrl.trimEnd('/')}/?token=${Uri.encode(savedToken)}"
                } else {
                    chosenUrl
                }
                webView.loadUrl(urlWithToken)
                startPageLoadWatchdog(chosenUrl)
            } else {
                hideLoadingOverlay(immediate = true)
                showConnectionFailedDialog(if (targetLocal.isNotBlank()) targetLocal else targetTs)
            }
        }
    }

    private fun startPageLoadWatchdog(targetUrl: String) {
        pageLoadWatchdogJob?.cancel()
        pageLoadWatchdogJob = activityScope.launch {
            delay(4500L)
            if (isFinishing || isDestroyed) return@launch
            if (loadingLayout.visibility == View.VISIBLE) {
                hideLoadingOverlay(immediate = true)
                swipeRefresh.isRefreshing = false
                val curUrl = webView.url ?: ""
                if (curUrl.isBlank() || curUrl == "about:blank") {
                    showConnectionFailedDialog(targetUrl)
                }
            }
        }
    }

    private fun showConnectionFailedDialog(failedUrl: String) {
        if (isFinishing || isDestroyed) return
        dismissActiveDialogs()

        val displayFailed = failedUrl.substringBefore("?").trim().ifBlank { "servidor" }
        val options = arrayOf(
            "Escanear codigo QR de la PC (recomendado)",
            "Escanear red Wi-Fi automaticamente",
            "Ingresar IP o dominio manualmente"
        )

        activeDialog = MaterialAlertDialogBuilder(this)
            .setTitle("Sin conexion: $displayFailed")
            .setItems(options) { dialog, which ->
                dialog.dismiss()
                activeDialog = null
                when (which) {
                    0 -> launchQrScanner()
                    1 -> autoScanWifiAndConnect()
                    2 -> showSettingsDialog(isFirstRun = false)
                }
            }
            .setPositiveButton("Reintentar") { dialog, _ ->
                dialog.dismiss()
                activeDialog = null
                val savedLocal = prefs.getString(KEY_LOCAL_IP, "") ?: ""
                val savedTs = prefs.getString(KEY_TS_DOMAIN, "") ?: ""
                connectToBestNetwork(savedLocal, savedTs)
            }
            .setNegativeButton("Ajustes") { dialog, _ ->
                dialog.dismiss()
                activeDialog = null
                showSettingsDialog(isFirstRun = false)
            }
            .setCancelable(false)
            .show()
    }

    private fun saveAndConnect(localIp: String, tsDomain: String) {
        prefs.edit()
            .putString(KEY_LOCAL_IP, localIp)
            .putString(KEY_TS_DOMAIN, tsDomain)
            .apply()
        connectToBestNetwork(localIp, tsDomain)
    }

    private fun autoScanWifiAndConnect() {
        val localIp = getLocalWifiIpAddress()
        if (localIp == null) {
            Toast.makeText(this, "Conecta el Wi-Fi para buscar servidores TARS.", Toast.LENGTH_LONG).show()
            showSettingsDialog(isFirstRun = false)
            return
        }
        showLoadingOverlay("Escaneando red Wi-Fi...")
        val baseSubnet = localIp.substringBeforeLast(".") + "."

        scanSubnetForTars(
            baseSubnet,
            onFound = { foundUrl ->
                hideLoadingOverlay(immediate = true)
                Toast.makeText(this@MainActivity, "TARS encontrado: $foundUrl", Toast.LENGTH_SHORT).show()
                saveAndConnect(foundUrl, prefs.getString(KEY_TS_DOMAIN, "") ?: "")
            },
            onFinished = { found ->
                if (!found) {
                    hideLoadingOverlay(immediate = true)
                    Toast.makeText(this@MainActivity, "No se encontro ningun TARS activo en $baseSubnet*", Toast.LENGTH_LONG).show()
                    showConnectionFailedDialog("la red $baseSubnet*")
                }
            }
        )
    }

    private fun testEndpointReachable(baseUrl: String, timeoutMs: Int): Boolean {
        var conn: HttpURLConnection? = null
        return try {
            val probeUrl = "${baseUrl.trimEnd('/')}/api/health"
            val url = URL(probeUrl)
            if (!url.protocol.equals("https", ignoreCase = true) || !isAllowedTarsHost(url.host)) {
                return false
            }
            val httpsConn = url.openConnection() as HttpsURLConnection
            TarsTlsPinning.applyPinnedTls(httpsConn, prefs)
            conn = httpsConn

            httpsConn.connectTimeout = timeoutMs
            httpsConn.readTimeout = timeoutMs
            httpsConn.requestMethod = "GET"
            httpsConn.instanceFollowRedirects = false
            val tok = prefs.getString(KEY_AUTH_TOKEN, "") ?: ""
            if (tok.isNotBlank()) {
                httpsConn.setRequestProperty("X-TARS-Token", tok)
            }
            httpsConn.connect()
            val code = httpsConn.responseCode
            code in 200..399
        } catch (e: Exception) {
            false
        } finally {
            conn?.disconnect()
        }
    }

    private fun testTcpPortOpen(host: String, port: Int, timeoutMs: Int): Boolean {
        return try {
            Socket().use { sock ->
                sock.connect(InetSocketAddress(host, port), timeoutMs)
                true
            }
        } catch (e: Exception) {
            false
        }
    }

    private fun getLocalWifiIpAddress(): String? {
        try {
            val interfaces = NetworkInterface.getNetworkInterfaces() ?: return null
            for (intf in interfaces) {
                if (intf.isLoopback || !intf.isUp) continue
                for (addr in intf.inetAddresses) {
                    if (!addr.isLoopbackAddress && addr is Inet4Address) {
                        val host = addr.hostAddress ?: ""
                        if (TarsTlsPinning.isPrivateLanHost(host)) {
                            return host
                        }
                    }
                }
            }
        } catch (e: Exception) {}
        return null
    }

    private fun scanSubnetForTars(baseSubnet: String, onFound: (String) -> Unit, onFinished: (Boolean) -> Unit) {
        subnetScanJob?.cancel()
        subnetScanJob = activityScope.launch(Dispatchers.IO) {
            var found = false
            val candidateIps = (1..254).map { "$baseSubnet$it" }
            val sortedIps = candidateIps.sortedBy { ip ->
                val lastOctet = ip.substringAfterLast(".").toIntOrNull() ?: 0
                when {
                    lastOctet in 50..99 -> 0
                    lastOctet in 1..30 -> 1
                    lastOctet in 100..200 -> 2
                    else -> 3
                }
            }

            for (chunk in sortedIps.chunked(25)) {
                if (!isActive || found) break
                val jobs = chunk.map { ip ->
                    async {
                        val testUrl = "https://$ip:8443"
                        val hasPin = TarsTlsPinning.getPinnedFingerprint(prefs).isNotEmpty()
                        val reachable = if (hasPin) {
                            testEndpointReachable(testUrl, timeoutMs = 400)
                        } else {
                            testTcpPortOpen(ip, 8443, 300)
                        }
                        if (reachable) testUrl else null
                    }
                }
                val results = jobs.awaitAll()
                val detected = results.firstOrNull { it != null }
                if (detected != null) {
                    found = true
                    withContext(Dispatchers.Main) {
                        if (!isFinishing && !isDestroyed) {
                            onFound(detected)
                        }
                    }
                    break
                }
            }
            if (isActive) {
                withContext(Dispatchers.Main) {
                    if (!isFinishing && !isDestroyed) {
                        onFinished(found)
                    }
                }
            }
        }
    }

    private fun showSettingsDialog(isFirstRun: Boolean = false) {
        if (isFinishing || isDestroyed) return
        dismissActiveDialogs()

        val inflater = LayoutInflater.from(this)
        val dialogView = inflater.inflate(R.layout.dialog_settings, null)
        val editLocal = dialogView.findViewById<EditText>(R.id.editLocalIp)
        val editTs = dialogView.findViewById<EditText>(R.id.editTsDomain)
        val btnScanQr = dialogView.findViewById<View>(R.id.btnScanQr)
        val btnScan = dialogView.findViewById<View>(R.id.btnScanLan)

        btnScanQr?.setOnClickListener {
            launchQrScanner()
        }
        val progressScan = dialogView.findViewById<View>(R.id.progressScanLan)
        val textStatus = dialogView.findViewById<TextView>(R.id.textScanStatus)

        editLocal.setText(prefs.getString(KEY_LOCAL_IP, ""))
        editTs.setText(prefs.getString(KEY_TS_DOMAIN, ""))

        btnScan?.setOnClickListener {
            val localIp = getLocalWifiIpAddress()
            if (localIp == null) {
                textStatus?.text = "Conecta el Wi-Fi para buscar."
                return@setOnClickListener
            }
            val baseSubnet = localIp.substringBeforeLast(".") + "."
            btnScan.isEnabled = false
            progressScan?.visibility = View.VISIBLE
            textStatus?.text = "Buscando en $baseSubnet*..."

            scanSubnetForTars(
                baseSubnet,
                onFound = { foundUrl ->
                    editLocal.setText(foundUrl)
                    textStatus?.text = "Detectado: $foundUrl"
                    Toast.makeText(this@MainActivity, "Servidor TARS detectado", Toast.LENGTH_SHORT).show()
                },
                onFinished = { found ->
                    btnScan.isEnabled = true
                    progressScan?.visibility = View.GONE
                    if (!found) {
                        textStatus?.text = "No se encontro servidor en $baseSubnet*"
                    }
                }
            )
        }

        val builder = MaterialAlertDialogBuilder(this)
            .setTitle(R.string.settings_title)
            .setView(dialogView)
            .setCancelable(!isFirstRun)
            .setPositiveButton(R.string.btn_save) { dialog, _ ->
                val newLocal = editLocal.text?.toString()?.trim() ?: ""
                val newTs = editTs.text?.toString()?.trim() ?: ""

                prefs.edit()
                    .putString(KEY_LOCAL_IP, newLocal)
                    .putString(KEY_TS_DOMAIN, newTs)
                    .apply()

                dialog.dismiss()
                activeSettingsDialog = null
                connectToBestNetwork(newLocal, newTs)
            }
            .setOnDismissListener {
                subnetScanJob?.cancel()
                activeSettingsDialog = null
            }

        if (!isFirstRun) {
            builder.setNegativeButton(R.string.btn_cancel) { dialog, _ ->
                dialog.dismiss()
            }
        }

        activeSettingsDialog = builder.show()

        if (isFirstRun && editLocal.text.isNullOrBlank()) {
            mainHandler.postDelayed({
                if (!isFinishing && !isDestroyed && activeSettingsDialog?.isShowing == true) {
                    btnScan?.performClick()
                }
            }, 400L)
        }
    }

    private fun showExitOrSettingsDialog() {
        if (isFinishing || isDestroyed) return
        dismissActiveDialogs()

        activeDialog = MaterialAlertDialogBuilder(this)
            .setTitle("TARS")
            .setMessage("Deseas salir o reconfigurar las direcciones de red?")
            .setPositiveButton("Salir") { _, _ ->
                finish()
            }
            .setNeutralButton("Ajustes de Red") { _, _ ->
                showSettingsDialog(isFirstRun = false)
            }
            .setNegativeButton("Continuar", null)
            .setOnDismissListener {
                activeDialog = null
            }
            .show()
    }

    override fun onDestroy() {
        pageLoadWatchdogJob?.cancel()
        connectJob?.cancel()
        subnetScanJob?.cancel()
        activityScope.cancel()
        mainHandler.removeCallbacksAndMessages(null)
        dismissActiveDialogs()
        try {
            pendingWebPermissionRequest?.deny()
        } catch (e: Exception) {}
        pendingWebPermissionRequest = null
        try {
            filePathCallback?.onReceiveValue(null)
        } catch (e: Exception) {}
        filePathCallback = null
        releaseCallWakeLockInternal()
        stopNativeWakeWord()
        try {
            speechRecognizer?.destroy()
        } catch (e: Exception) {}
        speechRecognizer = null
        try {
            if (::webView.isInitialized) {
                webView.stopLoading()
                webView.removeJavascriptInterface("AndroidBridge")
                webView.webChromeClient = null
                webView.webViewClient = WebViewClient()
                (webView.parent as? ViewGroup)?.removeView(webView)
                webView.destroy()
            }
        } catch (e: Exception) {}
        super.onDestroy()
    }
}
