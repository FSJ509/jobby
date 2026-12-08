@echo off
cd /d "%~dp0"
if not exist results mkdir results
echo ==== %date% %time% ==== >> results\run_log.txt
python sourcer_search.py --hours 24 >> results\run_log.txt 2>&1
