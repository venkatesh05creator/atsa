package com.asta.client.accessibility

import android.accessibilityservice.AccessibilityService
import android.content.Intent
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import com.asta.client.protocol.UiNodeSnapshot

class AstaAccessibilityService : AccessibilityService() {

    @Volatile
    var isConnected: Boolean = false
        private set

    override fun onServiceConnected() {
        super.onServiceConnected()
        isConnected = true
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        // Event-driven only; never extracts password fields
    }

    override fun onInterrupt() {
        isConnected = false
    }

    override fun onUnbind(intent: Intent?): Boolean {
        // Permission withdrawn or service disabled by user
        isConnected = false
        return super.onUnbind(intent)
    }

    fun captureSafeTree(maxDepth: Int = 4): UiNodeSnapshot? {
        if (!isConnected) return null
        val root = rootInActiveWindow ?: return null
        return extractNode(root, 0, maxDepth)
    }

    companion object {
        fun extractNode(node: AccessibilityNodeInfo, depth: Int, maxDepth: Int): UiNodeSnapshot {
            // SEC_008: Never extract text or viewId from password fields
            if (node.isPassword) {
                return UiNodeSnapshot(
                    text = "[REDACTED_PASSWORD_FIELD]",
                    viewId = "",
                    className = node.className?.toString() ?: "",
                    isPassword = true,
                    enabled = node.isEnabled,
                    children = emptyList(),
                )
            }

            val children = mutableListOf<UiNodeSnapshot>()
            if (depth < maxDepth) {
                for (i in 0 until node.childCount) {
                    val child = node.getChild(i) ?: continue
                    children.add(extractNode(child, depth + 1, maxDepth))
                }
            }
            return UiNodeSnapshot(
                text = node.text?.toString() ?: "",
                viewId = node.viewIdResourceName ?: "",
                className = node.className?.toString() ?: "",
                isPassword = false,
                enabled = node.isEnabled,
                children = children,
            )
        }
    }
}
