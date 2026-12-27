plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "org.road2osm.recorder"
    compileSdk = 36
    defaultConfig {
        applicationId = "org.road2osm.recorder"
        minSdk = 29 // Android 10: Download klasörüne izinsiz yazılabilen ilk sürüm
        targetSdk = 36
        versionCode = 2
        versionName = "0.2"
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    testOptions { unitTests.isIncludeAndroidResources = true }
    lint { disable += listOf("UnnecessaryRequiredFeature", "ViewConstructor", "UnusedAttribute", "ClickableViewAccessibility") }
}

kotlin { compilerOptions { jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17 } }

dependencies {
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.robolectric:robolectric:4.16")
}
