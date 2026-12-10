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
