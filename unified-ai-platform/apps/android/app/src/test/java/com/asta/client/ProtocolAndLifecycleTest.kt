package com.asta.client

import androidx.lifecycle.SavedStateHandle
import com.asta.client.network.BrainWebSocketClient
import com.asta.client.protocol.PROTOCOL_VERSION
import com.asta.client.ui.AndroidPermissionState
import com.asta.client.ui.SessionViewModel
import com.asta.client.voice.AndroidVoiceController
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ProtocolAndLifecycleTest {

    @Test
    fun authHelloUsesSupportedProtocolAndAndroidPlatform() {
        val client = BrainWebSocketClient("ws://127.0.0.1:8000/ws", "android-1", {}, {})
        val hello = client.buildAuthHello("secret-token")
        assertEquals(PROTOCOL_VERSION, hello.protocol_version)
        assertEquals("AUTH_HELLO", hello.message_type)
        assertTrue(hello.payload.toString().contains("ANDROID"))
    }

    @Test
    fun rotationPreservesSessionAndPermissionWithdrawalClearsTask() {
        val handle = SavedStateHandle()
        val vm = SessionViewModel(handle)
        vm.sessionId = "sess-android-1"
        vm.activeTaskId = "task-99"
        vm.screenCapturePermission = AndroidPermissionState.GRANTED

        // Simulate Activity recreation after rotation with same SavedStateHandle
        val recreated = SessionViewModel(handle)
        assertEquals("sess-android-1", recreated.sessionId)
        assertEquals("task-99", recreated.activeTaskId)
        assertEquals(AndroidPermissionState.GRANTED, recreated.screenCapturePermission)

        recreated.onPermissionRevoked()
        assertEquals(AndroidPermissionState.REVOKED, recreated.screenCapturePermission)
        assertNull(recreated.activeTaskId)
    }

    @Test(expected = SecurityException::class)
    fun voiceRequiresMicrophonePermission() {
        val voice = AndroidVoiceController()
        voice.startListening()
    }

    @Test
    fun voiceInterruptStopsListening() {
        val voice = AndroidVoiceController()
        voice.updatePermission(true)
        voice.startListening()
        assertTrue(voice.isListening)
        voice.interrupt()
        assertFalse(voice.isListening)
        assertTrue(voice.isInterrupted)
    }
}
