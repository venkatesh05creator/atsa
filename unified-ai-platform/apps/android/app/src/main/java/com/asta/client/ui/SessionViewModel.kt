package com.asta.client.ui

import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel

enum class AndroidPermissionState {
    GRANTED,
    REVOKED,
}

class SessionViewModel(private val savedState: SavedStateHandle) : ViewModel() {

    var sessionId: String
        get() = savedState.get<String>(KEY_SESSION_ID) ?: ""
        set(value) = savedState.set(KEY_SESSION_ID, value)

    var activeTaskId: String?
        get() = savedState.get<String?>(KEY_TASK_ID)
        set(value) = savedState.set(KEY_TASK_ID, value)

    var screenCapturePermission: AndroidPermissionState
        get() = AndroidPermissionState.valueOf(
            savedState.get<String>(KEY_CAPTURE_PERM) ?: AndroidPermissionState.REVOKED.name
        )
        set(value) = savedState.set(KEY_CAPTURE_PERM, value.name)

    fun onPermissionRevoked() {
        screenCapturePermission = AndroidPermissionState.REVOKED
        activeTaskId = null
    }

    companion object {
        private const val KEY_SESSION_ID = "session_id"
        private const val KEY_TASK_ID = "task_id"
        private const val KEY_CAPTURE_PERM = "capture_perm"
    }
}
