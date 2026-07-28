# Connect-Vps.ps1 -- read a VPS profile folder and act on it.
#
#   .\Connect-Vps.ps1 -List                        # every profile you have
#   .\Connect-Vps.ps1 -Name hostinger-ci -Info     # show it (secrets masked)
#   .\Connect-Vps.ps1 -Name hostinger-ci -Test     # can I reach it? is it healthy?
#   .\Connect-Vps.ps1 -Name hostinger-ci           # open an interactive shell
#   .\Connect-Vps.ps1 -Path D:\somewhere\myvps -Test
#   .\Connect-Vps.ps1 -Name hostinger-ci -SetPassword       # DPAPI-encrypt a password
#   .\Connect-Vps.ps1 -InstallSshConfig            # write ssh aliases for all profiles
#
# A profile is a folder containing vps.conf. See DOCS/vps-profiles/vps.conf.template.
# Profiles live OUTSIDE this repo (default C:\Dikshant\Platform\vps) so that
# credentials can never be swept into a commit or carried by a repo clone.

[CmdletBinding(DefaultParameterSetName = 'ByName')]
param(
  [Parameter(ParameterSetName = 'ByName', Position = 0)][string]$Name,
  [Parameter(ParameterSetName = 'ByPath')][string]$Path,
  [Parameter(ParameterSetName = 'List')][switch]$List,
  [switch]$Info,
  [switch]$Test,
  [switch]$SetPassword,
  # Print one decrypted secret to stdout, undecorated, so it can be piped
  # (e.g. into `sudo -S`). Nothing else prints, so it is safe in a pipeline.
  [ValidateSet('PASSWORD', 'SUDO_PASSWORD')][string]$Secret,
  # Run a command on the box with CI_ENV and COMPOSE_DIR already exported for
  # the chosen -Env, so ops commands are one line and cannot target the wrong stack.
  [string]$Run,
  # Run the command as root using the profile's stored SUDO_PASSWORD. Use this
  # instead of piping the password yourself - see the note at the -Sudo block.
  [switch]$Sudo,
  [string]$Env,
  # Required before -Run touches a production environment.
  [switch]$Yes,
  [switch]$InstallSshConfig,
  [string]$Root = $(if ($env:VPS_PROFILE_ROOT) { $env:VPS_PROFILE_ROOT } else { 'C:\Dikshant\Platform\vps' })
)

$ErrorActionPreference = 'Stop'

function Write-Head($t) { Write-Host ""; Write-Host "  $t" -ForegroundColor Cyan; Write-Host ("  " + ('-' * $t.Length)) -ForegroundColor DarkGray }
function Write-Ok  ($t) { Write-Host "  [ ok ] $t" -ForegroundColor Green }
function Write-Bad ($t) { Write-Host "  [fail] $t" -ForegroundColor Red }
function Write-Warn($t) { Write-Host "  [warn] $t" -ForegroundColor Yellow }

# -- parse vps.conf -----------------------------------------------------------
function Read-Profile([string]$folder) {
  $conf = Join-Path $folder 'vps.conf'
  if (-not (Test-Path $conf)) { throw "no vps.conf in $folder" }
  $h = @{}
  # -Encoding UTF8 is mandatory: PowerShell 5.1's Get-Content defaults to the ANSI
  # codepage, so any non-ASCII in the file is read as mojibake and then written
  # back mangled by -SetPassword.
  foreach ($line in (Get-Content $conf -Encoding UTF8)) {
    $t = $line.Trim()
    if ($t -eq '' -or $t.StartsWith('#')) { continue }
    $i = $t.IndexOf('=')
    if ($i -lt 1) { continue }
    $h[$t.Substring(0, $i).Trim()] = $t.Substring($i + 1).Trim()
  }
  $h['_folder'] = $folder
  $h['_name'] = if ($h['NAME']) { $h['NAME'] } else { Split-Path -Leaf $folder }
  $h
}

# Relative paths in the conf resolve against the profile folder.
function Resolve-InProfile($p, $folder) {
  if ([string]::IsNullOrWhiteSpace($p)) { return $null }
  if ([System.IO.Path]::IsPathRooted($p)) { return $p }
  Join-Path $folder $p
}

function Unprotect-Field($p, $plainKey, $encKey) {
  if ($p[$encKey]) {
    try {
      $ss = ConvertTo-SecureString $p[$encKey]
      return [System.Runtime.InteropServices.Marshal]::PtrToStringAuto(
        [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($ss))
    } catch {
      Write-Warn "$encKey could not be decrypted -- it was encrypted by a different Windows account or machine"
      return $null
    }
  }
  if ($p[$plainKey]) { return $p[$plainKey] }
  $null
}

function Get-Profiles([string]$root) {
  if (-not (Test-Path $root)) { return @() }
  Get-ChildItem $root -Directory -ErrorAction SilentlyContinue |
    Where-Object { Test-Path (Join-Path $_.FullName 'vps.conf') } |
    Where-Object { $_.Name -notlike '_*' }
}

function Get-SshArgs($p) {
  $a = @()
  $key = Resolve-InProfile $p['SSH_KEY'] $p['_folder']
  if ($key -and (Test-Path $key)) { $a += @('-i', $key, '-o', 'IdentitiesOnly=yes') }
  if ($p['PORT'] -and $p['PORT'] -ne '22') { $a += @('-p', $p['PORT']) }
  $a += @('-o', 'ConnectTimeout=20', '-o', 'StrictHostKeyChecking=accept-new')
  $a
}

function Get-EnvList($p) {
  if (-not $p['ENVIRONMENTS']) { return @() }
  $p['ENVIRONMENTS'].Split(',') | ForEach-Object { $_.Trim() } | Where-Object { $_ }
}

# -- -List --------------------------------------------------------------------
if ($List -or ($PSCmdlet.ParameterSetName -eq 'List')) {
  Write-Head "VPS profiles in $Root"
  $ps = Get-Profiles $Root
  if (-not $ps) {
    Write-Host "  (none yet)"
    Write-Host ""
    Write-Host "  Create one:" -ForegroundColor DarkGray
    Write-Host "    mkdir '$Root\<name>'" -ForegroundColor DarkGray
    Write-Host "    copy 'DOCS\vps-profiles\vps.conf.template' '$Root\<name>\vps.conf'" -ForegroundColor DarkGray
    exit 0
  }
  foreach ($d in $ps) {
    $p = Read-Profile $d.FullName
    $envs = (Get-EnvList $p) -join ', '
    "{0,-18} {1,-16} {2,-22} {3}" -f $p['_name'], $p['HOST'], $envs, $p['DESCRIPTION'] | Write-Host
  }
  Write-Host ""
  exit 0
}

# -- -InstallSshConfig --------------------------------------------------------
if ($InstallSshConfig) {
  $cfg = Join-Path $HOME '.ssh\config'
  $existing = if (Test-Path $cfg) { Get-Content $cfg -Raw } else { '' }
  $marker = '# >>> vps-profiles (generated by Connect-Vps.ps1) >>>'
  $endmk = '# <<< vps-profiles <<<'

  $block = @($marker, '# Regenerate with: Connect-Vps.ps1 -InstallSshConfig', '# Edits inside this block are overwritten.')
  foreach ($d in Get-Profiles $Root) {
    $p = Read-Profile $d.FullName
    if (-not $p['HOST']) { continue }
    $key = Resolve-InProfile $p['SSH_KEY'] $p['_folder']
    $block += ""
    $block += "Host $($p['_name'])"
    $block += "    HostName $($p['HOST'])"
    if ($p['USER']) { $block += "    User $($p['USER'])" }
    if ($p['PORT'] -and $p['PORT'] -ne '22') { $block += "    Port $($p['PORT'])" }
    if ($key -and (Test-Path $key)) {
      $block += "    IdentityFile $($key -replace '\\','/')"
      $block += "    IdentitiesOnly yes"
    }
    $block += "    ServerAliveInterval 30"
    $block += "    ServerAliveCountMax 4"
    foreach ($f in ($p['LOCAL_FORWARDS'] -split ',' | Where-Object { $_ })) {
      $parts = $f.Trim() -split ':'
      if ($parts.Count -eq 3) { $block += "    LocalForward $($parts[0]) $($parts[1]):$($parts[2])" }
    }
  }
  $block += ""; $block += $endmk
  $newBlock = ($block -join "`n")

  if ($existing -match [regex]::Escape($marker)) {
    $pattern = "(?s)" + [regex]::Escape($marker) + ".*?" + [regex]::Escape($endmk)
    $out = [regex]::Replace($existing, $pattern, $newBlock.Replace('$', '$$'))
  } else {
    $out = $existing.TrimEnd() + "`n`n" + $newBlock + "`n"
  }
  New-Item -ItemType Directory -Force -Path (Split-Path $cfg) | Out-Null
  # NOT Set-Content -Encoding utf8: PowerShell 5.1 writes a BOM, and OpenSSH
  # rejects the whole file with `no argument after keyword "\357\273\277"` -
  # which breaks EVERY host in the config, not just the generated ones.
  [System.IO.File]::WriteAllText($cfg, $out, (New-Object System.Text.UTF8Encoding($false)))
  Write-Ok "wrote ssh aliases to $cfg"
  foreach ($d in Get-Profiles $Root) { Write-Host "         ssh $((Read-Profile $d.FullName)['_name'])" }
  exit 0
}

# -- resolve which profile ----------------------------------------------------
$folder = if ($Path) { $Path } elseif ($Name) { Join-Path $Root $Name } else { $null }
if (-not $folder) {
  Write-Host ""
  Write-Host "  Which VPS? Try:  .\Connect-Vps.ps1 -List" -ForegroundColor Yellow
  Write-Host ""
  exit 2
}

# Be forgiving about the name: the point is to POINT at a box, not to spell it
# exactly. Exact match wins; otherwise case-insensitive, then unique substring.
if ($Name -and -not (Test-Path $folder)) {
  $all = Get-Profiles $Root
  $hit = @($all | Where-Object { $_.Name -ieq $Name })
  if (-not $hit) { $hit = @($all | Where-Object { $_.Name -ilike "*$Name*" }) }
  if ($hit.Count -eq 1) {
    $folder = $hit[0].FullName
    Write-Host "  (matched '$Name' -> $($hit[0].Name))" -ForegroundColor DarkGray
  } elseif ($hit.Count -gt 1) {
    Write-Bad "'$Name' is ambiguous: $(($hit | ForEach-Object { $_.Name }) -join ', ')"
    exit 2
  }
}
if (-not (Test-Path $folder)) {
  Write-Bad "no such profile: $Name"
  $known = (Get-Profiles $Root | ForEach-Object { $_.Name }) -join ', '
  if ($known) { Write-Host "  known: $known" } else { Write-Host "  no profiles yet in $Root" }
  exit 2
}
$p = Read-Profile $folder

# -- -Run : execute on the box, scoped to one environment ---------------------
if ($Run) {
  $envs = Get-EnvList $p
  if ($Env) {
    if ($envs -notcontains $Env) {
      Write-Bad "'$Env' is not an environment on $($p['_name']). Known: $($envs -join ', ')"
      exit 2
    }
  } elseif ($envs.Count -eq 1) {
    $Env = $envs[0]
  }

  $dir = if ($Env) { $p["DIR_$($Env.ToUpper())"] } else { $null }

  # Production needs an explicit -Yes. Cheap guard against a mistyped -Env on a
  # box where prod and staging differ by one word.
  if ($Env -match '^(prod|production|live)$' -and -not $Yes) {
    Write-Host ""
    Write-Bad "refusing: '$Env' on $($p['_name']) is PRODUCTION"
    Write-Host "  command : $Run"
    Write-Host "  add -Yes if that is really what you want." -ForegroundColor Yellow
    Write-Host ""
    exit 3
  }

  $prefix = ''
  if ($Env) { $prefix += "export CI_ENV='$Env'; " }
  if ($dir) { $prefix += "export COMPOSE_DIR='$dir'; cd '$dir' 2>/dev/null || true; " }

  if ($Env -match '^(prod|production|live)$') {
    Write-Host ""
    Write-Host "  *** PRODUCTION: $($p['_name']) ***" -ForegroundColor Red
  }
  Write-Host ""
  Write-Host "  [$($p['_name'])$(if ($Env) { "/$Env" })] $Run" -ForegroundColor Cyan
  Write-Host ""

  # Send the command base64-encoded.
  #
  # Passing it as a plain string is genuinely dangerous: PowerShell 5.1 strips the
  # inner double quotes when handing an argument to a native exe, so a command like
  #   echo "a -> $X"
  # reaches the remote shell unquoted, and bash reads the `>` as REDIRECTION. That
  # silently wrote output into a file instead of stdout - and a command containing
  # `> .env` would have truncated the real .env. Encoding removes every re-parsing
  # layer between here and bash.
  $script = $prefix + $Run

  # -Sudo: never hand-roll `echo $PW | sudo -S`.
  #
  # A stored password may contain a literal `$` followed by letters. In ANY
  # double-quoted shell context the shell expands that to nothing, so sudo silently
  # receives a truncated string and rejects it - which reads exactly like a stale or
  # wrong password when the stored value is correct. Both the password and the command
  # are base64'd and only ever expand as a quoted variable, never re-parsed.
  if ($Sudo) {
    $sp = Unprotect-Field $p 'SUDO_PASSWORD' 'SUDO_PASSWORD_ENC'
    if (-not $sp) { Write-Bad "no SUDO_PASSWORD stored in $($p['_name'])"; exit 2 }
    $pw64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($sp))
    $cmd64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($script))
    $script = @"
__p=`$(echo $pw64 | base64 -d)
__c=`$(echo $cmd64 | base64 -d)
printf '%s\n' "`$__p" | sudo -S -p '' bash -c "`$__c"
"@
  }

  # Strip CR before encoding. PowerShell here-strings and multi-line strings use
  # CRLF; bash does not treat a trailing \r as whitespace, so it gets glued onto
  # the LAST token of the line - turning `ls /var/lib/ci/locks` into a lookup for
  # a path ending in a carriage return. Silent and baffling.
  $script = $script -replace "`r`n", "`n" -replace "`r", "`n"

  $payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($script))
  $sshArgs = Get-SshArgs $p
  & ssh @sshArgs "$($p['USER'])@$($p['HOST'])" "echo $payload | base64 -d | bash -s"
  exit $LASTEXITCODE
}

# -- -Secret : emit one decrypted credential, nothing else --------------------
if ($Secret) {
  $v = Unprotect-Field $p $Secret "${Secret}_ENC"
  if (-not $v) { Write-Error "no $Secret stored in $($p['_name'])"; exit 2 }
  Write-Output $v
  exit 0
}

# -- -SetPassword : DPAPI-encrypt, bound to this Windows account --------------
if ($SetPassword) {
  Write-Head "Encrypt a password into $($p['_name'])\vps.conf"
  Write-Host "  DPAPI-encrypted: only YOUR Windows account on THIS machine can read it."
  Write-Host "  A copied folder is useless to anyone else."
  Write-Host ""
  $which = Read-Host "  Which field? [1] PASSWORD  [2] SUDO_PASSWORD"
  $field = if ($which -eq '2') { 'SUDO_PASSWORD' } else { 'PASSWORD' }
  $sec = Read-Host "  Enter the $field" -AsSecureString
  $enc = ConvertFrom-SecureString $sec

  $conf = Join-Path $folder 'vps.conf'
  $encKey = "${field}_ENC"
  $out = New-Object System.Collections.Generic.List[string]
  $replaced = $false
  foreach ($line in (Get-Content $conf -Encoding UTF8)) {
    if ($line -match "^\s*$encKey\s*=") { $out.Add("$encKey=$enc"); $replaced = $true }
    elseif ($line -match "^\s*$field\s*=") { $out.Add("$field=") }   # blank the plaintext
    else { $out.Add($line) }
  }
  # Append only if the key was absent, so repeated runs never accumulate duplicates.
  if (-not $replaced) { $out.Add("$encKey=$enc") }
  Set-Content -Path $conf -Value $out -Encoding utf8
  Write-Ok "$encKey stored; plaintext $field cleared"
  exit 0
}

# -- -Info --------------------------------------------------------------------
if ($Info) {
  Write-Head "$($p['_name'])  --  $($p['DESCRIPTION'])"
  "  host        : {0}@{1}:{2}" -f $p['USER'], $p['HOST'], $(if ($p['PORT']) { $p['PORT'] } else { '22' }) | Write-Host
  $key = Resolve-InProfile $p['SSH_KEY'] $folder
  if ($key) { "  key         : {0} {1}" -f $key, $(if (Test-Path $key) { '' } else { '  (MISSING)' }) | Write-Host }
  if ($p['PASSWORD']) { Write-Warn "PASSWORD is stored in PLAINTEXT -- run -SetPassword to encrypt it" }
  elseif ($p['PASSWORD_ENC']) { Write-Host "  password    : (DPAPI-encrypted)" }
  if ($p['PUBLIC_URL']) { "  public      : {0}" -f $p['PUBLIC_URL'] | Write-Host }
  if ($p['OPS_BIN']) { "  ops scripts : {0}" -f $p['OPS_BIN'] | Write-Host }
  foreach ($e in Get-EnvList $p) {
    "  env {0,-8}: {1}" -f $e, $p["DIR_$($e.ToUpper())"] | Write-Host
  }
  if ($p['NOTES']) {
    Write-Host ""
    Write-Host "  Traps on this box:" -ForegroundColor Yellow
    foreach ($n in ($p['NOTES'] -split '\\n')) { if ($n.Trim()) { Write-Host "    - $($n.Trim())" -ForegroundColor Yellow } }
  }
  Write-Host ""
  exit 0
}

# -- -Test --------------------------------------------------------------------
if ($Test) {
  Write-Head "$($p['_name'])  ($($p['HOST']))"
  $fail = 0

  $port = if ($p['PORT']) { [int]$p['PORT'] } else { 22 }
  $tcp = Test-NetConnection -ComputerName $p['HOST'] -Port $port -WarningAction SilentlyContinue
  if ($tcp.TcpTestSucceeded) { Write-Ok "tcp $($p['HOST']):$port reachable" }
  else { Write-Bad "tcp $($p['HOST']):$port unreachable"; $fail++ }

  $sshArgs = Get-SshArgs $p
  $dest = "$($p['USER'])@$($p['HOST'])"
  $who = & ssh @sshArgs -o BatchMode=yes $dest 'echo $(whoami)@$(hostname)' 2>$null
  if ($LASTEXITCODE -eq 0 -and $who) { Write-Ok "ssh key auth  -> $who" }
  else { Write-Bad "ssh key auth failed"; $fail++ }

  # health endpoints are usually loopback-only, so check them ON the box
  foreach ($e in Get-EnvList $p) {
    $url = $p["HEALTH_$($e.ToUpper())"]
    if (-not $url) { continue }
    $code = & ssh @sshArgs -o BatchMode=yes $dest "curl -s -o /dev/null -w '%{http_code}' --max-time 15 '$url'" 2>$null
    if ($code -eq '200') { Write-Ok "$e health 200  ($url)" }
    else { Write-Bad "$e health $code  ($url)"; $fail++ }
  }

  if ($p['PUBLIC_URL']) {
    # GET, not HEAD: this app answers HEAD with 405. And PowerShell 5.1 can
    # negotiate TLS poorly against modern edges, so pin 1.2.
    try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}
    try {
      $r = Invoke-WebRequest -Uri $p['PUBLIC_URL'] -Method Get -TimeoutSec 25 -UseBasicParsing
      if ($r.StatusCode -eq 200) { Write-Ok "public $($p['PUBLIC_URL']) -> 200" }
      else { Write-Bad "public -> $($r.StatusCode)"; $fail++ }
    } catch {
      $code = $_.Exception.Response.StatusCode.value__
      if ($code) { Write-Bad "public $($p['PUBLIC_URL']) -> $code" } else { Write-Bad "public $($p['PUBLIC_URL']) unreachable" }
      $fail++
    }
  }

  Write-Host ""
  if ($fail -eq 0) { Write-Ok "all checks passed" } else { Write-Bad "$fail check(s) failed" }
  Write-Host ""
  exit $fail
}

# -- default: open an interactive shell ---------------------------------------
if ($p['NOTES']) {
  Write-Host ""
  Write-Host "  Traps on $($p['_name']):" -ForegroundColor Yellow
  foreach ($n in ($p['NOTES'] -split '\\n')) { if ($n.Trim()) { Write-Host "    - $($n.Trim())" -ForegroundColor Yellow } }
}
$sshArgs = Get-SshArgs $p
foreach ($f in ($p['LOCAL_FORWARDS'] -split ',' | Where-Object { $_ })) {
  $sshArgs += @('-L', $f.Trim())
}
Write-Host ""
Write-Host "  ssh $($p['USER'])@$($p['HOST'])" -ForegroundColor Cyan
Write-Host ""
& ssh @sshArgs "$($p['USER'])@$($p['HOST'])"
