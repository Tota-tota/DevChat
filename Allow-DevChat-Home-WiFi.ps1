$ErrorActionPreference = 'Stop'
$configPath = Join-Path $env:LOCALAPPDATA 'DevChat\lan.json'
if (-not (Test-Path -LiteralPath $configPath)) {
    throw 'First run Prepare-DevChat-WiFi.ps1 with the home Wi-Fi IPv4 address.'
}
$config = Get-Content -Raw -LiteralPath $configPath | ConvertFrom-Json
$address = [Net.IPAddress]::Parse($config.address)
$bytes = $address.GetAddressBytes()
if ($bytes.Length -ne 4 -or -not (
    $bytes[0] -eq 10 -or
    ($bytes[0] -eq 172 -and $bytes[1] -in 16..31) -or
    ($bytes[0] -eq 192 -and $bytes[1] -eq 168)
)) {
    throw 'A private IPv4 address is required.'
}
$subnet = "$($bytes[0]).$($bytes[1]).$($bytes[2]).0/24"
$probe = 'import sys; sys.exit(sys.version_info < (3, 12))'
$python = $null
if (Get-Command python -ErrorAction SilentlyContinue) {
    & python -c $probe 2>$null
    if ($LASTEXITCODE -eq 0) { $python = & python -c 'import sys; print(sys.executable)' }
}
if (-not $python -and (Get-Command py -ErrorAction SilentlyContinue)) {
    $python = & py -3.12 -c 'import sys; print(sys.executable)'
}
if (-not $python -or -not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Install Python 3.12 or newer before configuring the firewall.'
}
$params = @{
    DisplayName = 'DevChat Home Wi-Fi HTTPS'
    Direction = 'Inbound'
    Action = 'Allow'
    Protocol = 'TCP'
    LocalPort = 8766
    LocalAddress = $subnet
    RemoteAddress = $subnet
    Profile = 'Public', 'Private'
    InterfaceType = 'Wireless'
    Program = $python
    Enabled = 'True'
}
if (Get-NetFirewallRule -DisplayName $params.DisplayName -ErrorAction SilentlyContinue) {
    Set-NetFirewallRule @params
} else {
    New-NetFirewallRule @params | Out-Null
}
Write-Host 'DevChat HTTPS is allowed from the configured Wi-Fi subnet.'
