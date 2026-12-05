plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
}

android {
    namespace = "org.waterflow"
    compileSdk = 34
    ndkVersion = "26.3.11579264"
    defaultConfig {
        applicationId = "org.waterflow"
        minSdk = 26
        targetSdk = 34
        versionCode = 9
        versionName = "0.9"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        ndk { abiFilters += "arm64-v8a" }
    }
    externalNativeBuild {
        cmake {
            path = file("src/main/cpp/CMakeLists.txt")
            version = "3.22.1"
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

val syncWebAssets by tasks.registering(Sync::class) {
    from(layout.projectDirectory.dir("../../web"))
    into(layout.projectDirectory.dir("src/main/assets/web"))
}
tasks.named("preBuild").configure { dependsOn(syncWebAssets) }

dependencies {
    implementation(libs.activity)
    implementation(libs.webkit)
    implementation(libs.camera.camera2)
    implementation(libs.camera.lifecycle)
    implementation(libs.camera.view)
    testImplementation(libs.junit4)
    androidTestImplementation(libs.test.junit)
    androidTestImplementation(libs.test.runner)
}
