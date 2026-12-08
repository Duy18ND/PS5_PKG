# Tao muc "PS5 PKG Hub" trong menu chuot phai -> Send to.
# Chay: powershell -ExecutionPolicy Bypass -File tools\install_sendto.ps1
# Go bo: tools\uninstall_sendto.ps1
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
$script = Join-Path $root "tools\send_to_ps5.py"

if (-not (Test-Path $pythonw)) {
    Write-Error "Khong thay $pythonw. Tao venv truoc: python -m venv .venv; .venv\Scripts\python -m pip install -e ."
}
if (-not (Test-Path (Join-Path $root "config.toml"))) {
    Write-Warning "Chua co config.toml - copy config.example.toml thanh config.toml truoc khi dung."
}

$sendTo = [Environment]::GetFolderPath("SendTo")
$lnkPath = Join-Path $sendTo "PS5 PKG Hub.lnk"

$shell = New-Object -ComObject WScript.Shell
$lnk = $shell.CreateShortcut($lnkPath)
$lnk.TargetPath = $pythonw
$lnk.Arguments = "`"$script`""
$lnk.WorkingDirectory = $root
$lnk.Description = "Dua file .pkg vao inbox cua PS5 PKG Hub"
$lnk.IconLocation = "$env:SystemRoot\System32\shell32.dll,12"
$lnk.Save()

Write-Host "Da tao: $lnkPath"
Write-Host "Dung: chuot phai file .pkg -> Send to -> PS5 PKG Hub (Windows 11: Show more options)."
