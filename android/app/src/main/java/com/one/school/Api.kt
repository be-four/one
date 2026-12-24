package com.one.school

import android.os.Handler
import android.os.Looper
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.net.CookieManager
import java.net.CookiePolicy
import java.net.SocketTimeoutException
import java.net.URI
import java.util.Locale
import java.util.concurrent.Executors
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLException

/** Result of an authenticated native JSON or text API request. Status 0 is a transport error. */
data class ApiResult(val status: Int, val data: Any?, val error: String? = null)

/**
 * The ONE Android client trusts the system TLS trust store. Cookies are held
 * only in memory for this app's process and are never written to preferences.
 * No redirects, custom CAs, API keys, authentication material in logs, or
 * cleartext traffic. All callbacks are delivered to Android's main thread.
 */
object Api {
    const val BASE_URL = "https://one-school-pi.vercel.app"
    private const val CONNECT_TIMEOUT_MS = 12_000
    private const val READ_TIMEOUT_MS = 25_000
    private const val MAX_RESPONSE_BYTES = 8 * 1024 * 1024
    private const val MAX_REQUEST_BYTES = 2 * 1024 * 1024

    private val cookieStore = CookieManager(null, CookiePolicy.ACCEPT_ORIGINAL_SERVER)
    private val sessionLock = Any()
    private var sessionEpoch = 0L
    // Serial execution preserves cookie ordering between login, password
    // rotation, normal operations and logout. The UI never blocks on network IO.
    private val executor = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())
    private val methods = setOf("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")

    fun clearSession() {
        synchronized(sessionLock) {
            sessionEpoch++
            cookieStore.cookieStore.removeAll()
        }
    }

    fun call(method: String, path: String, body: JSONObject? = null, callback: (ApiResult) -> Unit) {
        val epoch = synchronized(sessionLock) { sessionEpoch }
        val payload = try {
            body?.toString()?.toByteArray(Charsets.UTF_8)
        } catch (_: Exception) {
            main.post { callback(ApiResult(0, null, "Invalid request data.")) }
            return
        }
        executor.execute {
            val result = if (!isCurrent(epoch)) {
                payload?.fill(0)
                ApiResult(401, null, "Session ended. Sign in again.")
            } else {
                request(method, path, payload, epoch)
            }
            main.post {
                // Don't deliver sensitive data from an account that signed out
                // or switched while a network request was queued/in-flight.
                callback(if (isCurrent(epoch)) result else ApiResult(401, null, "Session ended. Sign in again."))
            }
        }
    }

    private fun isCurrent(epoch: Long): Boolean =
        synchronized(sessionLock) { epoch == sessionEpoch }

    private fun target(path: String): URI {
        // Accept only known API namespace paths on the single fixed host.
        // Reject fragments, authority overrides and traversal (including encoded).
        require(path.startsWith("/api/") || path == "/health/live" || path == "/health/ready")
        require(!path.startsWith("//") && !path.contains('\\') && !path.contains('\r') && !path.contains('\n'))
        val uri = URI(BASE_URL + path)
        require(uri.scheme == "https" && uri.host == "one-school-pi.vercel.app" && uri.port == -1)
        require(uri.userInfo == null && uri.fragment == null)
        val decodedPath = uri.path ?: throw IllegalArgumentException("Invalid path")
        require(decodedPath.startsWith("/api/") || decodedPath == "/health/live" || decodedPath == "/health/ready")
        require(decodedPath.split('/').none { it == ".." || it == "." })
        require(decodedPath.none { it == '\u0000' || it == '\\' })
        return uri
    }

    private fun request(method: String, path: String, payload: ByteArray?, epoch: Long): ApiResult {
        var connection: HttpsURLConnection? = null
        try {
            val verb = method.uppercase(Locale.ROOT)
            require(verb in methods)
            val uri = target(path)
            if (payload != null) require(payload.size <= MAX_REQUEST_BYTES)
            val conn = uri.toURL().openConnection() as HttpsURLConnection
            connection = conn
            conn.requestMethod = verb
            conn.connectTimeout = CONNECT_TIMEOUT_MS
            conn.readTimeout = READ_TIMEOUT_MS
            conn.instanceFollowRedirects = false
            conn.useCaches = false
            conn.setRequestProperty("Accept", "application/json, text/plain, text/csv")
            conn.setRequestProperty("Cache-Control", "no-store")
            conn.setRequestProperty("X-One-Action", "1")
            conn.setRequestProperty("Origin", BASE_URL)
            synchronized(sessionLock) {
                if (epoch != sessionEpoch) return ApiResult(401, null, "Session ended. Sign in again.")
                // Avoid replacing Android's process-wide CookieHandler.
                for ((name, values) in cookieStore.get(uri, emptyMap())) {
                    if (name.equals("Cookie", ignoreCase = true)) {
                        conn.setRequestProperty(name, values.joinToString("; "))
                    }
                }
            }
            if (payload != null) {
                require(verb !in setOf("GET", "HEAD", "OPTIONS"))
                conn.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                conn.doOutput = true
                conn.setFixedLengthStreamingMode(payload.size)
                conn.outputStream.use { it.write(payload) }
            }

            val status = conn.responseCode
            if (status in 300..399) {
                return ApiResult(status, null, "Unexpected redirect from the school service.")
            }
            synchronized(sessionLock) {
                if (epoch != sessionEpoch) return ApiResult(401, null, "Session ended. Sign in again.")
                // Process only cookies set by the configured HTTPS endpoint.
                cookieStore.put(uri, conn.headerFields)
            }
            val input = if (status in 200..299) conn.inputStream else conn.errorStream
            val text = input?.use { stream ->
                val buffer = ByteArray(8192)
                val output = ByteArrayOutputStream()
                var total = 0
                while (true) {
                    val count = stream.read(buffer)
                    if (count < 0) break
                    total += count
                    if (total > MAX_RESPONSE_BYTES) throw ResponseTooLarge()
                    output.write(buffer, 0, count)
                }
                output.toString(Charsets.UTF_8.name())
            }.orEmpty()
            val rawType = conn.contentType.orEmpty().lowercase(Locale.ROOT)
            val data = if (text.isBlank()) null else if (rawType.contains("json")) {
                try {
                    val parsed = JSONTokener(text).nextValue()
                    if (parsed === JSONObject.NULL) null else parsed
                } catch (_: Exception) {
                    return ApiResult(status, null, "The school service returned an invalid response.")
                }
            } else if (status in 200..299) {
                // CSV responses are returned as text for native
                // rendering/export. The client never constructs a WebView.
                text
            } else {
                null
            }
            return if (status in 200..299) {
                ApiResult(status, data)
            } else {
                ApiResult(status, null, errorMessage(status, data))
            }
        } catch (_: SocketTimeoutException) {
            return ApiResult(0, null, "Connection timed out. Check your network and try again.")
        } catch (_: SSLException) {
            return ApiResult(0, null, "Secure connection could not be verified.")
        } catch (_: ResponseTooLarge) {
            return ApiResult(0, null, "The response is too large. Narrow the selected records.")
        } catch (_: IllegalArgumentException) {
            return ApiResult(0, null, "Invalid request.")
        } catch (_: IOException) {
            return ApiResult(0, null, "Could not reach ONE. Check your internet connection.")
        } catch (_: Exception) {
            return ApiResult(0, null, "The request could not be completed safely.")
        } finally {
            connection?.disconnect()
            payload?.fill(0)
        }
    }

    private fun errorMessage(status: Int, value: Any?): String {
        // Server-side validation messages are bounded and do not echo rejected
        // inputs. Avoid exposing raw HTML, provider traces or password values.
        if (status in 500..599) return "ONE is temporarily unavailable. Please try again."
        if (status == 401) return "Sign in again. Your username or password may be incorrect."
        if (status == 429) return "Too many requests. Wait a moment and try again."
        val detail = (value as? JSONObject)?.opt("detail")
        if (detail is String && detail.isNotBlank()) {
            return detail.replace(Regex("""[\r\n\p{Cntrl}]+"""), " ").take(300)
        }
        if (detail is JSONArray) {
            val fields = mutableListOf<String>()
            for (i in 0 until minOf(detail.length(), 5)) {
                val field = detail.optJSONObject(i)?.optJSONArray("loc") ?: continue
                if (field.length() > 0) {
                    val name = field.optString(field.length() - 1)
                    if (name.matches(Regex("[A-Za-z0-9_ -]{1,80}"))) fields.add(name.replace('_', ' '))
                }
            }
            if (fields.isNotEmpty()) return "Please check: ${fields.distinct().joinToString(", ")}."
        }
        return when (status) {
            403 -> "You do not have permission for this action."
            404 -> "The requested record could not be found."
            409 -> "The record changed or already exists. Refresh and retry."
            422 -> "Please check the information entered."
            else -> "Request failed ($status)."
        }
    }

    private class ResponseTooLarge : IOException()
}
