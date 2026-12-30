$ErrorActionPreference = "Stop"
$projectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$blenderExe = "C:\Program Files\Blender Foundation\Blender 4.5\blender.exe"
if (-not (Test-Path $blenderExe)) {
    $blenderExe = "C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe"
}
$launchScript = Join-Path $projectDir "launch_voxelbash.py"
$wsh = New-Object -ComObject WScript.Shell

$targets = @(
    (Join-Path $projectDir "VoxelBash.lnk"),
    (Join-Path ([Environment]::GetFolderPath("Desktop")) "VoxelBash.lnk")
)

foreach ($lnkPath in $targets) {
    $sc = $wsh.CreateShortcut($lnkPath)
    $sc.TargetPath = $blenderExe
    $sc.Arguments = "--factory-startup --python `"$launchScript`""
    $sc.WorkingDirectory = $projectDir
    $sc.Description = "Launch VoxelBash Studio (Voxel-Bash + Vector-CAD for Godot)"
    $sc.IconLocation = "$blenderExe,0"
    $sc.Save()
    Write-Output "Created shortcut: $lnkPath"
}
