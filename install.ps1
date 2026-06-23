# install.ps1 — تثبيت المكتبات على Windows
# الاستخدام: .\install.ps1
# يدعم مجلد venv أو .venv

$ErrorActionPreference = "Stop"

Write-Host "=== LLM Trading System — Install ===" -ForegroundColor Cyan

# 1) اكتشاف أو إنشاء البيئة الافتراضية
$venvActivate = $null
foreach ($dir in @(".venv", "venv")) {
    $candidate = ".\$dir\Scripts\Activate.ps1"
    if (Test-Path $candidate) {
        $venvActivate = $candidate
        Write-Host "استخدام البيئة: $dir" -ForegroundColor DarkGray
        break
    }
}

if (-not $venvActivate) {
    Write-Host "إنشاء .venv..." -ForegroundColor Yellow
    python -m venv .venv
    $venvActivate = ".\.venv\Scripts\Activate.ps1"
}

Write-Host "تفعيل البيئة الافتراضية..." -ForegroundColor Yellow
& $venvActivate

# 2) مسار مؤقت قصير (يحل خطأ المسار الطويل لـ llama-cpp-python على Windows)
New-Item -ItemType Directory -Force -Path "C:\tmp" | Out-Null
$env:TMP = "C:\tmp"
$env:TEMP = "C:\tmp"
Write-Host "TEMP=$env:TEMP" -ForegroundColor DarkGray

# 3) ترقية pip
python -m pip install --upgrade pip

# 4) تثبيت llama-cpp-python أولاً (بناء من المصدر على Python 3.14 — قد يستغرق 5-10 دقائق)
Write-Host "`nتثبيت llama-cpp-python (قد يستغرق وقتاً على Python 3.14)..." -ForegroundColor Yellow
pip install llama-cpp-python --no-cache-dir
if ($LASTEXITCODE -ne 0) {
    Write-Host "`nفشل التثبيت." -ForegroundColor Red
    Write-Host "الحلول المقترحة:" -ForegroundColor Yellow
    Write-Host "  1) تأكد من TEMP=C:\tmp (تم تعيينه تلقائياً)" -ForegroundColor White
    Write-Host "  2) استخدم Python 3.11 (أسرع — عجلات جاهزة):" -ForegroundColor White
    Write-Host "       py -3.11 -m venv .venv" -ForegroundColor White
    Write-Host "       .\.venv\Scripts\Activate.ps1" -ForegroundColor White
    Write-Host "       .\install.ps1" -ForegroundColor White
    exit 1
}

# 5) بقية المكتبات
Write-Host "`nتثبيت بقية المتطلبات..." -ForegroundColor Yellow
pip install -r requirements.txt --no-cache-dir

Write-Host "`n=== اكتمل التثبيت ===" -ForegroundColor Green
python -c "import MetaTrader5, flask, pandas; print('MetaTrader5 OK')"
python -c "import llama_cpp; print('llama-cpp-python OK')"

Write-Host "`nتشغيل لوحة التحكم:" -ForegroundColor Cyan
Write-Host '  $env:PYTHONUTF8="1"; python main.py --mode dashboard' -ForegroundColor White
