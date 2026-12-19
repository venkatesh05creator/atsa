package com.asta.client.network

import com.asta.client.protocol.ANDROID_SUPPORTED_ACTIONS
import com.asta.client.protocol.MessageEnvelope
import com.asta.client.protocol.PROTOCOL_VERSION
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import java.time.Instant
import java.util.UUID

class BrainWebSocketClient(
    private val serverUrl: String,
    private val deviceId: String,
    private val onMessage: (MessageEnvelope) -> Unit,
    private val onClosed: (String) -> Unit,
) {
    private val client = OkHttpClient()
    private val json = Json { ignoreUnknownKeys = false }
    private var socket: WebSocket? = null

    fun connect(bearerToken: String) {
        require(serverUrl.startsWith("wss://") || serverUrl.startsWith("ws://127.0.0.1") || serverUrl.startsWith("ws://10.0.2.2")) {
            "Remote connections must use encrypted wss:// (ARCH_012, SEC_014)."
        }
        val req = Request.Builder().url(serverUrl).build()
        socket = client.newWebSocket(req, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                val hello = buildAuthHello(bearerToken)
                webSocket.send(json.encodeToString(hello))
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                val env = json.decodeFromString<MessageEnvelope>(text)
                onMessage(env)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                onClosed(reason)
            }
        })
    }

    fun buildAuthHello(bearerToken: String): MessageEnvelope {
        val payload = buildJsonObject {
            put("token", JsonPrimitive(bearerToken))
            put("platform", JsonPrimitive("ANDROID"))
            put("supported_actions", JsonArray(ANDROID_SUPPORTED_ACTIONS.map { JsonPrimitive(it) }))
        }
        return MessageEnvelope(
            message_id = UUID.randomUUID().toString(),
            protocol_version = PROTOCOL_VERSION,
            message_type = "AUTH_HELLO",
            session_id = "unauthenticated",
            device_id = deviceId,
            correlation_id = UUID.randomUUID().toString(),
            timestamp = Instant.now().toString(),
            payload = payload,
        )
    }

    fun sendEmergencyStop(sessionId: String) {
        val stop = MessageEnvelope(
            message_id = UUID.randomUUID().toString(),
            protocol_version = PROTOCOL_VERSION,
            message_type = "EMERGENCY_STOP",
            session_id = sessionId,
            device_id = deviceId,
            correlation_id = UUID.randomUUID().toString(),
            timestamp = Instant.now().toString(),
            payload = buildJsonObject {},
        )
        socket?.send(json.encodeToString(stop))
    }

    fun disconnect() {
        socket?.close(1000, "Client disconnected")
        socket = null
    }
}
