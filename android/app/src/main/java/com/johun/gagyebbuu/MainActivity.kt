package com.johun.gagyebbuu

import android.Manifest
import android.annotation.SuppressLint
import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.ContentValues
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.MediaStore
import android.webkit.JavascriptInterface
import android.webkit.RenderProcessGoneDetail
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.graphics.ColorUtils
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import org.json.JSONTokener

/**
 * 웹앱(BASE_URL)을 그대로 보여주는 얇은 껍데기. 화면과 기능은 모두 웹에 있으므로 웹이 바뀌어도
 * 이 앱은 업데이트할 필요가 없다. 앱이 하는 일은 (1) 로그인 토큰을 알림 감지·푸시와 공유하고
 * (2) 웹에서 부를 수 있는 몇 가지 기기 기능(window.GagyebbuuAndroid)을 제공하는 것뿐이다.
 *
 * v1.2~1.3 은 크롬 TWA 였는데, 로그인과 웹 푸시가 브라우저에 묶여 브라우저를 바꾸면 둘 다 끊겼다.
 * v2.0 부터는 시스템 WebView 와 FCM 을 써서 어떤 브라우저가 깔려 있든 상관없다.
 */
class MainActivity : ComponentActivity() {
    private lateinit var root: FrameLayout
    private lateinit var webView: WebView
    private lateinit var prefs: Prefs
    private var fileCallback: ValueCallback<Array<Uri>>? = null

    private val pickFile = registerForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        fileCallback?.onReceiveValue(if (uri != null) arrayOf(uri) else null)
        fileCallback = null
    }
    private val askNotifications = registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = Prefs(this)
        Notifier.ensureChannels(this)
        HealthWorker.schedule(this)
        PushSyncWorker.schedule(this) // 앱 업데이트 등으로 등록이 빠졌어도 앱을 열면 바로 맞춰진다

        WindowCompat.setDecorFitsSystemWindows(window, false)
        root = FrameLayout(this)
        webView = WebView(this)
        applyBarColor(getColor(R.color.app_bg))
        root.addView(webView, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT))
        setContentView(root)
        // 상태바/내비게이션바/키보드 영역만큼 안쪽으로 (웹 화면이 시스템 바 아래로 들어가지 않게)
        ViewCompat.setOnApplyWindowInsetsListener(root) { v, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            val ime = insets.getInsets(WindowInsetsCompat.Type.ime())
            v.setPadding(bars.left, bars.top, bars.right, maxOf(bars.bottom, ime.bottom))
            WindowInsetsCompat.CONSUMED
        }

        webView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            userAgentString = "$userAgentString GagyebbuuApp/${BuildConfig.VERSION_NAME}"
        }
        webView.addJavascriptInterface(Bridge(), "GagyebbuuAndroid")
        webView.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean =
                handleExternalUrl(request.url)

            override fun onPageFinished(view: WebView, url: String?) = syncToken()

            // 메모리가 부족하면 시스템이 웹 화면 프로세스만 끝낸다. 처리하지 않으면 앱 전체가 죽는다
            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                recreate()
                return true
            }
        }
        webView.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
                fileCallback?.onReceiveValue(null)
                fileCallback = callback
                return try {
                    pickFile.launch("*/*"); true
                } catch (e: ActivityNotFoundException) {
                    fileCallback = null; false
                }
            }
        }

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (webView.canGoBack()) webView.goBack() else finish()
            }
        })

        if (savedInstanceState == null || webView.restoreState(savedInstanceState) == null) webView.loadUrl(urlFor(intent))
        if (Build.VERSION.SDK_INT >= 33 && !Notifier.canNotify(this)) askNotifications.launch(Manifest.permission.POST_NOTIFICATIONS)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.getStringExtra(EXTRA_PATH) != null || intent.data != null) webView.loadUrl(urlFor(intent))
    }

    override fun onPause() {
        super.onPause()
        syncToken()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        webView.saveState(outState)
    }

    override fun onDestroy() {
        webView.destroy()
        super.onDestroy()
    }

    /** 알림(EXTRA_PATH)이나 초대 링크로 열렸으면 그 화면, 아니면 첫 화면. */
    private fun urlFor(intent: Intent?): String {
        val home = BuildConfig.BASE_URL + "/"
        // 최근 앱 목록에서 다시 열면 예전 알림의 intent 가 그대로 오므로 무시한다
        if (intent == null || intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY != 0) return home
        val path = intent.getStringExtra(EXTRA_PATH)
        if (path != null && path.startsWith("/") && !path.startsWith("//")) return BuildConfig.BASE_URL + path
        val data = intent.data
        if (data != null && data.scheme == "https" && isOurs(data)) return data.toString()
        return home
    }

    private fun isOurs(uri: Uri) = uri.host == Uri.parse(BuildConfig.BASE_URL).host

    /** 웹앱/카카오 로그인 주소는 앱 안에서, 그 밖의 링크와 앱 호출(intent://, kakaotalk:// 등)은 밖으로. */
    private fun handleExternalUrl(uri: Uri): Boolean {
        if (uri.scheme == "http" || uri.scheme == "https") {
            val host = uri.host.orEmpty()
            val kakao = host == "kakao.com" || host.endsWith(".kakao.com")
            if (uri.scheme == "https" && (isOurs(uri) || kakao)) return false
            openOutside(Intent(Intent.ACTION_VIEW, uri))
            return true
        }
        if (uri.scheme == "intent") {
            val intent = try {
                Intent.parseUri(uri.toString(), Intent.URI_INTENT_SCHEME)
            } catch (e: Exception) {
                return true // 잘못된 intent 주소는 무시
            }
            // 웹 페이지가 이 앱의 비공개 화면 등을 지목해 열지 못하게 브라우저와 같은 제한을 둔다
            intent.addCategory(Intent.CATEGORY_BROWSABLE)
            intent.component = null
            intent.selector = null
            if (!openOutside(intent)) {
                val fallback = intent.getStringExtra("browser_fallback_url")?.let(Uri::parse)
                val pkg = intent.`package`
                when {
                    fallback != null && fallback.scheme != "intent" -> if (!handleExternalUrl(fallback)) webView.loadUrl(fallback.toString())
                    pkg != null -> openOutside(Intent(Intent.ACTION_VIEW, Uri.parse("market://details?id=$pkg")))
                }
            }
            return true
        }
        openOutside(Intent(Intent.ACTION_VIEW, uri))
        return true
    }

    private fun openOutside(intent: Intent): Boolean = try {
        startActivity(intent); true
    } catch (e: ActivityNotFoundException) {
        false
    } catch (e: SecurityException) {
        false
    }

    /** 웹앱이 저장한 로그인 토큰을 알림 감지·푸시가 쓸 수 있게 옮겨 둔다. 로그아웃하면 같이 지워진다. */
    private fun syncToken() {
        if (!isOurs(Uri.parse(webView.url ?: return))) return
        webView.evaluateJavascript("localStorage.getItem('jwt_token')") { raw ->
            val token = try { JSONTokener(raw).nextValue() as? String } catch (e: Exception) { null }
            if (token != prefs.token) {
                prefs.token = token
                PushSyncWorker.schedule(this)
                if (token != null) UploadWorker.schedule(this)
            }
            if (token != null && !prefs.introShown && !isFinishing) showIntro()
        }
    }

    private fun showIntro() {
        prefs.introShown = true
        AlertDialog.Builder(this)
            .setTitle("문자·카드 알림으로 자동 기록")
            .setMessage("문자나 카드앱 알림에서 지출·입금을 찾아 바로 등록할 수 있게 도와드려요.\n\n어떤 앱의 알림을 읽을지 지금 고를까요? (나중에 설정 > 알림 자동 감지에서도 할 수 있어요)")
            .setPositiveButton("설정하기") { _, _ -> startActivity(Intent(this, SettingsActivity::class.java)) }
            .setNegativeButton("나중에", null)
            .show()
    }

    /** 상태바·내비게이션바 뒤에 보이는 색. 웹의 배경색과 맞춰 화면이 이어져 보이게 한다. */
    private fun applyBarColor(color: Int) {
        root.setBackgroundColor(color)
        webView.setBackgroundColor(color)
        val light = ColorUtils.calculateLuminance(color) > 0.5
        WindowCompat.getInsetsController(window, window.decorView).apply {
            isAppearanceLightStatusBars = light
            isAppearanceLightNavigationBars = light
        }
    }

    /** 웹에서 window.GagyebbuuAndroid.xxx() 로 부르는 기능. 웹 쪽은 이 객체가 있을 때만 앱 전용 메뉴를 보여준다. */
    inner class Bridge {
        @JavascriptInterface
        fun openSettings() = runOnUiThread { startActivity(Intent(this@MainActivity, SettingsActivity::class.java)) }

        @JavascriptInterface
        fun appVersion(): String = BuildConfig.VERSION_NAME

        /** 상대방 활동 알림 켜기/끄기. 알림 권한이 없으면 요청하고 "need_permission". */
        @JavascriptInterface
        fun setPushEnabled(on: Boolean): String {
            prefs.partnerPush = on
            PushSyncWorker.schedule(this@MainActivity)
            if (on && !Notifier.canNotify(this@MainActivity)) {
                if (Build.VERSION.SDK_INT >= 33) runOnUiThread { askNotifications.launch(Manifest.permission.POST_NOTIFICATIONS) }
                return "need_permission"
            }
            return "ok"
        }

        @JavascriptInterface
        fun getPushEnabled(): Boolean = prefs.partnerPush && Notifier.canNotify(this@MainActivity)

        /** 웹 테마(라이트/다크)가 바뀔 때 배경색(#RRGGBB)을 받는다. */
        @JavascriptInterface
        fun setBarColor(color: String) {
            val parsed = try { Color.parseColor(color.trim()) } catch (e: IllegalArgumentException) { return }
            runOnUiThread { if (!isDestroyed) applyBarColor(parsed) }
        }

        /** blob 다운로드 대신: 텍스트 파일을 다운로드 폴더에 저장한다. */
        @JavascriptInterface
        fun saveText(content: String, fileName: String, mime: String) {
            val ok = try {
                if (Build.VERSION.SDK_INT >= 29) {
                    val values = ContentValues().apply {
                        put(MediaStore.Downloads.DISPLAY_NAME, fileName.replace('/', '_'))
                        put(MediaStore.Downloads.MIME_TYPE, mime)
                    }
                    val uri = contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                    uri != null && contentResolver.openOutputStream(uri)?.use {
                        it.write(byteArrayOf(0xEF.toByte(), 0xBB.toByte(), 0xBF.toByte())) // 엑셀에서 한글이 깨지지 않게 BOM
                        it.write(content.toByteArray(Charsets.UTF_8))
                    } != null
                } else {
                    val send = Intent(Intent.ACTION_SEND).setType(mime)
                        .putExtra(Intent.EXTRA_TITLE, fileName).putExtra(Intent.EXTRA_TEXT, content)
                    runOnUiThread { openOutside(Intent.createChooser(send, fileName)) }
                    return
                }
            } catch (e: Exception) { false }
            runOnUiThread {
                Toast.makeText(this@MainActivity, if (ok) "다운로드 폴더에 $fileName 파일을 저장했어요" else "파일을 저장하지 못했어요", Toast.LENGTH_LONG).show()
            }
        }
    }

    companion object {
        // FCM 알림의 data 키('path')와 같아야 한다 (fcm.py). 앱이 꺼져 있을 때 누른 알림은 시스템이 data 를 이 이름의 extra 로 넘긴다
        const val EXTRA_PATH = "path"
    }
}
