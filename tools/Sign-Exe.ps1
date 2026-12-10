#Requires -Version 5.1
<#
.SYNOPSIS
    Signs a Windows application with an Authenticode certificate and proves it.

.DESCRIPTION
    Signs with SHA-256 and an RFC 3161 timestamp, then reads the result back and prints the
    post-sign SHA-256. Choose the certificate one of three ways:

      -Thumbprint  a certificate installed in a Windows certificate store (token or .pfx)
      -Subject     the first installed certificate whose subject matches
      -PfxPath     a .pfx file; the password is prompted for

.EXAMPLE
    .\Tools\Sign-Exe.ps1 -ExePath .\dist\MyApp.exe -Thumbprint 8A3F1C0B9D2E4F5A6B7C8D9E0F1A2B3C4D5E6F70
#>
[CmdletBinding(DefaultParameterSetName = 'Thumbprint')]
param(
    # The exe to sign. Omit when the repository root holds exactly one .exe.
    [string] $ExePath,

    [Parameter(ParameterSetName = 'Thumbprint', Mandatory)]
    [string] $Thumbprint,

    [Parameter(ParameterSetName = 'Subject', Mandatory)]
    [string] $Subject,

    [Parameter(ParameterSetName = 'Pfx', Mandatory)]
    [string] $PfxPath,

    [Parameter(ParameterSetName = 'Pfx')]
    [string] $PfxPassword,

    [string] $TimestampUrl = 'http://timestamp.digicert.com',

    # Shown in the UAC prompt and in the file's Digital Signature tab.
    [string] $Description,

    [string] $ProductUrl
)

$ErrorActionPreference = 'Stop'

function Find-SignTool {
    $found = Get-ChildItem -Path 'C:\Program Files (x86)\Windows Kits\10\bin', 'C:\Program Files\Windows Kits\10\bin' `
        -Recurse -Filter 'signtool.exe' -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -match '\\(x64|x86)\\signtool\.exe$' } |
        Sort-Object @{ Expression = { ($_.FullName -split '\\')[-3] -as [version] }; Descending = $true },
                    @{ Expression = { if ($_.FullName -match '\\x64\\') { 0 } else { 1 } } }

    if ($found) { return $found[0].FullName }

    $onPath = Get-Command 'signtool.exe' -ErrorAction SilentlyContinue
    if ($onPath) { return $onPath.Source }

    throw 'signtool.exe not found. Install the Windows SDK with "Signing Tools for Desktop Apps", or put signtool.exe on PATH.'
}

# $PSScriptRoot is still empty while parameter defaults are evaluated, so resolve the path here.
$root = Split-Path -Parent $PSScriptRoot

if (-not $ExePath) {
    $candidates = @(Get-ChildItem -LiteralPath $root -Filter '*.exe' -File -ErrorAction SilentlyContinue)
    if ($candidates.Count -eq 1) {
        $ExePath = $candidates[0].FullName
    }
    elseif ($candidates.Count -eq 0) {
        throw "No .exe in $root. Pass -ExePath, or build the app first."
    }
    else {
        $names = ($candidates | ForEach-Object { $_.Name }) -join ', '
        throw "Found $($candidates.Count) exe files in $root ($names). Pass -ExePath to choose one."
    }
}

if (-not (Test-Path -LiteralPath $ExePath)) {
    throw "$ExePath not found. Build the app first, then sign what the build produced."
}
$ExePath = (Resolve-Path -LiteralPath $ExePath).Path

if (-not $Description) { $Description = [System.IO.Path]::GetFileNameWithoutExtension($ExePath) }

$signArgs = @('sign', '/fd', 'SHA256', '/td', 'SHA256', '/tr', $TimestampUrl, '/d', $Description)
if ($ProductUrl) { $signArgs += @('/du', $ProductUrl) }

switch ($PSCmdlet.ParameterSetName) {
    'Thumbprint' {
        $clean = $Thumbprint -replace '[^0-9A-Fa-f]', ''
        $cert = Get-Item -LiteralPath "Cert:\CurrentUser\My\$clean", "Cert:\LocalMachine\My\$clean" -ErrorAction SilentlyContinue |
            Where-Object { $_.HasPrivateKey } | Select-Object -First 1
        if (-not $cert) {
            throw "No certificate with a private key and thumbprint $clean in CurrentUser\My or LocalMachine\My."
        }
        $signArgs += @('/sha1', $clean)
        Write-Host "Signing with: $($cert.Subject)" -ForegroundColor Cyan
    }
    'Subject' {
        $cert = Get-ChildItem -Path Cert:\CurrentUser\My, Cert:\LocalMachine\My -ErrorAction SilentlyContinue |
            Where-Object { $_.Subject -like $Subject -and $_.HasPrivateKey } | Select-Object -First 1
        if (-not $cert) { throw "No certificate with a private key matches subject '$Subject'." }
        $signArgs += @('/sha1', $cert.Thumbprint)
        Write-Host "Signing with: $($cert.Subject)" -ForegroundColor Cyan
    }
    'Pfx' {
        $pfx = (Resolve-Path -LiteralPath $PfxPath).Path
        if (-not $PfxPassword) {
            $secure = Read-Host -AsSecureString -Prompt "Password for $(Split-Path -Leaf $pfx)"
            $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
            try { $PfxPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
            finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
        }
        $signArgs += @('/f', $pfx, '/p', $PfxPassword)
        Write-Host "Signing with: $pfx" -ForegroundColor Cyan
    }
}

$signArgs += $ExePath
$signtool = Find-SignTool
Write-Host "signtool    : $signtool"
Write-Host "Timestamping: $TimestampUrl"

& $signtool @signArgs
if ($LASTEXITCODE -ne 0) { throw "signtool sign failed with exit code $LASTEXITCODE." }

$sig = Get-AuthenticodeSignature -LiteralPath $ExePath
$status = [string] $sig.Status

Write-Host ''
Write-Host "Status      : $status"
Write-Host "Detail      : $($sig.StatusMessage)"
if ($sig.SignerCertificate) { Write-Host "Signer      : $($sig.SignerCertificate.Subject)" }
if ($sig.TimeStamperCertificate) { Write-Host "Timestamped : $($sig.TimeStamperCertificate.Subject)" }
else { Write-Host 'Timestamped : no - the signature expires with the certificate.' -ForegroundColor Yellow }

# Valid is trusted and unaltered. HashMismatch means the file changed after signing, and no signer
# at all means the signature never landed: both are failures. Every other status is a trust problem
# with a signature that is present, which is what a self-signed test build looks like.
switch ($status) {
    'Valid' { break }
    'HashMismatch' { throw 'The file changed after signing; sign it again.' }
    'NotSigned' { throw 'The file carries no signature; signtool did not write one.' }
    'NotSupportedSignatureFormat' { throw "Unsupported signature format ($status)." }
    'Incompatible' { throw "Incompatible signature ($status)." }
    default {
        if (-not $sig.SignerCertificate) { throw "The file is not signed correctly ($status)." }
        Write-Host ''
        Write-Host 'Signed, but Windows does not accept this signer, so the publisher prompt stays.' -ForegroundColor Yellow
        Write-Host 'Expected for a self-signed certificate; a CA-issued one reads Valid.' -ForegroundColor Yellow
    }
}

Write-Host ''
Write-Host "Signed $ExePath" -ForegroundColor Green
Write-Host "SHA-256     : $((Get-FileHash -LiteralPath $ExePath -Algorithm SHA256).Hash)"
Write-Host 'Publish this hash: signing changed the file.'
