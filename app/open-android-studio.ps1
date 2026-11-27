$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$androidStudioHome = if (Test-Path '.runtime/android-studio-home.txt') { (Get-Content '.runtime/android-studio-home.txt' -Raw).Trim() } else { Join-Path $PSScriptRoot '.runtime/android-tools/android-studio' }
if (-not (Test-Path (Join-Path $androidStudioHome 'bin/studio64.exe'))) { throw 'Android Studio is not installed. Open the android folder in your installed Android Studio.' }
if (Test-Path '.runtime/studio.properties') { $env:STUDIO_PROPERTIES = Join-Path $PSScriptRoot '.runtime/studio.properties' }
if (Test-Path '.runtime/android-preview-home.txt') {
    $androidPreviewHome = (Get-Content '.runtime/android-preview-home.txt' -Raw).Trim()
    $env:ANDROID_HOME = Join-Path $androidPreviewHome 'android-sdk'
    $env:ANDROID_SDK_ROOT = $env:ANDROID_HOME
    $env:ANDROID_AVD_HOME = Join-Path $androidPreviewHome 'avd'
}
$env:GRADLE_USER_HOME = Join-Path $PSScriptRoot '.runtime/android-gradle'
Start-Process -FilePath (Join-Path $androidStudioHome 'bin/studio64.exe') -ArgumentList ('"' + (Join-Path $PSScriptRoot 'android') + '"') -WindowStyle Normal
