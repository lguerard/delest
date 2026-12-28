plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
}

android {
    namespace = "fr.guerard.delest"
    compileSdk = 35

    defaultConfig {
        applicationId = "fr.guerard.delest"
        minSdk = 26
        targetSdk = 35
        // CI passes these (see .github/workflows/android.yml).
        versionCode = (findProperty("versionCode") as String?)?.toInt() ?: 1
        versionName = (findProperty("versionName") as String?) ?: "dev"
    }

    signingConfigs {
        // A fixed key committed to the repo (as for Chameleon): every CI build
        // is signed the same way, so a new APK installs over the previous one.
        create("stable") {
            storeFile = file("stable.keystore")
            storePassword = "android"
            keyAlias = "delest"
            keyPassword = "android"
        }
    }

    buildTypes {
        getByName("release") {
            // No R8: nothing checks the shrunk app at run time before it ships.
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("stable")
        }
        getByName("debug") {
            signingConfig = signingConfigs.getByName("stable")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    testOptions { unitTests.isIncludeAndroidResources = true; unitTests.all { it.forkEvery = 1; it.maxParallelForks = 4; it.maxHeapSize = "2g" } } // CAP
    buildFeatures {
        compose = true
    }
}

dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.androidx.activity.compose)
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.ui)
    implementation(libs.androidx.ui.graphics)
    implementation(libs.androidx.material3)
    implementation(libs.coil.compose)
    implementation(libs.coroutines.android)
    implementation(libs.androidx.glance.appwidget)
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")   // the real one: Android's is an empty shell in unit tests
    testImplementation("org.robolectric:robolectric:4.14.1") // CAP
    testImplementation("com.squareup.okhttp3:mockwebserver:4.12.0") // CAP
}
