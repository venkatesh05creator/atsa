package com.asta.client.voice

class AndroidVoiceController {
    var microphoneAuthorized: Boolean = false
        private set
    var isListening: Boolean = false
        private set
    var isInterrupted: Boolean = false
        private set

    fun updatePermission(granted: Boolean) {
        microphoneAuthorized = granted
        if (!granted) {
            isListening = false
        }
    }

    fun startListening() {
        if (!microphoneAuthorized) {
            throw SecurityException("RECORD_AUDIO permission not granted (SEC_006).")
        }
        isInterrupted = false
        isListening = true
    }

    fun interrupt() {
        isListening = false
        isInterrupted = true
    }
}
