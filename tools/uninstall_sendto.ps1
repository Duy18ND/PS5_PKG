# Go muc "PS5 PKG Hub" khoi menu Send to.
$lnkPath = Join-Path ([Environment]::GetFolderPath("SendTo")) "PS5 PKG Hub.lnk"
if (Test-Path $lnkPath) {
    Remove-Item $lnkPath -Confirm:$false
    Write-Host "Da go: $lnkPath"
} else {
    Write-Host "Khong co muc Send to nao de go."
}
