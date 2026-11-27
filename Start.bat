@echo off
setlocal
cd /d "%~dp0" || exit /b 1
rem Use regular 64-bit Python 3.11. Keep libraries beside this script.
set "python=py -3.11"
%python% -c "import sys" >nul 2>&1
if errorlevel 1 set "python=python"
%python% -c "import sys,struct,tkinter; sys.exit(not (sys.version_info[:2] == (3,11) and struct.calcsize('P') == 8 and sys.prefix == sys.base_prefix))" >nul 2>&1
if errorlevel 1 goto need_python
set "PYTHONPATH=%~dp0_packages"
set "PYTHONNOUSERSITE=1"
%python% -c "import cv2, numpy, pyvirtualcam" >nul 2>&1
if not errorlevel 1 goto run
echo First run: downloading OpenCV, NumPy and pyvirtualcam from pypi.org to _packages.
%python% -m pip --isolated install --index-url https://pypi.org/simple --only-binary=:all: --upgrade --target "%~dp0_packages" opencv-python==4.14.0.94 numpy==2.4.6 pyvirtualcam==0.15.0
if errorlevel 1 goto failed
:run
%python% "%~dp0skull.py"
if errorlevel 1 goto failed
exit /b 0
:need_python
echo Install Python 3.11 for Windows x64 with tkinter and pip from python.org, then run this file again.
:failed
pause
exit /b 1
