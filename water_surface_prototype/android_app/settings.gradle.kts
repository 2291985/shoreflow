pluginManagement {
    repositories {
        if (providers.gradleProperty("flowvisAlternateGoogleHost").orNull == "true")
            maven { url = uri("https://dl-ssl.google.com/dl/android/maven2/") }
        else google()
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        if (providers.gradleProperty("flowvisAlternateGoogleHost").orNull == "true")
            maven { url = uri("https://dl-ssl.google.com/dl/android/maven2/") }
        else google()
        mavenCentral()
    }
}
rootProject.name = "FlowVis"
include(":app")
