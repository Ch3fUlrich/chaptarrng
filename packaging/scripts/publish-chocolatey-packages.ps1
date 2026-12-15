$ErrorActionPreference = 'Stop'

$packageDirectory = Join-Path $env:RUNNER_TEMP 'chaptarrng-chocolatey-output'
$packages = @(Get-ChildItem -LiteralPath $packageDirectory -Filter '*.nupkg' | Sort-Object Name)

if ($env:LEGACY_BRIDGE_ENABLED -ne 'true') {
  $packages = @($packages | Where-Object { $_.Name -like 'chaptarrng.*.nupkg' })
  Write-Host 'BookshelfNG Chocolatey identity publishing is disabled until the migration bridge gate is enabled.'
}

$expectedCount = if ($env:LEGACY_BRIDGE_ENABLED -eq 'true') { 2 } else { 1 }
if ($packages.Count -ne $expectedCount) {
  throw "Expected $expectedCount package artifact(s) for the configured migration bridge state."
}

$apiKey = $env:CHOCOLATEY_API_KEY
if ([string]::IsNullOrWhiteSpace($apiKey)) {
  throw 'CHOCOLATEY_API_KEY is empty.'
}
$apiKeyArgument = "--api-key=$apiKey"

foreach ($package in $packages) {
  $pushArguments = @('push', $package.FullName, '--source', 'https://push.chocolatey.org/', $apiKeyArgument)
  if ($env:RESUBMIT_EXISTING -eq 'true') {
    $pushArguments += '--force'
  }
  choco @pushArguments
  if ($LASTEXITCODE -ne 0) {
    throw "Chocolatey rejected package $($package.Name)."
  }
}
