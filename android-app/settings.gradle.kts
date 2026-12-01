pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}
rootProject.name = "SYNTH_SHAI_Android_Offline"
// The standalone lesson build does not configure the native Qwen application.
if (providers.gradleProperty("shaiLessonsOnly").orNull != "true") {
    include(":app")
    include(":linux-cli")
}
include(":vietnamese-lessons")
