# دليل المشروع الشامل
## منظومة التداول الذكي — LLM + MetaTrader 5

> وثيقة تشرح بنية المشروع، مكوناته، طريقة التشغيل، ولوحة التحكم.

---

## 1. ما هو هذا المشروع؟

منظومة تداول آلية تجمع بين:

- **MetaTrader 5 (MT5)** — مصدر بيانات السوق وتنفيذ الأوامر
- **نماذج LLM محلية (GGUF)** — تحليل السوق واتخاذ قرارات BUY / SELL / HOLD
- **مؤشرات فنية** — RSI, MACD, EMA, Bollinger, ATR وغيرها
- **إدارة مخاطر** — حجم الصفقة، SL/TP، حدود الخسارة
- **لوحة تحكم ويب** — مراقبة وتشغيل المنظومة من المتصفح

### تدفق العمل

```
MT5 → جلب البيانات → المؤشرات → Prompt → LLM → إشارة → إدارة المخاطر → تنفيذ على MT5
```

---

## 2. هيكل المجلدات

```
TR/
├── main.py                 # نقطة الدخول (CLI)
├── config.yaml             # الإعدادات الرئيسية
├── requirements.txt        # الحزم المطلوبة
├── install.ps1             # سكربت تثبيت Windows
├── PROJECT_GUIDE.md        # هذا الملف
├── README.md               # التوثيق التفصيلي الأصلي
│
├── src/                    # الكود المصدري
│   ├── data_fetcher.py     # الاتصال بـ MT5 وجلب البيانات
│   ├── indicators.py       # المؤشرات الفنية
│   ├── prompt_builder.py   # بناء نص الـ Prompt للنموذج
│   ├── trading_llm.py      # محرك GGUF وتحليل الإشارات
│   ├── risk_manager.py     # إدارة المخاطر
│   ├── executor.py         # تنفيذ وإغلاق الصفقات
│   ├── backtester.py       # الاختبار الخلفي
│   ├── trading_bot.py      # بوت التداول في الخلفية
│   ├── mtf_analyzer.py     # تحليل H4/H1/M15/M5 + confluence
│   ├── trade_memory.py     # ذاكرة الصفقات (SQLite)
│   ├── economic_calendar.py# تقويم الأخبار الاقتصادية
│   ├── ensemble_engine.py  # تصويت متعدد لعينات LLM
│   ├── learning_bridge.py  # توحيد التعلم بين الذاكرة وقاعدة المعرفة
│   ├── daily_scheduler.py  # تقارير يومية مجدولة
│   ├── notifier.py         # Telegram + Email + صوت
│   ├── backup_manager.py   # نسخ احتياطي يومي
│   ├── health_monitor.py   # مراقبة صحة المنظومة
│   ├── credentials.py      # keyring لكلمة مرور MT5
│   └── web_app.py          # خادم لوحة التحكم (Flask)
│
├── templates/
│   └── dashboard.html      # واجهة لوحة التحكم
│
├── static/
│   ├── css/dashboard.css   # التصميم
│   └── js/dashboard.js     # منطق الواجهة
│
├── models/                 # نماذج GGUF (يُحمّل يدوياً)
├── data/
│   └── backtest_results/   # نتائج الاختبار الخلفي
├── logs/                   # سجلات التداول والأخطاء
└── tests/                  # اختبارات الوحدة
```

---

## 3. شرح الملفات الأساسية

### `main.py`
نقطة التشغيل عبر سطر الأوامر:

| الأمر | الوظيفة |
|-------|---------|
| `python main.py --mode dashboard` | تشغيل لوحة التحكم |
| `python main.py --mode analyze` | تحليل واحد بدون تنفيذ |
| `python main.py --mode backtest` | اختبار خلفي |
| `python main.py --mode demo` | تداول تجريبي (Dry Run) |
| `python main.py --mode live` | تداول حقيقي |

### `config.yaml`
يحتوي على:

| القسم | المحتوى |
|-------|---------|
| `trading` | الرمز، الإطار الزمني، المخاطرة، الثقة |
| `model` | مسار نموذج GGUF وإعداداته |
| `mt5` | رقم الحساب، السيرفر، كلمة المرور |
| `risk` | حدود المخاطر ومعاملات ATR |
| `upgrades` | ميزات محسّنة: MTF، trailing، partial close، ensemble |
| `notifications` | Telegram، Email، صوت |
| `scheduler` | التقرير اليومي المجدول |
| `security` | keyring لكلمة مرور MT5 |
| `backup` / `health` | النسخ الاحتياطي ومراقبة الصحة |
| `backtesting` | إعدادات الاختبار الخلفي و Walk-Forward |
| `logging` | مسارات السجلات |
| `web` | منفذ لوحة التحكم |

### `src/data_fetcher.py`
- الاتصال بـ MT5
- جلب الشموع التاريخية (OHLCV)
- جلب السعر اللحظي (Tick)
- معلومات الحساب والصفقات المفتوحة

### `src/indicators.py`
- EMA 9/21/50، SMA 200
- RSI، MACD، Bollinger Bands، ATR
- Stochastic، Volume Ratio
- تصنيف حالة السوق (صاعد / هابط / عرضي / متذبذب)

### `src/prompt_builder.py`
يحوّل البيانات الرقمية إلى نص منظم يفهمه نموذج LLM، مع دعم Few-Shot اختياري.

### `src/trading_llm.py`
- تحميل نموذج GGUF عبر `llama-cpp-python`
- إرسال الـ Prompt واستقبال الإشارة
- تحليل الرد: SIGNAL, CONFIDENCE, SL, TP, REASON

### `src/risk_manager.py`
- التحقق من صلاحية الإشارة
- حساب حجم الصفقة (Lots)
- حساب SL/TP
- فحص الخسارة اليومية والـ Drawdown

### `src/executor.py`
- تحويل الإشارة إلى أمر MT5
- إغلاق صفقة واحدة
- إغلاق جميع الصفقات / الرابحة / الخاسرة

### `src/backtester.py`
محاكاة أداء النموذج على بيانات تاريخية وحفظ التقارير في `data/backtest_results/`.

### `src/trading_bot.py`
تشغيل حلقة التداول الآلي في thread خلفي (Demo أو Live).

### `src/web_app.py`
خادم Flask يوفر واجهة API للوحة التحكم.

---

## 4. لوحة التحكم (Dashboard)

### التشغيل

```powershell
.\venv\Scripts\Activate.ps1
python main.py --mode dashboard
```

افتح: **http://127.0.0.1:8080**

### التبويبات

| التبويب | الوظيفة |
|---------|---------|
| نظرة عامة | الرصيد، السعر، المخطط، آخر إشارة |
| السوق | المؤشرات وجدول الشموع |
| تحليل LLM | تشغيل تحليل يدوي |
| التداول الآلي | حالة البوت وتفعيل/تعطيل |
| الصفقات | عرض وإغلاق الصفقات |
| Backtest | تشغيل Backtest / Walk-Forward وعرض تقارير HTML |
| الأداء | Equity curve، histogram، Win Rate حسب الجلسة/الساعة |
| الذاكرة | دروس الصفقات وإعدادات Telegram |
| الإعدادات | تعديل config.yaml |
| حالة النظام | النواقص والجاهزية |
| السجلات | logs التداول والأخطاء |

### الشريط العلوي (Navbar)

- **الرصيد الحالي** و **Equity** — يتحدّثان تلقائياً
- **تفعيل / تعطيل التداول الآلي** — زر تبديل (Demo افتراضياً)
- **إعدادات MT5** — رقم الحساب، السيرفر، كلمة المرور
- شارات الحالة: MT5 | Model | Bot

### أزرار إغلاق الصفقات

| الزر | الوظيفة |
|------|---------|
| إغلاق الرابحة | يغلق الصفقات ذات الربح العائم > 0 |
| إغلاق الخاسرة | يغلق الصفقات ذات الربح العائم < 0 |
| إغلاق الكل | يغلق جميع صفقات النظام (magic_number) |

---

## 5. واجهات API الرئيسية

| المسار | الوظيفة |
|--------|---------|
| `GET /api/status` | حالة النظام والحساب |
| `POST /api/connect` | الاتصال بـ MT5 |
| `GET/POST /api/mt5/settings` | إعدادات MT5 |
| `POST /api/mt5/test` | تجربة الاتصال |
| `GET /api/market` | بيانات السوق |
| `POST /api/analyze` | تحليل LLM |
| `GET /api/positions` | الصفقات المفتوحة |
| `POST /api/positions/close` | إغلاق (ticket / filter) |
| `POST /api/trading/start` | تشغيل البوت |
| `POST /api/trading/stop` | إيقاف البوت |
| `GET /api/trading/status` | حالة البوت |
| `POST /api/backtests/run` | تشغيل backtest |
| `GET /api/mtf/analysis` | تحليل Multi-Timeframe |
| `GET /api/performance/report` | إحصائيات الأداء والتحليل الزمني |
| `GET /api/backtests/reports/<file>` | تقرير HTML للاختبار الخلفي |
| `GET /api/memory/*` | ذاكرة الصفقات والدروس |
| `GET /api/calendar/today` | أحداث اليوم الاقتصادية |
| `POST /api/backup/run` | نسخ احتياطي يدوي |
| `GET/POST /api/config` | قراءة/حفظ الإعدادات |

### إغلاق الصفقات — مثال API

```json
POST /api/positions/close
{ "filter": "winners" }   // winners | losers | all
{ "ticket": 12345678 }    // صفقة واحدة
```

---

## 6. المتطلبات

| المتطلب | التفاصيل |
|---------|----------|
| نظام التشغيل | Windows (لـ MT5) |
| Python | 3.11 أو 3.12 (موصى به) |
| MetaTrader 5 | مثبّت ومفتوح |
| نموذج GGUF | في مجلد `models/` |
| الحزم | `pip install -r requirements.txt` |

### تثبيت سريع

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

---

## 7. إعداد MT5

1. افتح MetaTrader 5 وسجّل الدخول
2. من لوحة التحكم → أيقونة MT5 → أدخل:
   - رقم الحساب
   - اسم السيرفر
   - كلمة المرور
3. اضغط **Test** ثم **حفظ**
4. اضغط **اتصال MT5**

أو عدّل `config.yaml` مباشرة:

```yaml
mt5:
  login: 12345678
  password: "your_password"
  server: "Broker-Demo"
  magic_number: 98765
```

---

## 8. النموذج (GGUF)

المشروع لا يتضمن النموذج — يجب تحميله يدوياً:

1. حمّل نموذجاً من [Hugging Face / TheBloke](https://huggingface.co/TheBloke)
2. ضعه في `models/`
3. حدّث المسار في `config.yaml`:

```yaml
model:
  path: "./models/mistral-7b-instruct-v0.2.Q4_K_M.gguf"
```

---

## 9. التداول الآلي

### من لوحة التحكم
- **تفعيل التداول الآلي** → يشغّل البوت في وضع Demo
- **تعطيل التداول الآلي** → يوقف البوت
- زر **Live ⚠️** في تبويب التداول → تداول حقيقي (يتطلب تأكيد)

### آلية العمل
1. كل `check_interval` ثانية (افتراضي 3600)
2. جلب بيانات السوق + المؤشرات
3. بناء Prompt وإرساله للنموذج
4. إذا كانت الإشارة BUY/SELL وتجاوزت فلاتر المخاطر → تنفيذ

---

## 10. الاختبار الخلفي (Backtest)

```powershell
python main.py --mode backtest
```

أو من لوحة التحكم → تبويب Backtest → **تشغيل Backtest**

النتائج تُحفظ في:
- `data/backtest_results/backtest_YYYYMMDD_HHMMSS.json`
- `data/backtest_results/trades_YYYYMMDD_HHMMSS.json`
- `data/backtest_results/report_YYYYMMDD_HHMMSS.html`

من لوحة التحكم يمكن تشغيل **Walk-Forward** وفتح **تقرير HTML** لكل نتيجة.

---

## 11. الاختبارات

```powershell
pytest tests/
```

تغطي: المؤشرات، الـ Prompt، تحليل الإشارة، إدارة المخاطر.

---

## 12. تحذيرات مهمة

- هذا المشروع **تعليمي وبحثي** — لا يضمن الربح
- اختبر على **حساب Demo** لمدة كافية قبل Live
- كلمة مرور MT5 تُخزّن في `config.yaml` — احمِ الملف
- لوحة التحكم بدون مصادقة — لا تعرّضها للإنترنت العام

---

## 13. الأخطاء الشائعة

| المشكلة | الحل |
|---------|------|
| `No module named 'click'` | `pip install -r requirements.txt` |
| فشل MT5 | تأكد أن المنصة مفتوحة والبيانات صحيحة |
| Model غير موجود | حمّل ملف GGUF إلى `models/` |
| البوت لا يعمل | تحقق من حالة النظام + السجلات |

---

## 14. خارطة التطوير المستقبلية

- تحليل الأخبار الاقتصادية
- Multi-timeframe
- إدارة محفظة متعددة الرموز
- Telegram Bot
- Fine-tuning مخصص للذهب

---

*آخر تحديث: يونيو 2026*
