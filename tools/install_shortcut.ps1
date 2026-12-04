# Adds "Bac Exercise Splitter" to the Windows Start menu. Called by Start.bat.
#
#  - first start: creates the shortcut;
#  - project folder moved: updates the existing shortcut to the new place;
#  - shortcut deleted by the user later: leaves it deleted (a marker in data\ remembers it was made).
#
# Pin it to Start or the taskbar by right-clicking it in the Start menu.

param(
    [Parameter(Mandatory = $true)] [string] $ProjectDir,
    [string] $ShortcutDir = [Environment]::GetFolderPath('Programs')   # Start menu > Programs
)

$ErrorActionPreference = 'Stop'

$ProjectDir = (Resolve-Path -LiteralPath $ProjectDir).Path.TrimEnd('\')
$bat = Join-Path $ProjectDir 'Start.bat'
$link = Join-Path $ShortcutDir 'Bac Exercise Splitter.lnk'
$marker = Join-Path $ProjectDir 'data\shortcut_created'
$arguments = '/c "' + $bat + '"'

$shell = New-Object -ComObject WScript.Shell

if (Test-Path -LiteralPath $link) {
    if ($shell.CreateShortcut($link).Arguments -eq $arguments) { exit 0 }   # already correct
    $action = 'Updated'                                                     # project was moved
} elseif (Test-Path -LiteralPath $marker) {
    exit 0                                                                  # removed on purpose
} else {
    $action = 'Added'
}

$s = $shell.CreateShortcut($link)
$s.TargetPath = Join-Path $env:WINDIR 'System32\cmd.exe'
$s.Arguments = $arguments
$s.WorkingDirectory = $ProjectDir
$s.WindowStyle = 7                                  # start minimized: the window is the app
$s.IconLocation = (Join-Path $env:WINDIR 'System32\imageres.dll') + ',109'
$s.Description = 'Split Bacalaureat exams into exercises and make homework PDFs'
$s.Save()

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $marker) | Out-Null
Set-Content -LiteralPath $marker -Value (Get-Date -Format s) -Encoding ascii

Write-Host "$action 'Bac Exercise Splitter' in the Start menu. Right-click it there to pin it to Start or the taskbar."
