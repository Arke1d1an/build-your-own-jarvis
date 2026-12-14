# Build Your Own Jarvis - installer for Windows 10/11 (PowerShell).
#   In a downloaded copy:  powershell -ExecutionPolicy Bypass -File install.ps1
#   One line:              irm https://raw.githubusercontent.com/Arke1d1an/build-your-own-jarvis/main/install.ps1 | iex
# Needs Python 3 (installed with winget if missing) and Docker Desktop (the installer helps with that).
$ErrorActionPreference = 'Stop'
$Repo = 'https://github.com/Arke1d1an/build-your-own-jarvis'
$Dir = if ($env:BYOJ_DIR) { $env:BYOJ_DIR } else { Join-Path $HOME 'build-your-own-jarvis' }

$here = if ($PSScriptRoot) { $PSScriptRoot } else { '' }
if ($here -and (Test-Path (Join-Path $here 'installer\jarvis_setup.py'))) {
    $Dir = $here
} else {
    Write-Host "Downloading Build Your Own Jarvis to $Dir ..."
    if (Get-Command git -ErrorAction SilentlyContinue) {
        if (Test-Path (Join-Path $Dir '.git')) { git -C $Dir pull --ff-only } else { git clone --depth 1 $Repo $Dir }
    } else {
        $zip = Join-Path $env:TEMP 'byoj.zip'
        Invoke-WebRequest "$Repo/archive/refs/heads/main.zip" -OutFile $zip -UseBasicParsing
        $tmp = Join-Path $env:TEMP 'byoj-extract'; Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
        Expand-Archive $zip $tmp
        New-Item -ItemType Directory -Force $Dir | Out-Null
        Copy-Item (Join-Path (Get-ChildItem $tmp | Select-Object -First 1).FullName '*') $Dir -Recurse -Force
    }
}

function Find-Python {
    foreach ($c in @(@('py', '-3'), @('python'), @('python3'))) {
        $cmd = Get-Command $c[0] -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source -notlike '*WindowsApps*') {
            $args2 = @($c | Select-Object -Skip 1)
            $v = & $c[0] @args2 -c 'import sys;print(sys.version_info[0])' 2>$null
            if ($v -eq '3') { return ,$c }
        }
    }
    return $null
}
$py = Find-Python
if (-not $py) {
    Write-Host 'Python 3 is needed. Installing it with winget...'
    winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $py = Find-Python
    if (-not $py) { Write-Host 'Please open a new PowerShell window and run this again.'; exit 1 }
}
$pyArgs = @($py | Select-Object -Skip 1) + @((Join-Path $Dir 'installer\jarvis_setup.py'), 'install') + $args
& $py[0] @pyArgs
