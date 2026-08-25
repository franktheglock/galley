@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo Creating virtualenv...
  py -3 -m venv .venv
  if errorlevel 1 python -m venv .venv
)

call ".venv\Scripts\activate.bat"
python -m pip install -r requirements.txt -q

set PDF2MD_PROVIDER=local
set PDF2MD_BASE_URL=http://192.168.1.129:8084/v1
set PDF2MD_MODEL=Qwen3.5-2B
set PDF2MD_CONCURRENCY=2

start "" "http://127.0.0.1:8765"
python -m uvicorn app:app --host 127.0.0.1 --port 8765
endlocal
