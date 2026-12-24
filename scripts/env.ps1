# Prepares this PowerShell window for TestScope. Load it with a leading dot:
#     . .\scripts\env.ps1
# Paths that exist only on your computer belong in scripts\env.local.ps1, which Git ignores.

$testscopeRoot = Split-Path -Parent $PSScriptRoot

$localSettings = Join-Path $PSScriptRoot 'env.local.ps1'
if (Test-Path $localSettings) { . $localSettings }

$venvScripts = Join-Path $testscopeRoot '.venv\Scripts'
if (Test-Path $venvScripts) { $env:PATH = "$venvScripts;$env:PATH" }
if ($env:JAVA_HOME) { $env:PATH = "$env:JAVA_HOME\bin;$env:PATH" }

Set-Location $testscopeRoot
foreach ($tool in 'git', 'java', 'mvn', 'python', 'testscope') {
    $found = Get-Command $tool -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($found) { "[ok]      $tool  $($found.Source)" }
    else { "[missing] $tool  See 'Install' in README.md" }
}
