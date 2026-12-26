$ErrorActionPreference = "Stop"
$gitCmd = "F:\yunyingyongkaifa\Git\cmd"
$env:Path = "$gitCmd;F:\yunyingyongkaifa\Git\mingw64\bin;$env:Path"

Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public class CredApi {
  [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
  public struct CREDENTIAL {
    public int Flags;
    public int Type;
    public IntPtr TargetName;
    public IntPtr Comment;
    public long LastWritten;
    public int CredentialBlobSize;
    public IntPtr CredentialBlob;
    public int Persist;
    public int AttributeCount;
    public IntPtr Attributes;
    public IntPtr TargetAlias;
    public IntPtr UserName;
  }
  [DllImport("advapi32.dll", SetLastError=true, CharSet=CharSet.Unicode, EntryPoint="CredReadW")]
  public static extern bool CredRead(string target, int type, int flags, out IntPtr cred);
}
"@

$ptr = [IntPtr]::Zero
$target = "GitHub - https://api.github.com/18063726648-lang"
if (-not [CredApi]::CredRead($target, 1, 0, [ref]$ptr)) { Write-Output "CRED_READ_FAIL"; exit 1 }
$cred = [System.Runtime.InteropServices.Marshal]::PtrToStructure($ptr, [type][CredApi+CREDENTIAL])
$blob = New-Object byte[] $cred.CredentialBlobSize
[System.Runtime.InteropServices.Marshal]::Copy($cred.CredentialBlob, $blob, 0, $cred.CredentialBlobSize)
$token = ([System.Text.Encoding]::UTF8.GetString($blob)).Trim()
if ($token.Length -lt 20) { Write-Output "TOKEN_TOO_SHORT $($token.Length)"; exit 1 }
Write-Output "TOKEN_LEN $($token.Length)"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$askpass = Join-Path $root "_askpass.cmd"
$lines = @(
  '@echo off',
  'echo %~1 | findstr /I "Username" >nul',
  'if %errorlevel%==0 (echo 18063726648-lang) else (echo %DEMO_GH_TOKEN%)'
)
Set-Content -Path $askpass -Value $lines -Encoding ASCII

$env:DEMO_GH_TOKEN = $token
$env:GIT_ASKPASS = $askpass
$env:GIT_ASKPASS_REQUIRE = "force"
$env:GIT_TERMINAL_PROMPT = "0"
$env:GIT_AUTHOR_NAME = "18063726648-lang"
$env:GIT_AUTHOR_EMAIL = "18063726648-lang@users.noreply.github.com"
$env:GIT_COMMITTER_NAME = "18063726648-lang"
$env:GIT_COMMITTER_EMAIL = "18063726648-lang@users.noreply.github.com"
$ErrorActionPreference = "Continue"

$repo = Join-Path $root "pages-repo"
if (Test-Path $repo) { Remove-Item $repo -Recurse -Force }
& git -c credential.helper= -c http.proxy=http://127.0.0.1:12450 -c https.proxy=http://127.0.0.1:12450 clone --depth 1 https://github.com/18063726648-lang/18063726648-lang.github.io.git $repo 2>&1 | ForEach-Object { $_ }
if ($LASTEXITCODE -ne 0) { Write-Output "CLONE_FAIL"; exit 1 }

$src = Join-Path (Split-Path -Parent $root) "build\pages"
Get-ChildItem $repo -Force | Where-Object { $_.Name -ne ".git" } | Remove-Item -Recurse -Force
Copy-Item "$src\*" $repo -Recurse -Force
Write-Output "--- staged tree ---"
Get-ChildItem $repo -Recurse -Force | Where-Object { $_.FullName -notmatch "\\\.git" } | ForEach-Object { "$($_.FullName.Substring($repo.Length)) $($_.Length)" }

Push-Location $repo
& git add -A 2>&1 | ForEach-Object { $_ }
& git -c user.name=18063726648-lang -c user.email=18063726648-lang@users.noreply.github.com commit -m "feat: remove login roles and identity switching" 2>&1 | ForEach-Object { $_ }
& git -c http.proxy=http://127.0.0.1:12450 -c https.proxy=http://127.0.0.1:12450 push origin HEAD:main 2>&1 | ForEach-Object { $_ }
$code = $LASTEXITCODE
Pop-Location

Remove-Item $askpass -Force -ErrorAction SilentlyContinue
Write-Output "DONE exit=$code"
