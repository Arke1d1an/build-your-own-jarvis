# Keep Windows, run the assistant inside it: WSL2 + Ubuntu 26.04, then the same setup as the USB install
# (GPU check, Docker, the assistant, the app download page). The Windows graphics driver is used as-is:
# NVIDIA cards get CUDA in WSL; AMD and Intel cards run the local AI through Vulkan on Direct3D 12.
# Run from the USB stick:  "Install on Windows.cmd"   (or: powershell -ExecutionPolicy Bypass -File install-windows.ps1)
$ErrorActionPreference = 'Stop'
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Usb = Split-Path -Parent $Here
$Distro = 'JarvisAI'
$Home2 = Join-Path $env:LOCALAPPDATA 'JarvisAI'
$WslUrl = 'https://releases.ubuntu.com/26.04/ubuntu-26.04.1-wsl-amd64.wsl'
$WslSha = '48d56724b5c8e60f24893e83e73bbb58c60b3ca22fba3da977075420acd54104'

function Step($t) { Write-Host "`n== $t" -ForegroundColor Cyan }
$id = [Security.Principal.WindowsIdentity]::GetCurrent()
if (-not ([Security.Principal.WindowsPrincipal]$id).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host 'Please run "Install on Windows.cmd" (it asks for administrator rights).' -ForegroundColor Yellow; exit 1 }
if ([Environment]::OSVersion.Version.Build -lt 19041) { Write-Host 'Needs Windows 10 version 2004 or newer, or Windows 11.'; exit 1 }
if (-not (Test-Path (Join-Path $Usb 'jarvis\edition.env'))) { Write-Host "Can't find the jarvis folder next to this one ($Usb)."; exit 1 }

Step 'Windows Subsystem for Linux (WSL2)'
$st = (wsl.exe --status 2>&1) -join ' '
if ($LASTEXITCODE -ne 0 -or $st -match 'not installed') {
    wsl.exe --install --no-distribution
    Write-Host 'WSL was just turned on. Restart Windows, then run "Install on Windows.cmd" again.' -ForegroundColor Yellow
    exit 0
}
wsl.exe --update | Out-Null

if (-not ((wsl.exe -l -q) -replace "`0", '' | Where-Object { $_ -eq $Distro })) {
    Step 'Ubuntu 26.04 for WSL (official image from releases.ubuntu.com, ~420 MB)'
    New-Item -ItemType Directory -Force $Home2 | Out-Null
    $img = Join-Path $Home2 'ubuntu-26.04.1-wsl-amd64.wsl'
    if (-not (Test-Path $img)) { Invoke-WebRequest $WslUrl -OutFile $img -UseBasicParsing }
    if ((Get-FileHash $img -Algorithm SHA256).Hash.ToLower() -ne $WslSha) { Remove-Item $img; throw 'The Ubuntu download did not match its checksum. Run again.' }
    wsl.exe --import $Distro (Join-Path $Home2 'disk') $img --version 2
}

Step 'Your Linux account inside it'
$user = Read-Host 'Pick a user name (lower case, e.g. your first name)'
if ($user -notmatch '^[a-z][a-z0-9-]{0,30}$') { throw 'Use lower-case letters and digits only.' }
wsl.exe -d $Distro -u root -- bash -c "id $user >/dev/null 2>&1 || useradd -m -s /bin/bash -G sudo $user"
Write-Host "Now choose a password for $user (you type it; it is not shown):"
wsl.exe -d $Distro -u root -- passwd $user
$conf = "[boot]`nsystemd=true`n[user]`ndefault=$user`n"
wsl.exe -d $Distro -u root -- bash -c "printf '$($conf -replace "`n", '\n')' > /etc/wsl.conf"

Step 'Copying the installer from the USB stick'
$src = (Join-Path $Usb 'jarvis') -replace '\\', '/'
$wslSrc = (wsl.exe -d $Distro -u root -- wslpath -a "$src") -replace "`0", ''
wsl.exe -d $Distro -u root -- bash -c "rm -rf /opt/jarvis-installer && cp -a '$wslSrc' /opt/jarvis-installer && apt-get update -qq && apt-get install -y -qq whiptail curl jq pciutils zstd python3 git rsync >/dev/null"
wsl.exe --terminate $Distro   # restart it with systemd on

Step 'Setup (the same questions and steps as on a USB install)'
wsl.exe -d $Distro -u root -- bash /opt/jarvis-installer/firstboot/firstboot.sh

Step 'Starting it with Windows'
$act = New-ScheduledTaskAction -Execute 'wsl.exe' -Argument "-d $Distro -u root -- systemctl is-system-running"
$trg = New-ScheduledTaskTrigger -AtLogOn
Register-ScheduledTask -TaskName "Start $Distro" -Action $act -Trigger $trg -Force | Out-Null
$url = (wsl.exe -d $Distro -u root -- cat /etc/jarvis/url.txt) -replace "`0", ''
Write-Host "`nOpen https://localhost/ on this PC (other devices at home: $url). Apps: https://localhost/get/" -ForegroundColor Green
Write-Host 'Other devices at home reach it after you allow it in Windows Firewall, or use Tailscale.'
