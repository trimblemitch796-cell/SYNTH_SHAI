plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// OutputGuard needs its two helper files (Vietnamese rules and the SYNTH code registry), so all three travel together.
val syncSharedGuard = tasks.register<Sync>("syncSharedGuard") {
    from("../../android-app/app/src/main/java/org/tuuwanasavi/synthshai") {
        include("OutputGuard.kt", "VietnameseRules.kt", "SynthCodeRegistry.kt")
        into("org/tuuwanasavi/synthshai")
    }
    into(layout.buildDirectory.dir("generated/shared-guard/kotlin"))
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
        versionCode = 7
        versionName = "0.9.1-output-guard"
        applicationIdSuffix = ".localchat.reviewedqwen09"
        ndk { abiFilters += shaiAbi }
        externalNativeBuild { cmake { arguments += "-DANDROID_SUPPORT_FLEXIBLE_PAGE_SIZES=ON" } }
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
    }

    // The ONE shared output guard. These files live only in android-app; they are copied into build/ at build time
    // (never into git) so the voice app and the text-chat app run exactly the same rules. Do not add a second copy here.
    sourceSets.getByName("main").java.srcDir(layout.buildDirectory.dir("generated/shared-guard/kotlin"))
}

// Every compile, test and lint task depends on preBuild, so the shared files are always copied in first.
tasks.named("preBuild") { dependsOn(syncSharedGuard) }

dependencies {
    testImplementation("junit:junit:4.13.2")
}
