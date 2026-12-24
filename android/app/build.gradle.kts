plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}
android {
    namespace = "com.one.school"
    compileSdk = 35
    defaultConfig {
        applicationId = "com.one.school.test"
        minSdk = 26
        targetSdk = 34
        versionCode = 131
        versionName = "1.3.1"
    }
    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}
