import java.util.Properties

plugins {
    id("com.android.application")
    kotlin("android")
}

val roomVersion = "0.7.5"
val signingSetting = "AGENTROOM_ANDROID_SIGNING"

fun versionNumber(name: String): Int {
    val (major, minor, patch) = name.split(".").map { it.toInt() }
    return major * 10_000 + minor * 100 + patch
}

fun signingFile(): File? {
    val named = providers.environmentVariable(signingSetting).orNull
    val file = if (named != null) File(named) else File(System.getProperty("user.home"), ".agentroom-android-signing.properties")
    if (named != null && !file.isFile) throw GradleException("$signingSetting names a file that does not exist: $file")
    if (!file.isFile) return null
    val repository = rootDir.canonicalFile.parentFile.parentFile
    if (file.canonicalFile.startsWith(repository)) throw GradleException("Keep the signing file outside the repository: $file")
    return file
}

android {
    namespace = "xyz.drewgnr.agentroom"
    compileSdk = 35

    defaultConfig {
        applicationId = "xyz.drewgnr.agentroom"
        minSdk = 29
        targetSdk = 35
        versionCode = versionNumber(roomVersion)
        versionName = roomVersion
    }

    signingConfigs {
        signingFile()?.let { file ->
            val signing = Properties().apply { file.inputStream().use { load(it) } }
            fun setting(name: String) = signing.getProperty(name) ?: throw GradleException("$name is missing in $file")
            create("release") {
                storeFile = file.absoluteFile.parentFile.resolve(setting("storeFile"))
                storePassword = setting("storePassword")
                keyAlias = setting("keyAlias")
                keyPassword = setting("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            signingConfig = signingConfigs.findByName("release")
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
        allWarningsAsErrors = true
    }

    buildFeatures {
        buildConfig = true
    }

    dependenciesInfo {
        includeInApk = false
    }

    lint {
        warningsAsErrors = true
        disable += setOf("AndroidGradlePluginVersion", "GradleDependency", "NewerVersionAvailable", "OldTargetApi")
    }

    testOptions {
        unitTests.all {
            it.inputs.file(rootDir.resolve("../address-cases.tsv"))
            it.systemProperty("addressCases", rootDir.resolve("../address-cases.tsv").path)
        }
    }

    packaging {
        resources.excludes += setOf("META-INF/versions/**", "META-INF/*.kotlin_module", "META-INF/*.version", "kotlin/**", "DebugProbesKt.bin")
    }
}

dependencies {
    testImplementation(kotlin("test"))
    testImplementation("junit:junit:4.13.2")
}
