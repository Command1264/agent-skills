#Requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('(?-i)\A[a-z][a-z0-9]*\z')][string]$Type,
    [Parameter(Mandatory)][ValidatePattern('(?-i)\A[a-z0-9]+(?:-[a-z0-9]+)*\z')][string]$Name,
    [ValidateNotNullOrEmpty()][string]$Base = 'develop',
    [switch]$Apply,
    [string]$Locale
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# Messages: locales/<tag>.json, the same catalog format and rules as the Python Skills.
$localeDirectory = Join-Path (Split-Path -Parent $PSScriptRoot) 'locales'
$defaultLocale = 'zh-TW'
$messageLocale = $defaultLocale
$catalogs = @{}

function Read-MessageCatalog([string]$Tag) {
    if (!$catalogs.ContainsKey($Tag)) {
        $path = Join-Path $localeDirectory "$Tag.json"
        try {
            $value = [IO.File]::ReadAllText($path, [Text.UTF8Encoding]::new($false, $true)) | ConvertFrom-Json -AsHashtable
        } catch {
            throw "cannot read message catalog $Tag.json: $($_.Exception.Message)"
        }
        if ($value -isnot [Collections.IDictionary] -or @($value.Values | Where-Object { $_ -isnot [string] }).Count) {
            throw "message catalog $Tag.json must map string keys to strings"
        }
        $catalogs[$Tag] = $value
    }
    $catalogs[$Tag]
}

function Get-Text([string]$Key, [hashtable]$Values = @{}) {
    $template = (Read-MessageCatalog $messageLocale)[$Key]
    if ($null -eq $template) { $template = (Read-MessageCatalog $defaultLocale)[$Key] }
    if ($null -eq $template) { throw "message key not in default catalog: $Key" }
    [regex]::Replace($template, '\{([a-z_]+)\}', {
        param($match)
        $name = $match.Groups[1].Value
        if ($Values.ContainsKey($name)) { [string]$Values[$name] } else { $match.Value }
    })
}

function ConvertTo-LocaleTag([string]$Value) {
    $parts = @($Value.Trim().Replace('_', '-').Split('-'))
    if (!$parts[0]) { return '' }
    $tail = foreach ($part in $parts | Select-Object -Skip 1) {
        if (!$part) { continue }
        if ($part.Length -eq 2) { $part.ToUpperInvariant() } else { $part.Substring(0, 1).ToUpperInvariant() + $part.Substring(1).ToLowerInvariant() }
    }
    (@($parts[0].ToLowerInvariant()) + @($tail)) -join '-'
}

function Select-MessageLocale([string]$Requested) {
    if (!$Requested) { return $defaultLocale }
    $available = @(Get-ChildItem -LiteralPath $localeDirectory -Filter '*.json' -File | ForEach-Object BaseName | Sort-Object)
    $tag = ConvertTo-LocaleTag $Requested
    $candidates = @($available | Where-Object { $_ -ceq $tag -or $_ -ceq $tag.Split('-')[0] } | Sort-Object { $_ -cne $tag })
    if (!$candidates.Count) {
        [Console]::Error.WriteLine((Get-Text 'locale.unsupported' @{ requested = $Requested; default = $defaultLocale; available = $available -join ', ' }))
        return $defaultLocale
    }
    $match = $candidates[0]
    try {
        $null = Read-MessageCatalog $match
    } catch {
        if ($match -ceq $defaultLocale) { throw }
        [Console]::Error.WriteLine((Get-Text 'locale.catalog_invalid' @{ locale = $match; default = $defaultLocale }))
        return $defaultLocale
    }
    $match
}

# Earliest date a major version may switch the default locale to en (#108, docs/agents/release.md).
$defaultLocaleChangeNotBefore = '2027-02-02'
$requestedLocale = if ($Locale) { $Locale } else { [Environment]::GetEnvironmentVariable('COMMAND1264_SKILLS_LOCALE') }
$messageLocale = Select-MessageLocale $requestedLocale
if (!$requestedLocale) { [Console]::Error.WriteLine((Get-Text 'locale.default_changing' @{ date = $defaultLocaleChangeNotBefore })) }

$git = (Get-Command git -CommandType Application | Select-Object -First 1).Source
if ((Get-Location).Provider.Name -ne 'FileSystem') { throw (Get-Text 'error.not_filesystem') }

foreach ($variable in 'GIT_DIR','GIT_COMMON_DIR','GIT_WORK_TREE','GIT_INDEX_FILE','GIT_OBJECT_DIRECTORY','GIT_ALTERNATE_OBJECT_DIRECTORIES','GIT_NAMESPACE','GIT_QUARANTINE_PATH') {
    if ([Environment]::GetEnvironmentVariable($variable)) {
        throw (Get-Text 'error.git_environment' @{ variable = $variable })
    }
}

function Invoke-Git([string]$Directory, [string[]]$Arguments) {
    $info = [Diagnostics.ProcessStartInfo]::new()
    $info.FileName = $git
    $info.WorkingDirectory = $Directory
    $info.UseShellExecute = $false
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.StandardOutputEncoding = [Text.UTF8Encoding]::new($false, $true)
    $info.ArgumentList.Add('-c')
    $info.ArgumentList.Add('core.hooksPath=/dev/null')
    foreach ($argument in $Arguments) { $info.ArgumentList.Add($argument) }

    $process = [Diagnostics.Process]::Start($info)
    try {
        $output = $process.StandardOutput.ReadToEndAsync()
        $diagnostics = $process.StandardError.ReadToEndAsync()
        $process.WaitForExit()
        $message = $diagnostics.GetAwaiter().GetResult().Trim()
        if ($process.ExitCode -ne 0) { throw (Get-Text 'error.git_failed' @{ code = $process.ExitCode; message = $message }) }
        return $output.GetAwaiter().GetResult()
    } finally {
        $process.Dispose()
    }
}

function Get-WorktreeRecords([string]$Directory) {
    $output = Invoke-Git $Directory @('worktree','list','--porcelain','-z')
    foreach ($record in $output.Split([string]::new([char]0, 2), [StringSplitOptions]::RemoveEmptyEntries)) {
        $fields = $record.Split([char]0)
        if (!$fields[0].StartsWith('worktree ', [StringComparison]::Ordinal)) { throw (Get-Text 'error.worktree_list') }
        [pscustomobject]@{
            Path = [IO.Path]::GetFullPath($fields[0].Substring(9))
            Bare = $fields -ccontains 'bare'
            Fields = $fields
        }
    }
}

function Get-GitCommonDirectory([string]$Directory) {
    $output = Invoke-Git $Directory @('rev-parse','--path-format=absolute','--git-common-dir')
    [IO.Path]::GetFullPath($output.TrimEnd([char[]]@(13,10)))
}

function Assert-DirectDirectory([string]$Path) {
    $current = Get-Item -LiteralPath $Path -Force
    while ($null -ne $current) {
        if ($current -isnot [IO.DirectoryInfo] -or $current.Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) {
            throw (Get-Text 'error.redirected_directory' @{ path = $current.FullName })
        }
        $current = $current.Parent
    }
}

$cwd = (Get-Location).ProviderPath
$worktrees = @(Get-WorktreeRecords $cwd)
if (!$worktrees.Count -or $worktrees[0].Bare) { throw (Get-Text 'error.no_main_checkout') }
$main = $worktrees[0].Path
Assert-DirectDirectory $main

$pathComparison = if ($IsWindows) { [StringComparison]::OrdinalIgnoreCase } else { [StringComparison]::Ordinal }
if (![string]::Equals((Get-GitCommonDirectory $cwd), (Get-GitCommonDirectory $main), $pathComparison)) {
    throw (Get-Text 'error.git_dir_mismatch')
}
$mainTop = (Invoke-Git $main @('rev-parse','--show-toplevel')).TrimEnd([char[]]@(13,10))
if (![string]::Equals([IO.Path]::GetFullPath($mainTop), $main, $pathComparison)) { throw (Get-Text 'error.main_root') }
if ([IO.Path]::GetFileName($main) -ine 'repo') { throw (Get-Text 'error.main_not_repo' @{ path = $main }) }

$parent = [IO.Path]::GetDirectoryName($main)
$destinationRoot = Join-Path $parent 'worktrees'
$leaf = "$Type-$Name"
$destination = Join-Path $destinationRoot $leaf
$branch = "agent/$Type/$Name"
$branchRef = "refs/heads/$branch"
$baseRef = "refs/heads/$Base"
$null = Invoke-Git $main @('check-ref-format', $branchRef)
$null = Invoke-Git $main @('check-ref-format', $baseRef)
$commit = (Invoke-Git $main @('rev-parse','--verify','--end-of-options',"$baseRef^{commit}")).Trim()
if ($commit -cnotmatch '\A(?:[a-f0-9]{40}|[a-f0-9]{64})\z') { throw (Get-Text 'error.base_commit') }

$refs = (Invoke-Git $main @('for-each-ref','--format=%(refname)','refs/heads')).Split([char]10)
foreach ($refLine in $refs) {
    $ref = $refLine.TrimEnd([char]13)
    if ($ref -ieq $branchRef -or $ref.StartsWith("$branchRef/", [StringComparison]::OrdinalIgnoreCase) -or
        ($ref -and $branchRef.StartsWith("$ref/", [StringComparison]::OrdinalIgnoreCase))) {
        throw (Get-Text 'error.branch_taken' @{ ref = $ref })
    }
}
foreach ($entry in $worktrees) {
    if ([string]::Equals($entry.Path, $destination, [StringComparison]::OrdinalIgnoreCase)) {
        throw (Get-Text 'error.worktree_registered' @{ path = $destination })
    }
}

$containers = @(Get-ChildItem -LiteralPath $parent -Force | Where-Object Name -ieq 'worktrees')
if ($containers.Count -gt 1 -or ($containers.Count -eq 1 -and $containers[0].Name -cne 'worktrees')) {
    throw (Get-Text 'error.worktrees_case' @{ path = $parent })
}
if ($containers.Count -eq 1) {
    Assert-DirectDirectory $destinationRoot
    if (Get-ChildItem -LiteralPath $destinationRoot -Force | Where-Object Name -ieq $leaf) {
        throw (Get-Text 'error.destination_exists' @{ path = $destination })
    }
}

if ($Apply) {
    try {
        $null = Invoke-Git $main @('worktree','add','-b',$branch,'--',$destination,$commit)
        $created = @(Get-WorktreeRecords $main | Where-Object {
            [string]::Equals($_.Path, $destination, $pathComparison)
        })
        if ($created.Count -ne 1 -or $created[0].Fields -cnotcontains "branch $branchRef" -or
            $created[0].Fields -cnotcontains "HEAD $commit") {
            throw (Get-Text 'error.created_mismatch')
        }
    } catch {
        throw (Get-Text 'error.apply_incomplete' @{ destination = $destination; branch = $branch; message = $_.Exception.Message })
    }
}
[pscustomobject]@{
    Status = if ($Apply) { 'Created' } else { 'Preview' }
    MainRepository = $main
    Worktree = $destination
    Branch = $branch
    Base = $Base
    Commit = $commit
}
