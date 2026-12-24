import java.security.MessageDigest

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

// Phone builds remain ARM64; emulator CI selects its matching native ABI.
val shaiAbi = providers.gradleProperty("shaiAbi").getOrElse("arm64-v8a")
require(shaiAbi in setOf("arm64-v8a", "x86_64")) { "Unsupported SHAI ABI" }

android {
    namespace = "org.tuuwanasavi.synthshai"
    compileSdk = 35

    defaultConfig {
        applicationId = "org.tuuwanasavi.synthshai"
        minSdk = 26
        targetSdk = 35
        versionCode = 11
        versionName = "0.3.5-source-reader"
        applicationIdSuffix = ".localchat.sourcereader"
        ndk { abiFilters += shaiAbi }
        externalNativeBuild {
            cmake {
                arguments += "-DANDROID_SUPPORT_FLEXIBLE_PAGE_SIZES=ON"
                // Speed: build the native AI engine (chat.cpp, llama.cpp, ggml) optimized (-O3, Release) even in the debug APK.
                // The debug APK itself stays debuggable and debug-signed; only the C/C++ compiler optimization changes.
                arguments += "-DCMAKE_BUILD_TYPE=Release"
            }
        }
    }

    ndkVersion = "27.2.12479018"
    externalNativeBuild {
        cmake {
            path = file("src/main/cpp/CMakeLists.txt")
            version = "3.22.1"
        }
    }
    buildTypes {
        getByName("release") {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    buildFeatures {
        compose = true
        buildConfig = true  // BuildConfig.DEBUG gates detailed error logging (debug builds only)
    }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2024.10.01"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.activity:activity-compose:1.9.3")
    testImplementation("junit:junit:4.13.2")
    // Real JSON parsing for the shared Vietnamese fixtures (round 4, Gemini); test-only, already in the offline Gradle cache.
    testImplementation("com.google.code.gson:gson:2.10.1")
}

// Bundle exact source inputs at build time; never include private device files.
val sourceInputs = listOf(
    "src/main/java/org/tuuwanasavi/synthshai/LocalEngine.kt",
    "src/main/java/org/tuuwanasavi/synthshai/ChatHistoryCodec.kt",
    "src/main/java/org/tuuwanasavi/synthshai/MainActivity.kt",
    "src/main/cpp/chat.cpp"
)
val sourceAssets = layout.buildDirectory.dir("generated/sourceReaderAssets")
val bundleReadOnlySource by tasks.registering {
    inputs.files(sourceInputs.map { file(it) })
    outputs.dir(sourceAssets)
    doLast {
        val target = sourceAssets.get().dir("source_reader").asFile
        target.deleteRecursively()
        target.mkdirs()
        sourceInputs.forEach { path ->
            val input = file(path)
            val bytes = input.readBytes()
            require(bytes.size <= 65536)
            target.resolve(input.name).writeBytes(bytes)
            val hash = MessageDigest.getInstance("SHA-256").digest(bytes)
                .joinToString("") { "%02x".format(it) }
            target.resolve(input.name + ".sha256").writeText(hash)
        }
    }
}
android.sourceSets.getByName("main").assets.srcDir(sourceAssets)
tasks.named("preBuild").configure { dependsOn(bundleReadOnlySource) }

// Shared SHAI persona: ONE file at the repository root, copied into the assets so the app and every other build read the same text.
val personaAssets = layout.buildDirectory.dir("generated/personaAssets")
val bundleShaiPersona by tasks.registering(Sync::class) {
    from(file("../../shai_persona/SHAI_PERSONA.txt"))
    into(personaAssets.map { it.dir("shai_persona") })
}
android.sourceSets.getByName("main").assets.srcDir(personaAssets)
tasks.named("preBuild").configure { dependsOn(bundleShaiPersona) }
