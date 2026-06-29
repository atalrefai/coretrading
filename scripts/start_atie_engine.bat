@echo off
chcp 65001 >nul
cd /d "%~dp0.."
python -c "import json; from pathlib import Path; p=Path('data/job_status/pending'); p.mkdir(parents=True, exist_ok=True); Path('data/job_status/pending/manual_atie.json').write_text(json.dumps({'job_key':'atie_engine','config_path':'config.yaml'}, ensure_ascii=False), encoding='utf-8')"
start "ATIE Engine" cmd /k "python main.py --mode worker-atie-engine --job-file data\job_status\pending\manual_atie.json --config config.yaml"
