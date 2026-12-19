package com.asta.client.ui

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.media.projection.MediaProjectionManager
import android.os.Bundle
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.ViewModelProvider
import com.asta.client.capture.AstaMediaProjectionService

class MainActivity : AppCompatActivity() {

    private lateinit var viewModel: SessionViewModel

    private val projectionLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        if (result.resultCode == Activity.RESULT_OK && result.data != null) {
            viewModel.screenCapturePermission = AndroidPermissionState.GRANTED
            val svcIntent = Intent(this, AstaMediaProjectionService::class.java).apply {
                putExtra(AstaMediaProjectionService.EXTRA_RESULT_CODE, result.resultCode)
                putExtra(AstaMediaProjectionService.EXTRA_DATA, result.data)
            }
            startForegroundService(svcIntent)
        } else {
            viewModel.onPermissionRevoked()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        viewModel = ViewModelProvider(this)[SessionViewModel::class.java]

        val status = TextView(this).apply {
            text = "ASTA Android Client · Capture: ${viewModel.screenCapturePermission}"
        }
        val consentBtn = Button(this).apply {
            text = "Authorize Screen Session"
            setOnClickListener {
                val mgr = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
                projectionLauncher.launch(mgr.createScreenCaptureIntent())
            }
        }
        val stopBtn = Button(this).apply {
            text = "EMERGENCY STOP"
            setOnClickListener {
                viewModel.onPermissionRevoked()
                stopService(Intent(this@MainActivity, AstaMediaProjectionService::class.java))
                status.text = "EMERGENCY STOP ACTIVATED"
            }
        }

        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(status)
            addView(consentBtn)
            addView(stopBtn)
        }
        setContentView(layout)
    }
}
