import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Firebase 설정 파일은 공개 저장소에 올리지 않는다. 없으면 푸시만 빠진 채로 빌드된다.
if (file("google-services.json").exists()) apply(plugin = "com.google.gms.google-services")

val keystoreProps = Properties().apply {
    val f = rootProject.file("keystore.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}

android {
    namespace = "com.johun.gagyebbuu"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.johun.gagyebbuu"
        minSdk = 26
        targetSdk = 36
        versionCode = 8
        versionName = "2.0.0"
        // 앱은 이 주소의 웹앱을 WebView 로 그대로 띄운다. 화면/기능은 웹 배포만으로 바뀌므로 앱 업데이트가 필요 없다.
        buildConfigField("String", "BASE_URL", "\"https://gagyebbuu.vercel.app\"")
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    // 해석기 테스트는 PC(JVM)와 기기(정규식 엔진이 다르다) 양쪽에서 같은 파일로 돌린다
    sourceSets["androidTest"].java.srcDir("src/test/java")
    sourceSets["androidTest"].resources.srcDir("src/test/resources")

    signingConfigs {
        if (keystoreProps.isNotEmpty()) {
            create("release") {
                storeFile = file(keystoreProps.getProperty("storeFile"))
                storePassword = keystoreProps.getProperty("storePassword")
                keyAlias = keystoreProps.getProperty("keyAlias")
                keyPassword = keystoreProps.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.findByName("release") ?: signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlin { jvmToolchain(17) }
    buildFeatures { buildConfig = true }
}

dependencies {
    implementation("androidx.core:core-ktx:1.17.0")
    implementation("androidx.activity:activity-ktx:1.11.0")
    implementation("androidx.work:work-runtime-ktx:2.10.5")
    implementation("com.google.firebase:firebase-messaging:25.1.3")
    // firebase 가 끌고 오는 옛 fragment 는 권한 요청 결과(ActivityResult)를 제대로 전달하지 못한다
    constraints { implementation("androidx.fragment:fragment:1.8.9") }

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
    androidTestImplementation("junit:junit:4.13.2")
    androidTestImplementation("androidx.test:runner:1.7.0")
}
