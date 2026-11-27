param([switch]$Install, [switch]$SkipTests, [switch]$Lint, [switch]$SkipWebBuild)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (-not $SkipWebBuild) {
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw 'Shared Vue frontend build failed.' }
}
$env:GRADLE_USER_HOME = Join-Path $PSScriptRoot '.runtime/android-gradle'
$env:ANDROID_USER_HOME = Join-Path $PSScriptRoot '.runtime/android-user'
if (-not $env:JAVA_HOME) {
    $javaCommand = Get-Command java -ErrorAction SilentlyContinue
    if ($javaCommand) { $env:JAVA_HOME = Split-Path (Split-Path $javaCommand.Source -Parent) -Parent }
    elseif (Test-Path 'C:/Program Files/Android/Android Studio/jbr') { $env:JAVA_HOME = 'C:/Program Files/Android/Android Studio/jbr' }
}
if (-not $env:JAVA_HOME) { throw 'Install JDK 17 or Android Studio, then configure JAVA_HOME.' }
if (-not $env:ANDROID_HOME) {
    if (Test-Path '.runtime/android-sdk/platforms') { $env:ANDROID_HOME = Join-Path $PSScriptRoot '.runtime/android-sdk' }
    elseif (Test-Path "$env:LOCALAPPDATA/Android/Sdk") { $env:ANDROID_HOME = "$env:LOCALAPPDATA/Android/Sdk" }
}
if (-not $env:ANDROID_HOME -and -not (Test-Path 'android/local.properties')) {
    throw 'Android SDK is missing. Open app/android in Android Studio and install Android SDK Platform 36 and Build Tools 35.0.0.'
}
# JDK 17/Gradle workers can misread non-ASCII Windows classpaths. A temporary drive
# alias keeps the actual project, SDK and caches in place while providing ASCII paths.
$androidDrive = $null
$androidBuildRoot = $PSScriptRoot
try {
    if ($PSScriptRoot -match '[^\x00-\x7F]') {
        $androidUsedDrives = @(Get-PSDrive -PSProvider FileSystem | Select-Object -ExpandProperty Name)
        $androidLetter = @('Z','Y','X','W','V','U','T') | Where-Object { $_ -notin $androidUsedDrives } | Select-Object -First 1
        if (-not $androidLetter) { throw 'No free temporary drive letter. Move the project to a path containing only English letters.' }
        $androidDrive = "${androidLetter}:"
        & subst.exe $androidDrive $PSScriptRoot
        if ($LASTEXITCODE -ne 0) { $androidDrive = $null; throw 'Could not create temporary build path.' }
        $androidBuildRoot = "${androidDrive}\"
        Write-Host "Building through temporary path $androidBuildRoot (files stay in the project)."
    }
    $env:GRADLE_USER_HOME = Join-Path $androidBuildRoot '.runtime/android-gradle'
    $env:ANDROID_USER_HOME = Join-Path $androidBuildRoot '.runtime/android-user'
    if (Test-Path (Join-Path $androidBuildRoot '.runtime/android-sdk/platforms')) { $env:ANDROID_HOME = Join-Path $androidBuildRoot '.runtime/android-sdk' }
    $androidGradle = Join-Path $androidBuildRoot '.runtime/android-tools/gradle-8.11.1/bin/gradle.bat'
    if (-not (Test-Path -LiteralPath $androidGradle)) { $androidGradle = Join-Path $androidBuildRoot 'android/gradlew.bat' }
    $androidTasks = @(':app:assembleDebug')
    if (-not $SkipTests) { $androidTasks += ':app:testDebugUnitTest' }
    if ($Lint) { $androidTasks += ':app:lintDebug' }
    & $androidGradle -p (Join-Path $androidBuildRoot 'android') @androidTasks '-Pkotlin.compiler.execution.strategy=in-process' --no-daemon --console=plain
    if ($LASTEXITCODE -ne 0) { throw 'Android build failed. See the Gradle output above.' }
} finally {
    if ($androidDrive) { & subst.exe $androidDrive /D }
}
$env:GRADLE_USER_HOME = Join-Path $PSScriptRoot '.runtime/android-gradle'
$env:ANDROID_USER_HOME = Join-Path $PSScriptRoot '.runtime/android-user'
$env:ANDROID_HOME = if (Test-Path (Join-Path $PSScriptRoot '.runtime/android-sdk/platforms')) { Join-Path $PSScriptRoot '.runtime/android-sdk' } else { $env:ANDROID_HOME }
$androidApk = Join-Path $PSScriptRoot 'android/app/build/outputs/apk/debug/app-debug.apk'
Copy-Item -LiteralPath $androidApk -Destination (Join-Path $PSScriptRoot 'FamilyHealth-debug.apk') -Force
Write-Host "APK: $(Join-Path $PSScriptRoot 'FamilyHealth-debug.apk')"
if ($Install) {
    $androidAdb = if ($env:ANDROID_HOME) { Join-Path $env:ANDROID_HOME 'platform-tools/adb.exe' } else { (Get-Command adb -ErrorAction Stop).Source }
    & $androidAdb install -r $androidApk
    if ($LASTEXITCODE -ne 0) { throw 'Install failed. Check USB debugging authorization and connect exactly one Android device or emulator.' }
}
