$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'start-backend.ps1') -BuildWeb
