@echo off
echo ===================================================
echo   TruthStream - Fact-Check ^& Q^&A Social Media Bot
echo ===================================================
echo.
echo Starting backend server on http://localhost:8000 ...
echo Open your browser and go to: http://localhost:8000
echo.
echo Press CTRL+C to stop the server.
echo.
cd /d "%~dp0backend"
python -m uvicorn main:app --port 8000 --reload
