@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist ".build-art\package-env\Scripts\python.exe" (
    py -3.12 -m venv ".build-art\package-env" || goto :failed
)
set "PYTHON=.build-art\package-env\Scripts\python.exe"
"%PYTHON%" -m pip install -r requirements-build.txt || goto :failed
"%PYTHON%" -m unittest discover -s tests -v || goto :failed
"%PYTHON%" build.py || goto :failed
echo Built dist\PromiliaPrelude.exe
popd
pause
exit /b 0
:failed
echo Build failed. Check the messages above.
popd
pause
exit /b 1
