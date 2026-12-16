import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    alias(libs.plugins.kotlin.jvm)
}

kotlin {
    compilerOptions {
        jvmTarget.set(JvmTarget.JVM_17)
    }
}

java {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
}

dependencies {
    implementation(libs.json)
    testImplementation(libs.junit.jupiter)
    testRuntimeOnly(libs.junit.platform.launcher)
}

val sharedFiles = listOf(
    "share_bases_v1.txt", "share_bases_v2.txt", "share_material_blocks_v1.txt",
    "edge_sans.txt", "edge_rounded.txt",
    "date_segments.txt", "date_segments_narrow.txt", "harman_red_125_wedge.txt"
).map { rootProject.file("../film_foundry/assets/$it") } +
    rootProject.file("../docs/images/fruit-and-leaves.jpg")
val fontLicense = rootProject.file("../third_party_licenses/ROBOTO_APACHE_2_0.txt")

// A Copy task silently skips missing files and can even be NO-SOURCE.
val verifySharedResources = tasks.register("verifySharedResources") {
    val required = sharedFiles + fontLicense
    doLast {
        val missing = required.filterNot { it.isFile && it.length() > 0 }
        check(missing.isEmpty()) {
            "Missing or empty Android resources. Build from the full source tree.\n" +
                missing.joinToString("\n") { it.path }
        }
    }
}

tasks.processResources {
    dependsOn(verifySharedResources)
    from(sharedFiles)
    from(fontLicense) { into("filmfoundry-licenses") }
}

tasks.test {
    useJUnitPlatform()
}
