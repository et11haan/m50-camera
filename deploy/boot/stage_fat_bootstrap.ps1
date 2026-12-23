[CmdletBinding()]
param([Parameter(Mandatory=$true)][ValidatePattern('^[A-Za-z]$')][string]$DriveLetter,[string]$ExpectedOriginalSha256,[switch]$Apply,[switch]$IncludeOled,[switch]$KnownWarningReviewed)
$ErrorActionPreference='Stop'
$drive=$DriveLetter.ToUpperInvariant();$root="${drive}:\";$part=Get-Partition -DriveLetter $drive;$disk=Get-Disk -Number $part.DiskNumber;$vol=Get-Volume -DriveLetter $drive
if($disk.BusType -ne 'USB' -or $disk.FriendlyName -ne '__M50_USB_FRIENDLY_NAME__' -or $disk.SerialNumber.Trim() -ne '__M50_USB_SERIAL__' -or $disk.Size -ne 0 -or $disk.PartitionStyle -ne 'MBR' -or $disk.IsBoot -or $disk.IsSystem -or $part.PartitionNumber -ne 1 -or $part.Size -ne 536870912 -or $vol.FileSystem -ne 'FAT32' -or $vol.FileSystemLabel -ne 'system-boot'){throw 'Exact authorized PNY USB boot partition does not match. No writes.'}
$cmd=Join-Path $root 'cmdline.txt';$stage=Join-Path $root 'm50-recovery-20261223';$tmp=Join-Path $root 'cmdline.m50-new.tmp';$bytes=[IO.File]::ReadAllBytes($cmd);$sha=(Get-FileHash -LiteralPath $cmd -Algorithm SHA256).Hash.ToLowerInvariant()
if($bytes.Count -eq 0 -or ($bytes |Where-Object {$_ -gt 127})){throw 'Unexpected command line bytes'}
$raw=[Text.Encoding]::ASCII.GetString($bytes);$eol='';if($raw.EndsWith("`r`n")){$eol="`r`n"}elseif($raw.EndsWith("`n")){$eol="`n"};$base=$raw.Substring(0,$raw.Length-$eol.Length)
if($base -match '[\r\n]' -or $base -match '(^|\s)(systemd\.(run|wants|unit)|m50_recovery)(=|\s|$)'){throw 'Unexpected multiline or existing recovery parameters; refusing'}
# Use ordinary boot target even if generator/unit missing; Wants is not Requires.
$append=' systemd.unit=multi-user.target systemd.wants=kernel-command-line.service systemd.run="/bin/bash /boot/firmware/m50-recovery-20261223/m50-recovery-20261223.sh" systemd.run_success_action=none systemd.run_failure_action=none m50_recovery=20261223'
$newbytes=[Text.Encoding]::ASCII.GetBytes($base+$append+$eol)
$newsha=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($newbytes)).ToLowerInvariant()
[pscustomobject]@{Mode=if($Apply){'APPLY REQUESTED'}else{'READ-ONLY PLAN'};DiskNumber=$disk.Number;Serial=$disk.SerialNumber;Partition=$part.PartitionNumber;Volume=$vol.FileSystemLabel;Health=$vol.HealthStatus;OriginalSHA256=$sha;ModifiedSHA256=$newsha;IncludeOled=$IncludeOled.IsPresent;Append=$append}|Format-List
if(!$Apply){return}
if(!$ExpectedOriginalSha256 -or $ExpectedOriginalSha256.ToLowerInvariant() -ne $sha){throw 'Expected exact original SHA required from read-only review'}
if($vol.HealthStatus -ne 'Healthy' -and !$KnownWarningReviewed){throw 'Volume health warning must be explicitly reviewed before any write; never repair or format'}
if((Test-Path -LiteralPath $stage) -or (Test-Path -LiteralPath $tmp)){throw 'Recovery stage/temp already present; inspect before additional write'}
$src=$PSScriptRoot;$files=@('m50-recovery-20261223.sh','m50-direct-local.nmconnection','m50_candidate_exact_paths.zip');foreach($n in $files){if(!(Test-Path -LiteralPath (Join-Path $src $n) -PathType Leaf)){throw "Missing local payload $n"}}
$localBackup=Join-Path $src ("cmdline.original.$sha.txt");if(Test-Path -LiteralPath $localBackup){if((Get-FileHash -LiteralPath $localBackup).Hash.ToLowerInvariant() -ne $sha){throw 'Existing PC backup hash mismatch'}}else{[IO.File]::WriteAllBytes($localBackup,$bytes)}
if((Get-FileHash -LiteralPath $localBackup).Hash.ToLowerInvariant() -ne $sha){throw 'PC backup mismatch'}
# Stage FAT payload before changing cmdline; no credentials stored.
New-Item -ItemType Directory -Path $stage |Out-Null
foreach($n in $files){Copy-Item -LiteralPath (Join-Path $src $n) -Destination (Join-Path $stage $n);if((Get-FileHash -LiteralPath (Join-Path $src $n)).Hash -ne (Get-FileHash -LiteralPath (Join-Path $stage $n)).Hash){throw "Payload copy mismatch: $n"}}
[IO.File]::WriteAllBytes((Join-Path $stage 'cmdline.original'),$bytes)
if((Get-FileHash -LiteralPath (Join-Path $stage 'cmdline.original')).Hash.ToLowerInvariant() -ne $sha){throw 'FAT backup failed checksum'}
[IO.File]::WriteAllText((Join-Path $stage 'original.sha256'),"$sha  cmdline.original`n",[Text.UTF8Encoding]::new($false))
[IO.File]::WriteAllText((Join-Path $stage 'modified.sha256'),"$newsha  cmdline.txt`n",[Text.UTF8Encoding]::new($false))
if($IncludeOled){[IO.File]::WriteAllText((Join-Path $stage 'INSTALL_OLED'),"Reviewed OLED installation enabled`n",[Text.UTF8Encoding]::new($false));$files+='INSTALL_OLED'}
$rows=foreach($n in $files){$h=(Get-FileHash -LiteralPath (Join-Path $stage $n)).Hash.ToLowerInvariant();"$h  $n"};[IO.File]::WriteAllText((Join-Path $stage 'payload.sha256'),(($rows -join "`n")+"`n"),[Text.UTF8Encoding]::new($false))
[IO.File]::WriteAllBytes($tmp,$newbytes)
if((Get-FileHash -LiteralPath $tmp).Hash.ToLowerInvariant() -ne $newsha){throw 'Modified temp checksum mismatch'}
# Only exact staged original then atomic move-replace. Preserve independently verified backup on PC and FAT.
if((Get-FileHash -LiteralPath $cmd).Hash.ToLowerInvariant() -ne $sha){throw 'Original changed during staging; no cmdline replacement'}
try{[IO.File]::Move($tmp,$cmd,$true);if((Get-FileHash -LiteralPath $cmd).Hash.ToLowerInvariant() -ne $newsha){throw 'Modified readback mismatch'}}catch{[IO.File]::WriteAllBytes($cmd,$bytes);if((Get-FileHash -LiteralPath $cmd).Hash.ToLowerInvariant() -ne $sha){throw 'CRITICAL original restore failed; inspect PC backup'};throw}
Write-Host 'Staged boot fallback and verified bytes. Safely eject USB before Pi boot. Keep independent PC backup.'
