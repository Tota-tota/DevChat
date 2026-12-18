# Run with PowerShell 7. Creates credentials only; it does not open the firewall.
param([Parameter(Mandatory)][string]$Address, [switch]$RenewCertificate)
$ErrorActionPreference = 'Stop'
$ip = [Net.IPAddress]::Parse($Address)
if ($ip.AddressFamily -ne 'InterNetwork' -or $Address -notmatch '^(10\.|172\.(1[6-9]|2\d|3[01])\.|192\.168\.)') {
    throw 'Use the private IPv4 address of the home Wi-Fi adapter.'
}
$adapter = Get-NetIPAddress -IPAddress $Address -PrefixLength 24
$profile = Get-NetConnectionProfile -InterfaceIndex $adapter.InterfaceIndex
if (!$profile.Name -or !$profile.InstanceID) { throw 'Missing home network profile' }
$dns = "$env:COMPUTERNAME.local".ToLowerInvariant()
$data = Join-Path $env:LOCALAPPDATA 'DevChat'
$null = New-Item -ItemType Directory -Path $data -Force
$files = 'lan.json', 'lan-password.txt', 'lan-server.pem', 'lan-server-key.pem', 'DevChat-iPhone.cer'
foreach ($name in $files) {
    if (!$RenewCertificate -and (Test-Path (Join-Path $data $name))) { throw "Existing Wi-Fi configuration: $name" }
}
$rsa = [Security.Cryptography.RSA]::Create(3072)
$leafKey = [Security.Cryptography.RSA]::Create(2048)
try {
    $sha = [Security.Cryptography.HashAlgorithmName]::SHA256
    $padding = [Security.Cryptography.RSASignaturePadding]::Pkcs1
    $start = [DateTimeOffset]::UtcNow.AddMinutes(-5)
    $rootRequest = [Security.Cryptography.X509Certificates.CertificateRequest]::new('CN=DevChat Home Wi-Fi', $rsa, $sha, $padding)
    $rootRequest.CertificateExtensions.Add([Security.Cryptography.X509Certificates.X509BasicConstraintsExtension]::new($true, $true, 0, $true))
    $usage = [Security.Cryptography.X509Certificates.X509KeyUsageFlags]::KeyCertSign
    $rootRequest.CertificateExtensions.Add([Security.Cryptography.X509Certificates.X509KeyUsageExtension]::new($usage, $true))
    $rootRequest.CertificateExtensions.Add([Security.Cryptography.X509Certificates.X509SubjectKeyIdentifierExtension]::new($rootRequest.PublicKey, $false))
    $root = $rootRequest.CreateSelfSigned($start, $start.AddYears(2))
    $leaf = [Security.Cryptography.X509Certificates.CertificateRequest]::new("CN=$Address", $leafKey, $sha, $padding)
    $san = [Security.Cryptography.X509Certificates.SubjectAlternativeNameBuilder]::new()
    $san.AddDnsName($dns)
    $prefix = $Address.Substring(0,$Address.LastIndexOf('.'))
    foreach ($n in 1..254) { $san.AddIpAddress([Net.IPAddress]::Parse("$prefix.$n")) }
    $leaf.CertificateExtensions.Add($san.Build())
    $leaf.CertificateExtensions.Add([Security.Cryptography.X509Certificates.X509AuthorityKeyIdentifierExtension]::CreateFromCertificate($root, $true, $false))
    $oids = [Security.Cryptography.OidCollection]::new()
    $null = $oids.Add([Security.Cryptography.Oid]::new('1.3.6.1.5.5.7.3.1'))
    $leaf.CertificateExtensions.Add([Security.Cryptography.X509Certificates.X509EnhancedKeyUsageExtension]::new($oids, $false))
    $serial = [Security.Cryptography.RandomNumberGenerator]::GetBytes(16)
    $certificate = $leaf.Create($root, $start, $start.AddDays(360), $serial)
    [IO.File]::WriteAllText((Join-Path $data 'lan-server.pem'), $certificate.ExportCertificatePem())
    [IO.File]::WriteAllText((Join-Path $data 'lan-server-key.pem'), $leafKey.ExportPkcs8PrivateKeyPem())
    [IO.File]::WriteAllBytes((Join-Path $data 'DevChat-iPhone.cer'), $root.RawData)
    if (!(Test-Path (Join-Path $data 'lan-password.txt'))) {
        $password = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(16))
        [IO.File]::WriteAllText((Join-Path $data 'lan-password.txt'), $password)
    }
    @{address = $Address; dns = $dns; adapter = $profile.InstanceID; profile = $profile.Name} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $data 'lan.json') -Encoding utf8
} finally {
    if ($root) { $root.Dispose() }
    $rsa.Dispose()
    $leafKey.Dispose()
}
