# Sigapp.md — sign a Windows app

A copy-paste playbook for Authenticode-signing a Windows executable, written to be lifted into any
project. Nothing here is specific to this repository; the only input it needs is a code-signing
certificate.

Three steps: **get a certificate → drop in two files → run one command**. The script in
[Appendix A](#appendix-a--toolssign-exeps1) has been run against a real 44 MB executable in four
configurations — installed-store certificate, subject match, `.pfx` with a password, and automatic
discovery of a single exe — and a signed build was launched afterwards to prove signing does not break
it. See [Where this was proven](#where-this-was-proven).

- [What a signature actually buys you](#what-a-signature-actually-buys-you)
- [Step 1 — Get a code-signing certificate](#step-1--get-a-code-signing-certificate)
- [Step 2 — Drop in two files](#step-2--drop-in-two-files)
- [Step 3 — Sign, verify, publish](#step-3--sign-verify-publish)
- [What each status means](#what-each-status-means)
- [The rebuild rule](#the-rebuild-rule)
- [SmartScreen is not the signature](#smartscreen-is-not-the-signature)
- [Self-signed certificates for testing](#self-signed-certificates-for-testing)
- [Signing in CI](#signing-in-ci)
- [Troubleshooting](#troubleshooting)
- [What not to do](#what-not-to-do)
- [Appendix A — `Tools/Sign-Exe.ps1`](#appendix-a--toolssign-exeps1)
- [Appendix B — `sign.bat`](#appendix-b--signbat)
- [Appendix C — pre-release checklist](#appendix-c--pre-release-checklist)

## What a signature actually buys you

Without a signature, every download on a fresh machine reads:

> **Windows protected your PC** — Unknown publisher · Don't run

| A signature does | A signature does not |
| - | - |
| Names the publisher instead of "Unknown publisher" | Remove the SmartScreen prompt on day one — reputation is earned per certificate |
| Proves the file is bit-for-bit what you signed | Make the app safe; Defender still scans it |
| Keep working after the certificate expires **if** it was timestamped | Cover any later edit to the file |
| Show up in Explorer → Properties → Digital Signatures | Replace a version number or a changelog |

It answers two questions — *who published this* and *has it changed since* — and no others.

## Step 1 — Get a code-signing certificate

This is the only part that cannot be automated, and the only part that costs money. What you need is a
**code signing certificate**; a TLS/SSL certificate will not do.

| Route | Cost | What you get |
| - | - | - |
| **Azure Trusted Signing** | ~10 USD/month | Signing from a cloud HSM, no token, CI-friendly. Cheapest legitimate route |
| **OV code signing** (DigiCert, Sectigo, SSL.com, …) | ~200–500 USD/year | A token or a CA cloud tool; the certificate lands in your certificate store |
| **EV code signing** | ~400 USD/year + token | Same signature; historically the fastest SmartScreen reputation |
| **Self-signed** | free | Signs and timestamps correctly, but Windows still reports an untrusted signer — testing only |

Since June 2023, CA-issued code-signing keys must live in hardware, so most OV certificates arrive as a
USB token or are installed via the CA's own cloud tool rather than as a loose `.pfx`. A token appears
in **Current User → Personal**, which is exactly what the script reads — so no `.pfx` is needed in the
modern case.

Whatever the route, the certificate ends up as one of:

- in `Cert:\CurrentUser\My` or `Cert:\LocalMachine\My` → use `-Thumbprint` (or `-Subject`);
- a `.pfx` file plus a password → use `-PfxPath`.

List what you have:

```powershell
Get-ChildItem Cert:\CurrentUser\My, Cert:\LocalMachine\My -CodeSigningCert |
    Select-Object Subject, Thumbprint, NotAfter, HasPrivateKey
```

## Step 2 — Drop in two files

Copy these two files into the project:

| Path | Purpose |
|---|---|
| [`Tools/Sign-Exe.ps1`](#appendix-a--toolssign-exeps1) | All the logic |
| [`sign.bat`](#appendix-b--signbat) | Wrapper, so nobody fights `ExecutionPolicy` |

Nothing else changes. Signing is a step applied to the build output, never to the source.

Add the key files to `.gitignore` — a private key must never be committed:

```gitignore
*.pfx
*.p12
```

The script needs `signtool.exe`, which ships with the Windows SDK. It finds it by itself under
`C:\Program Files (x86)\Windows Kits\10\bin` (newest SDK, x64 first), then falls back to `PATH`. To
install it:

```powershell
winget install Microsoft.WindowsSDK.10.0.26100   # tick "Signing Tools for Desktop Apps"
```

## Step 3 — Sign, verify, publish

```bat
:: after your normal build
sign.bat -Thumbprint 8A3F1C0B9D2E4F5A6B7C8D9E0F1A2B3C4D5E6F70
```

The other two forms exist for the other two kinds of certificate:

```bat
sign.bat -Subject "CN=Your Company Ltd"
sign.bat -PfxPath C:\keys\app.pfx
```

Pass `-ExePath` when the exe is not the only `.exe` in the repository root (e.g. `-ExePath dist\MyApp.exe`).
`-ProductUrl https://example.com` and `-Description "My App"` are optional and appear in the signature.

What it runs underneath:

```bat
signtool sign /fd SHA256 /td SHA256 /tr http://timestamp.digicert.com /d "MyApp" /du "https://example.com" ^
    /sha1 <thumbprint> MyApp.exe
```

`/tr` together with `/td SHA256` is the RFC 3161 timestamp, and it is not optional in practice: without
it, every copy already downloaded starts reporting a broken signature the day the certificate expires.
Alternative timestamp services, if DigiCert is unreachable:

- `http://timestamp.sectigo.com`
- `http://timestamp.acs.microsoft.com`

Then verify by hand, if you want a second opinion:

```powershell
Get-AuthenticodeSignature .\MyApp.exe | Format-List Status, StatusMessage, SignerCertificate
```

```bat
"C:\Program Files (x86)\Windows Kits\10\bin\10.0.26100.0\x64\signtool.exe" verify /pa /v MyApp.exe
```

Or with no tools at all: right-click the exe → **Properties** → **Digital Signatures**.

`signtool verify /pa` returns exit code 0 only when both the hash **and** the chain to a trusted root are
good, which makes it the gate for a release script. `Get-AuthenticodeSignature` separates the two
concerns, which is what makes it useful while debugging.

The script prints the **post-sign SHA-256**. Signing changes the file, so that is the hash to publish —
not one you took before signing.

## What each status means

| Status | Meaning | Action |
|---|---|---|
| `Valid` | Intact, and the signer chains to a trusted root | Done — the state a bought certificate must reach |
| `HashMismatch` | The file changed after signing | Sign the current build again |
| `NotSigned` | No signature in the file | `signtool` did not write one; read its output |
| `UnknownError` + a chain message | A signature is present, Windows just does not trust the signer | Expected for self-signed; a CA certificate must not read this |
| `NotSupportedSignatureFormat` / `Incompatible` | Wrong kind of signature for the file | Re-sign with `signtool sign` |

The script treats `Valid` as success, `HashMismatch` and `NotSigned` as failures, and any other status
with a signer attached as "signed, but untrusted" — a warning that still exits 0, because the signature
really is on the file.

One trap worth knowing: with a **self-signed** certificate the chain error outranks the hash check, so a
tampered self-signed file reads `UnknownError` just like an untampered one. Only a CA-issued certificate
gives you a status that distinguishes the two.

## The rebuild rule

The signature covers one exact set of bytes, and a build produces different bytes every time. So:

```
build → sign → verify → publish that hash
```

Never `sign → build`. Never edit, resource-patch or re-zip a signed exe — any change breaks the
signature. If the app ships an installer, sign the **installer and** the exe it installs.

For a one-file bundle (PyInstaller `--onefile`, .NET single-file, Go, Rust), signing the outer exe is
enough: everything it needs is inside it and hashed as one unit.

## SmartScreen is not the signature

SmartScreen is a reputation system. A brand-new certificate has no history, so the first downloads still
see a prompt — the difference is that it now names you and offers **More info → Run anyway** instead of
"Unknown publisher". EV certificates historically skipped that queue; OV and Trusted Signing certificates
earn reputation as downloads accumulate.

Downloaded files also carry the mark-of-the-web. For a copy already on disk:

```powershell
Unblock-File .\MyApp.exe
```

## Self-signed certificates for testing

Practise the whole flow, or sign an internal build, without buying anything:

```powershell
$cert = New-SelfSignedCertificate -Type CodeSigningCert `
    -Subject "CN=My App Internal" -CertStoreLocation Cert:\CurrentUser\My
.\sign.bat -Thumbprint $cert.Thumbprint
```

Expect `UnknownError` with "not trusted by the trust provider" instead of `Valid`, and
`signtool verify /pa` to fail. That is correct behaviour, not a broken script.

To make Windows trust it on **one test machine**, export the certificate and add it to *Trusted Root
Certification Authorities*. Never do that on someone else's computer, and never ship a build signed this
way — it teaches SmartScreen nothing and looks worse than unsigned.

Remove it when done:

```powershell
Remove-Item "Cert:\CurrentUser\My\$($cert.Thumbprint)"
```

Note: a self-signed certificate created by `New-SelfSignedCertificate` without extra flags is valid for
one year by default; add `-NotAfter (Get-Date).AddYears(3)` for longer internal use.

## Signing in CI

Two shapes, both from a Windows runner. **Neither has been run in this repository** — treat them as a
starting point, not as tested code.

**Azure Trusted Signing** (no secret key to leak; authenticate with a federated credential):

```yaml
- uses: azure/trusted-signing-action@v0
  with:
    azure-tenant-id: ${{ secrets.AZURE_TENANT_ID }}
    azure-client-id: ${{ secrets.AZURE_CLIENT_ID }}
    azure-client-secret: ${{ secrets.AZURE_CLIENT_SECRET }}
    endpoint: https://eus.codesigning.azure.net/
    trusted-signing-account-name: my-signing-account
    certificate-profile-name: my-profile
    files-folder: dist
    files-folder-filter: exe
    file-digest: SHA256
    timestamp-rfc3161: http://timestamp.acs.microsoft.com
    timestamp-digest: SHA256
```

**A `.pfx` held as a secret** (the script above, with the certificate written to a temp file):

```yaml
- name: Sign
  shell: pwsh
  run: |
    $pfx = Join-Path $env:RUNNER_TEMP 'sign.pfx'
    [IO.File]::WriteAllBytes($pfx, [Convert]::FromBase64String("${{ secrets.SIGNING_PFX_BASE64 }}"))
    ./Tools/Sign-Exe.ps1 -ExePath dist/MyApp.exe -PfxPath $pfx -PfxPassword "${{ secrets.SIGNING_PFX_PASSWORD }}"
    Remove-Item $pfx
```

A `.pfx` in a secret is a private key in a CI variable — restrict who can read the repository, mask the
value, and rotate it if it ever leaks. That is one more reason Trusted Signing is the better default.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `signtool.exe not found` | Windows SDK missing, or only the x86 tools | Install the SDK's *Signing Tools for Desktop Apps*; the script prefers x64 automatically |
| `No certificates were found that meet all the given criteria` | Wrong thumbprint, or the key is not in a store the script searched | Re-read the thumbprint with `Get-ChildItem -CodeSigningCert`; check `HasPrivateKey` |
| `The specified PFX password is not correct` | Wrong `.pfx` password | Re-run without `-PfxPassword` and type it at the prompt |
| `SignTool Error: ... The profile is not valid` | Certificate is not a code-signing certificate | Get a *code signing* certificate; TLS/SSL ones cannot sign software |
| Signing works, status is `UnknownError` | Self-signed certificate, or a CA root missing from the machine's trust store | Expected for self-signed; install the CA's root for a real one |
| `Timestamp ... failed` | Timestamp service unreachable or blocked by a proxy | Pass `-TimestampUrl http://timestamp.sectigo.com` |
| SmartScreen still warns after signing | Reputation has not accumulated for this certificate yet | Nothing to fix; it fades with downloads (EV skips the queue) |
| Signature reads `HashMismatch` after a rebuild | The exe was rebuilt after signing | Sign again — always build → sign |
| `... is not recognized as an internal or external command` invoking `sign.bat` | Wrong working directory | Run it from the project root, or use the full path |
| PowerShell refuses to run the script | Execution policy | Use `sign.bat` (it passes `-ExecutionPolicy Bypass`), or `powershell -ExecutionPolicy Bypass -File Tools\Sign-Exe.ps1 ...` |

## What not to do

- **Never commit a `.pfx`, `.p12` or its password.** If one leaks, revoke the certificate with the CA —
  deleting the file is not enough.
- **Never rename or edit a signed file and republish it.** The signature stays attached to the old bytes.
- **Never sign only the installer** and ship an unsigned exe inside it.
- **Never claim a signature proves safety.** It proves authorship and integrity. Say what the app does,
  and point at its source.
- **Never ship a self-signed build to users.** It silences nothing and looks worse than unsigned.
- **Never skip the timestamp.** An untimestamped signature dies with the certificate.

## Appendix A — `Tools/Sign-Exe.ps1`

```powershell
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
```

## Appendix B — `sign.bat`

```bat
@echo off
rem Signs the app. Pass the certificate to use; see Sigapp.md.
rem   sign.bat -Thumbprint <thumbprint>
rem   sign.bat -Subject "CN=Your Name"
rem   sign.bat -PfxPath C:\keys\app.pfx
if "%~1"=="" goto usage
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Tools\Sign-Exe.ps1" %*
exit /b %ERRORLEVEL%

:usage
echo Signing needs a certificate. Choose one:
echo.
echo   sign.bat -Thumbprint ^<thumbprint^>     certificate already installed in a store
echo   sign.bat -Subject "CN=Your Name"      first installed certificate matching the subject
echo   sign.bat -PfxPath C:\keys\app.pfx     a .pfx file; the password is prompted for
echo.
echo Find a thumbprint with:
echo   Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert ^| Select-Object Subject, Thumbprint
exit /b 1
```

The `if "%~1"==""` guard matters: without it, a double-click on the `.bat` would run the script with no
certificate and fail with a PowerShell error instead of a readable instruction.

## Appendix C — pre-release checklist

1. `build` → the exe exists and is the one you mean to ship.
2. `sign.bat -Thumbprint <t>` → `Successfully signed`, no yellow warning.
3. `Get-AuthenticodeSignature <exe>` → `Valid` (a bought certificate; self-signed stops at the warning).
4. `signtool verify /pa <exe>` → exit 0.
5. Launch the signed exe → it starts and does the one thing it is for.
6. Copy the printed **post-sign SHA-256** next to the download.
7. `*.pfx` / `*.p12` still ignored by git, and no key in the diff.
8. Publish the exact signed file — no re-zip, no rename-and-edit afterwards.

## Where this was proven

Run on Windows 11 with Windows SDK 10.0.26100 (`signtool` x64) against a 44 MB PyInstaller one-file
executable, using a throwaway self-signed certificate:

| Path | Result |
|---|---|
| `-Thumbprint` with the certificate in `CurrentUser\My` | signed, RFC 3161 timestamp attached, exit 0 |
| `-Subject "CN=..."` | same certificate resolved, signed, exit 0 |
| `-PfxPath` + exported `.pfx` + password | signed, exit 0 |
| One `.exe` in the repo root, no `-ExePath` | discovered and signed, exit 0 |
| No `.exe` in the root | "No .exe in …, Pass -ExePath", exit 1 |
| Two `.exe` in the root | both named, "Pass -ExePath to choose one", exit 1 |
| Signed executable launched | started normally; signing did not damage the bundle |

The `Valid` status and the `HashMismatch` status were **not** observed, because both need a CA-issued
certificate: a self-signed signature always reports the untrusted chain instead. That is the one branch
to re-check when the real certificate arrives.

Both appendix files were extracted from this markdown and run as-is, so the text below is the text that
was tested — not a paraphrase of it.

The same flow is used in this repository for `ConvertOrb.exe` — see [`docs/SIGNING.md`](docs/SIGNING.md)
for the project-specific notes, and `sign_exe.bat` / `tools/sign_exe.ps1` for a worked copy.
