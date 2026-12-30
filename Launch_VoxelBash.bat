@echo off
setlocal

set "SCRIPT_DIR=%~dp0"
set "BLENDER_EXE="

if exist "C:\Program Files\Blender Foundation\Blender 4.5\blender.exe" (
    set "BLENDER_EXE=C:\Program Files\Blender Foundation\Blender 4.5\blender.exe"
) else if exist "C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe" (
    set "BLENDER_EXE=C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe"
)

if "%BLENDER_EXE%"=="" (
    echo [VoxelBash] Could not find Blender executable.
    pause
    exit /b 1
)

start "" "%BLENDER_EXE%" --factory-startup --python "%SCRIPT_DIR%launch_voxelbash.py"
