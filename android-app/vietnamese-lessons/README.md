# SHAI Vietnamese — offline lesson APK

This separate Android app opens the completed 100-phrase Vietnamese pack directly. It contains ten practical lessons, English translations, written pronunciation guidance, a tone guide and 50 fixed-answer quiz questions.

- App label: **SHAI Vietnamese**.
- Application ID: `org.tuuwanasavi.synthshai.vietnamese`.
- Version: `1.0.0` (code `1`); Android 8.0 / API 26 or newer.
- All lesson content is bundled. No model import, internet connection, microphone, speech service or native inference library is needed.
- This is text practice. It does not speak, listen, grade pronunciation or train Qwen.
- Lesson position and quiz score remain in memory and reset after closing the app or recreating the Activity, including rotation.
- **144 HOLD** remains visible. Learning results do not authorize actions; this module contains no external-action executor. The label itself is not a security mechanism.

The application ID is distinct from the existing SHAI chat application. Installing this APK creates a separate app; it does not update that app or migrate its data. The module manifest requests no internet or microphone permission and disables backup.

## Build and checks

The parent Android project supplies Android Gradle Plugin 8.7.3 and Kotlin / Compose compiler 2.0.21. This module uses Compose BOM 2024.10.01, Activity Compose 1.9.3, JUnit 4.13.2 and Java 17. Include `:vietnamese-lessons` in the parent settings for these tasks:

```sh
gradle -PshaiLessonsOnly=true :vietnamese-lessons:testDebugUnitTest :vietnamese-lessons:lintDebug :vietnamese-lessons:assembleDebug
```

The debug output is `vietnamese-lessons/build/outputs/apk/debug/vietnamese-lessons-debug.apk` beneath the Android project. Unit tests read this module's actual bundled TSV assets through an explicit `lesson.assets.dir` system property.

The four production lesson sources, three lesson assets and core contract test are copied unchanged from `SYNTH_SHAI_Vietnamese_100_v1`. The JUnit wrapper changes only asset-path resolution for this module. Successful compilation and unit checks do not certify physical-phone rendering, keyboard behavior or spoken-language accuracy.
