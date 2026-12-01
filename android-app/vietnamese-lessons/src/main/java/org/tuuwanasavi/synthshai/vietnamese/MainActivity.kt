package org.tuuwanasavi.synthshai.vietnamese

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import org.tuuwanasavi.synthshai.lessons.LessonAssets
import org.tuuwanasavi.synthshai.lessons.VietnameseLessonScreen

/** Separate, text-only lesson app. No model, microphone, network, or action executor is used. */
class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            MaterialTheme(
                colorScheme = if (isSystemInDarkTheme()) darkColorScheme() else lightColorScheme()
            ) {
                Surface(Modifier.fillMaxSize()) {
                    Box(Modifier.fillMaxSize().safeDrawingPadding()) {
                        val libraryResult = remember { runCatching { LessonAssets.load(assets) } }
                        val library = libraryResult.getOrNull()
                        if (library != null) {
                            VietnameseLessonScreen(library = library, onClose = { finish() })
                        } else {
                            Column(
                                Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(20.dp),
                                verticalArrangement = Arrangement.spacedBy(12.dp)
                            ) {
                                Text("Vietnamese lessons unavailable", style = MaterialTheme.typography.headlineSmall)
                                Text("144 HOLD · No lesson was loaded.")
                                Text(libraryResult.exceptionOrNull()?.message ?: "The bundled lesson assets could not be read.")
                                Button(onClick = { finish() }) { Text("Close") }
                            }
                        }
                    }
                }
            }
        }
    }
}
