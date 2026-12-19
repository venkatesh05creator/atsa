package com.asta.client.protocol

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject

const val PROTOCOL_VERSION = "1.0.0"

val ANDROID_SUPPORTED_ACTIONS = listOf(
    "INSPECT_SCREEN",
    "GET_ACTIVE_WINDOW",
    "READ_ACCESSIBILITY_TREE",
    "CLICK_ELEMENT",
    "CLICK_COORDINATE",
    "TYPE_TEXT",
    "SCROLL",
    "CAPTURE_SCREEN_REGION",
    "WAIT_FOR_STATE",
)

@Serializable
data class MessageEnvelope(
    val message_id: String,
    val protocol_version: String,
    val message_type: String,
    val session_id: String,
    val device_id: String,
    val correlation_id: String,
    val timestamp: String,
    val payload: JsonObject,
)

@Serializable
data class UiNodeSnapshot(
    val text: String,
    val viewId: String,
    val className: String,
    val isPassword: Boolean,
    val enabled: Boolean,
    val children: List<UiNodeSnapshot> = emptyList(),
)
