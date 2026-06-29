# منظومة التداول الذكي المتكاملة — XAUUSD + MT5 + LLM + ML + ATIE

<div align="center">

![Python](https://img.shields.io/badge/Python-3.11%2B-blue?style=for-the-badge&logo=python)
![MT5](https://img.shields.io/badge/MetaTrader5-Compatible-green?style=for-the-badge)
![LLM](https://img.shields.io/badge/GGUF-LLM%20Local-purple?style=for-the-badge)
![ML](https://img.shields.io/badge/ML%2BRL-Ensemble-orange?style=for-the-badge)
![Vision](https://img.shields.io/badge/Chart%20Vision-OpenCV%2BCNN-red?style=for-the-badge)

**منصة تداول احترافية متعددة المحركات تجمع بين نماذج اللغة الكبيرة (GGUF)، الذكاء الكمي (ATIE)، التعلم الآلي، التعلم المعزز، الرؤية الحاسوبية للشارت، وتحليل الأخبار — كلها محلياً على جهازك**

[المتطلبات](#-متطلبات-التشغيل) • [التثبيت](#-التثبيت) • [إعداد MT5](#-إعداد-metatrader-5) • [الاستخدام](#-الاستخدام) • [البنية المعمارية](#-البنية-المعمارية) • [مسار التحليل](#-هيكلية-مسار-التحليل-والمراحل-الحية) • [ZCTE](#-zcte--محرك-القرار-بدون-تعارض)

</div>

---

## ⚠️ تحذيرات مهمة

> **🔴 مخاطر مالية:** هذا النظام للأغراض التعليمية والبحثية. التداول في أسواق الفوركس والذهب ينطوي على مخاطر عالية جداً. لا يوجد نظام ذكاء اصطناعي يضمن الربح. **لا تستثمر أموالاً لا تستطيع تحمل خسارتها.**

> **🟡 إلزامية الاختبار:** Backtesting → Demo لمدة 30 يوماً على الأقل → Live بمبلغ صغير قبل أي تداول حقيقي.

> **🟠 ليس نصيحة مالية:** هذا البرنامج أداة تقنية وليس توصية استثمارية.

---

## 📋 جدول المحتويات

1. [نظرة عامة](#-نظرة-عامة)
2. [الفكرة الجوهرية](#-الفكرة-الجوهرية)
3. [البنية المعمارية](#-البنية-المعمارية)
4. [هيكل المشروع](#-هيكل-المشروع)
5. [متطلبات التشغيل](#-متطلبات-التشغيل)
6. [التثبيت](#-التثبيت)
7. [إعداد MetaTrader 5](#-إعداد-metatrader-5)
8. [الاستخدام](#-الاستخدام)
9. [شرح الوحدات بالتفصيل](#-شرح-الوحدات-بالتفصيل)
10. [مسار اتخاذ القرار](#-مسار-اتخاذ-القرار)
11. [هيكلية مسار التحليل والمراحل الحية](#-هيكلية-مسار-التحليل-والمراحل-الحية)
12. [ملف الإعدادات config.yaml](#-ملف-الإعدادات-configyaml)
13. [لوحة التحكم Dashboard](#-لوحة-التحكم-dashboard)
14. [واجهة API](#-واجهة-api)
15. [ملفات البيانات](#-ملفات-البيانات)
16. [الاختبارات](#-الاختبارات)
17. [الأخطاء الشائعة](#-الأخطاء-الشائعة)
18. [خارطة الطريق](#-خارطة-الطريق)
19. [ZCTE — محرك القرار بدون تعارض](#-zcte--محرك-القرار-بدون-تعارض)
20. [المساهمة والترخيص](#-المساهمة-والترخيص)

---

## 🎯 نظرة عامة

### ما هو هذا المشروع؟

منظومة تداول آلية متكاملة لسوق الذهب (XAUUSD) عبر **MetaTrader 5**، تجمع **سبعة محركات تحليل مستقلة** ثم تدمج إشاراتها في قرار موحد قابل للتفسير:

| المحرك | الوحدة | الوظيفة |
|--------|--------|---------|
| **LLM** | `trading_llm.py` | نموذج GGUF محلي يحلل السوق بلغة طبيعية |
| **ATIE** | `advanced_trading_intelligence.py` | محرك ذكاء كمي متعدد الطبقات (بدون LLM) |
| **ML** | `ml_predictor.py` | Random Forest + Gradient Boosting + LSTM/CNN/Transformer |
| **RL** | `ml_rl_agent.py` | تعلم معزز (Q-Learning / PPO / SAC) |
| **Vision** | `chart_vision_engine.py` | تحليل بصري للشارت (OpenCV + CNN اختياري) |
| **Quant** | `quant_analysis.py` | إحصاء متقدم، Monte Carlo، VaR، Hurst |
| **News** | `news_analyzer.py` | تحليل أخبار اقتصادية وسياسية تؤثر على الذهب |

### المميزات الرئيسية

- **يعمل محلياً بالكامل** — لا cloud، لا API keys للـ LLM
- **قابل للتفسير** — شجرة قرار عربية، أسباب مكتوبة، شفافية كاملة
- **تعلم ذاتي** — يتعلم من الصفقات المغلقة والتنبؤات السابقة
- **لوحة تحكم عربية RTL** — مراقبة حية، تحليل، تداول، backtest
- **إدارة مخاطر صارمة** — حجم صفقة، خسارة يومية، trailing stop، breakeven
- **Backtesting متعدد** — LLM، ATIE، ML، Vision بشكل مستقل
- **أمان** — مصادقة لوحة التحكم، keyring لكلمة مرور MT5

---

## 💡 الفكرة الجوهرية

```
                    ┌─────────────────────────────────────────┐
                    │           MetaTrader 5 (MT5)            │
                    │     بيانات OHLCV + تنفيذ الأوامر         │
                    └──────────────┬──────────────────────────┘
                                   │
          ┌────────────────────────┼────────────────────────┐
          ▼                        ▼                        ▼
   ┌─────────────┐         ┌─────────────┐         ┌─────────────┐
   │  مؤشرات     │         │  أخبار RSS  │         │  DXY / GC   │
   │  فنية       │         │  + تقويم    │         │  بيانات     │
   │ indicators  │         │  اقتصادي    │         │  خارجية     │
   └──────┬──────┘         └──────┬──────┘         └──────┬──────┘
          │                       │                       │
          └───────────────────────┼───────────────────────┘
                                  ▼
                    ┌─────────────────────────────┐
                    │   7 محركات تحليل مستقلة    │
                    │ LLM │ ATIE │ ML │ RL │    │
                    │ Vision │ Quant │ News      │
                    └──────────────┬──────────────┘
                                   ▼
                    ┌─────────────────────────────┐
                    │      decision_engine.py      │
                    │  دمج احتمالي + استقرار +    │
                    │  جودة السوق + معايرة        │
                    └──────────────┬──────────────┘
                                   ▼
                    ┌─────────────────────────────┐
                    │      risk_manager.py         │
                    │  فلترة + حجم صفقة + SL/TP   │
                    └──────────────┬──────────────┘
                                   ▼
                    ┌─────────────────────────────┐
                    │       executor.py            │
                    │   تنفيذ على MT5 (BUY/SELL)  │
                    └─────────────────────────────┘
```

**الفرق عن أنظمة ML التقليدية:** بدلاً من نموذج واحد، يُدمج النظام آراء متعددة بأوزان قابلة للضبط، مع طبقة استقرار تمنع تقلب الإشارة، وطبقة شفافية تشرح كل قرار.

---

## 🏗️ البنية المعمارية

### طبقات النظام

```
┌──────────────────────────────────────────────────────────────────┐
│                        طبقة العرض (Presentation)                  │
│  web_app.py │ dashboard.html │ dashboard.js │ projection_history  │
└────────────────────────────┬─────────────────────────────────────┘
                             │
┌────────────────────────────▼─────────────────────────────────────┐
│                     طبقة التنسيق (Orchestration)                   │
│  main.py │ analysis_pipeline.py │ analyze_runner.py │ trading_bot│
└────────────────────────────┬─────────────────────────────────────┘
                             │
┌────────────────────────────▼─────────────────────────────────────┐
│                      طبقة القرار (Decision)                       │
│  decision_engine │ signal_fusion │ decision_mediator │ explainable│
└────────────────────────────┬─────────────────────────────────────┘
                             │
┌────────────────────────────▼─────────────────────────────────────┐
│                    طبقة المحركات (Engines)                         │
│  trading_llm │ ATIE │ ml_predictor │ chart_vision │ quant │ news  │
└────────────────────────────┬─────────────────────────────────────┘
                             │
┌────────────────────────────▼─────────────────────────────────────┐
│                      طبقة البيانات (Data)                          │
│  data_fetcher │ indicators │ mtf_analyzer │ external_data │ feed_cache│
└────────────────────────────┬─────────────────────────────────────┘
                             │
┌────────────────────────────▼─────────────────────────────────────┐
│                    طبقة التنفيذ والمخاطر                           │
│  executor │ risk_manager │ notifier │ trade_memory                 │
└────────────────────────────┬─────────────────────────────────────┘
                             │
┌────────────────────────────▼─────────────────────────────────────┐
│                    طبقة التعلم (Learning)                          │
│  adaptive_knowledge │ learning_bridge │ projection_tracker │ self_learning│
└──────────────────────────────────────────────────────────────────┘
```

### أوضاع التشغيل (main.py)

| الوضع | الأمر | الوصف |
|-------|-------|-------|
| `analyze` | `python main.py -m analyze` | تحليل مرة واحدة (CLI) — نفس منطق لوحة التحكم |
| `dashboard` | `python main.py -m dashboard` | لوحة التحكم الويب (الموصى به) |
| `backtest` | `python main.py -m backtest` | اختبار خلفي للـ LLM |
| `demo` | `python main.py -m demo` | تداول تجريبي (dry run) |
| `live` | `python main.py -m live` | تداول حقيقي (يتطلب تأكيد) |
| `train-ml` | `python main.py -m train-ml` | تدريب نماذج ML + RL |
| `train-vision-cnn` | `python main.py -m train-vision-cnn` | تدريب CNN لرؤية الشارت |

---

## 📁 هيكل المشروع

```
TR/
│
├── main.py                      # نقطة الدخول — CLI بـ 7 أوضاع
├── config.yaml                  # الإعدادات (انسخ من config.yaml.example)
├── config.yaml.example          # قالب الإعدادات الكامل
├── requirements.txt               # المتطلبات
├── install.ps1                  # مساعد تثبيت Windows
│
├── src/                         # الكود المصدري (~120 ملف)
│   │
│   ├── ── البيانات والمؤشرات ──
│   ├── data_fetcher.py          # اتصال MT5 وجلب OHLCV
│   ├── indicators.py            # مؤشرات فنية (EMA, RSI, MACD, BB, ATR...)
│   ├── mtf_analyzer.py          # تحليل إطارات زمنية متعددة
│   ├── external_data.py         # DXY وعقود GC من Yahoo/MT5
│   ├── feed_cache.py            # تخزين مؤقت على القرص
│   ├── market_snapshot.py       # لقطة سوق موحدة للتحليل
│   │
│   ├── ── محرك LLM ──
│   ├── trading_llm.py           # تشغيل GGUF + تحليل الإشارة
│   ├── prompt_builder.py        # بناء prompts عربية/إنجليزية
│   ├── ensemble_engine.py       # تجميع عدة نماذج LLM
│   │
│   ├── ── محرك ATIE ──
│   ├── advanced_trading_intelligence.py  # المحرك الرئيسي (24 قسم)
│   ├── atie_runner.py           # منسق ATIE (singleton + threading)
│   ├── atie_decision.py         # دمج ATIE + LLM
│   ├── atie_calibration.py      # معايرة الثقة
│   ├── atie_plugins.py          # طبقات إضافية (session gate...)
│   ├── atie_backtester.py       # backtest لـ ATIE فقط
│   ├── atie_session.py          # تحليل الجلسات
│   ├── atie_pattern_fast.py     # اكتشاف أنماط ATIE سريع (NumPy vectorized)
│   │
│   ├── ── محرك ML ──
│   ├── ml_features.py           # هندسة الميزات + triple barrier labels
│   ├── ml_trainer.py            # تدريب sklearn + deep + meta + RL
│   ├── ml_predictor.py          # استدلال ensemble
│   ├── ml_backtester.py         # backtest ML
│   ├── ml_scheduler.py          # جدولة إعادة التدريب
│   ├── ml_rl_agent.py           # تعلم معزز (Q/PPO/SAC)
│   ├── ml_deep_models.py        # LSTM, CNN, Transformer (PyTorch)
│   ├── ml_drift.py              # كشف انحراف البيانات (PSI/Z-score)
│   ├── ml_model_store.py        # champion/challenger deployment
│   ├── ml_llm_bridge.py         # حقن سياق ML في prompt الـ LLM
│   │
│   ├── ── رؤية الشارت ──
│   ├── chart_vision_engine.py   # المحرك الرئيسي للرؤية
│   ├── chart_vision_cv.py       # تحليل هندسي OpenCV
│   ├── chart_vision_mtf.py      # محاذاة MTF بصرية
│   ├── chart_renderer.py        # رسم شارت للـ CNN
│   ├── vision_cnn.py            # نموذج CNN
│   ├── vision_cnn_trainer.py    # تدريب CNN
│   ├── vision_backtester.py     # backtest الرؤية
│   ├── vision_calibration.py    # معايرة الثقة البصرية
│   ├── vision_feedback.py       # تطبيق توصيات backtest
│   │
│   ├── ── القرار والدمج ──
│   ├── decision_engine.py       # دمج احتمالي + MQS + استقرار
│   ├── decision/                # ZCTE — Zero-Conflict Trading Engine
│   │   ├── orchestrator.py      # نقطة دخول ZCTE
│   │   ├── meta_decision_layer.py
│   │   ├── reliability_engine.py
│   │   └── adapters/            # محولات المحركات السبعة
│   ├── signal_fusion.py         # غلاف دمج الإشارات
│   ├── decision_mediator.py     # وسيط الأوزان المركبة
│   ├── explainable_decision.py  # شجرة قرار عربية
│   ├── confidence_calibration.py # معايرة الثقة من السجل
│   ├── dynamic_levels.py        # SL/TP ديناميكية
│   │
│   ├── ── التحليل والتنسيق ──
│   ├── analysis_pipeline.py     # مسار التحليل الخلفي (للـ dashboard)
│   ├── analyze_runner.py        # تحليل متزامن (CLI)
│   ├── trading_bot.py           # حلقة تداول آلية مستمرة
│   ├── quant_analysis.py        # تحليل كمي (Monte Carlo, VaR...)
│   ├── market_intelligence.py   # تفسير المؤشرات بلغة عربية
│   ├── anomaly_detector.py      # كشف شذوذ السوق
│   │
│   ├── ── الأخبار والتقويم ──
│   ├── news_fetcher.py          # جمع RSS من مصادر متعددة
│   ├── news_analyzer.py         # تحليل أخبار بـ LLM
│   ├── news_knowledge.py        # قاعدة معرفة الأخبار
│   ├── economic_calendar.py     # تقويم ForexFactory
│   │
│   ├── ── التعلم والذاكرة ──
│   ├── adaptive_knowledge.py    # معرفة تكيفية ATIE
│   ├── learning_bridge.py       # جسر التعلم الموحد
│   ├── self_learning.py         # مراجعة دورية للتنبؤات
│   ├── trade_memory.py          # ذاكرة الصفقات (SQLite)
│   ├── projection_tracker.py    # تتبع دقة التوقعات
│   ├── price_projection.py      # إسقاط 3 شموع مستقبلية
│   │
│   ├── ── التنفيذ والمخاطر ──
│   ├── executor.py              # تنفيذ أوامر MT5
│   ├── risk_manager.py          # إدارة مخاطر شاملة
│   ├── backtester.py            # backtest LLM
│   ├── notifier.py              # Telegram + Email + صوت
│   │
│   ├── ── الويب والأمان ──
│   ├── web_app.py               # Flask dashboard + ~100 API
│   ├── dashboard_auth.py        # مصادقة الجلسات
│   ├── credentials.py           # keyring لكلمة مرور MT5
│   │
│   └── ── أدوات مساعدة ──
│       ├── ops_log.py           # سجل العمليات
│       ├── json_utils.py        # أدوات JSON آمنة
│       ├── parallel_utils.py    # تنفيذ متوازي
│       └── io_encoding.py       # UTF-8 على Windows
│
├── templates/                   # قوالب HTML
│   ├── dashboard.html           # لوحة التحكم الرئيسية (~1600 سطر)
│   ├── login.html               # صفحة تسجيل الدخول
│   └── projection_history.html  # سجل التوقعات
│
├── static/
│   ├── css/dashboard.css        # ثيم داكن glass-morphism RTL
│   └── js/
│       ├── dashboard.js         # منطق التطبيق (~7000 سطر)
│       └── projection_history.js
│
├── tests/                       # 31 ملف اختبار
├── data/                        # بيانات وقت التشغيل
├── models/                      # نماذج GGUF (غير مضمنة)
├── logs/                        # سجلات التشغيل
└── backups/                     # نسخ احتياطية تلقائية
```

---

## 💻 متطلبات التشغيل

### الجهاز

| المكون | الحد الأدنى | الموصى به |
|--------|-------------|-----------|
| **CPU** | 4 أنوية | 8+ (i7 / Ryzen 7) |
| **RAM** | 16 GB | 32 GB |
| **Storage** | 50 GB SSD | 100 GB NVMe |
| **GPU** | اختياري | NVIDIA 8GB+ VRAM |
| **OS** | Windows 10/11 64-bit | Windows 11 |
| **Internet** | للإعداد والأخبار | MT5 + Yahoo للبيانات الخارجية |

### البرمجيات

```
Python 3.11 أو 3.12 (موصى به)
MetaTrader 5 Build 3815+
CUDA Toolkit 11.8+ (اختياري — GPU)
Git 2.40+
```

> **لماذا Windows؟** MetaTrader 5 يعمل أصلاً على Windows. Linux/Mac ممكن عبر Wine لكن غير موصى به للتداول الحي.

---

## 🚀 التثبيت

### 1. استنساخ المشروع

```bash
git clone <repo-url> TR
cd TR
```

### 2. بيئة افتراضية

```bash
python -m venv venv
venv\Scripts\activate        # Windows
# source venv/bin/activate   # Linux/Mac
```

### 3. تثبيت المتطلبات

```bash
# Windows — إذا فشل llama-cpp-python بسبب مسار طويل:
.\install.ps1

# أو يدوياً:
pip install llama-cpp-python --no-cache-dir
pip install -r requirements.txt

# GPU (NVIDIA CUDA):
$env:CMAKE_ARGS="-DLLAMA_CUBLAS=on"
pip install llama-cpp-python --force-reinstall --no-cache-dir
```

### 4. PyTorch (اختياري — للـ ML العميق و CNN)

```bash
pip install torch
```

### 5. تحميل نموذج GGUF

```bash
mkdir models
# حمّل من HuggingFace — مثال Mistral 7B Q4_K_M (~4GB):
pip install huggingface-hub
python -c "
from huggingface_hub import hf_hub_download
hf_hub_download(
    repo_id='TheBloke/Mistral-7B-Instruct-v0.2-GGUF',
    filename='mistral-7b-instruct-v0.2.Q4_K_M.gguf',
    local_dir='./models'
)
"
```

### 6. الإعدادات

```bash
copy config.yaml.example config.yaml
# عدّل config.yaml — خاصة model.path و mt5.server
```

### 7. التحقق

```bash
python -c "import MetaTrader5 as mt5; print('MT5:', mt5.__version__)"
pytest tests/ -q --tb=no
```

---

## 🔌 إعداد MetaTrader 5

1. افتح **MetaTrader 5** وسجّل الدخول إلى حسابك (Demo أو Live).
2. من لوحة التحكم → أيقونة **MT5** → أدخل:
   - رقم الحساب
   - اسم السيرفر
   - كلمة المرور
3. اضغط **Test** ثم **حفظ**.
4. اضغط **اتصال MT5**.

أو عدّل `config.yaml` مباشرة:

```yaml
mt5:
  login: 12345678
  password: "your_password"
  server: "Broker-Demo"
  magic_number: 98765
```

> كلمة مرور MT5 يمكن تخزينها عبر **keyring** (`security.use_keyring: true`) بدلاً من كتابتها صراحة في الملف.

---

## 🎮 الاستخدام

### البدء السريع (الموصى به)

```bash
# 1. شغّل MT5 وسجّل دخولك
# 2. شغّل لوحة التحكم
python main.py --mode dashboard

# افتح المتصفح: http://127.0.0.1:8080
# سجّل دخول (كلمة المرور تُنشأ تلقائياً عند أول تشغيل)
# اضغط «اتصال MT5» ثم «تحليل فوري»
```

### أوامر CLI

```bash
# تحليل مرة واحدة (بدون واجهة)
python main.py -m analyze

# اختبار خلفي LLM
python main.py -m backtest --bars 5000 --capital 1000

# تداول تجريبي (لا يرسل أوامر حقيقية)
python main.py -m demo

# تداول حقيقي (يتطلب تأكيد)
python main.py -m live

# تدريب ML + RL
python main.py -m train-ml --bars 5000

# تدريب CNN للرؤية البصرية
python main.py -m train-vision-cnn

# خيارات إضافية
python main.py -m analyze -s XAUUSD --gpu-layers 20
python main.py -m backtest --risk 0.5 --model ./models/other.gguf
python main.py -m dashboard --port 9090 --host 0.0.0.0
```

### مراحل التشغيل الآمن

```
المرحلة 1: Backtesting (أسبوع 1-2)
  ├── LLM backtest: python main.py -m backtest
  ├── ATIE backtest: من لوحة التحكم → تبويب Backtests
  ├── ML backtest: من لوحة التحكم → تبويب ML Engine
  └── معايير القبول: Win Rate > 50%, Drawdown < 20%

المرحلة 2: Demo (شهر)
  ├── python main.py -m demo
  ├── راقب 30 يوماً كاملة
  └── سجّل كل صفقة في تبويب Memory

المرحلة 3: Live micro (شهر)
  ├── $100-$500 فقط
  ├── risk_percent: 0.5%
  └── راقب أسبوعياً

المرحلة 4: Scale Up
  └── زيادة تدريجية فقط عند ربح متواصل
```

---

## 📖 شرح الوحدات بالتفصيل

### 1. طبقة البيانات

#### `data_fetcher.py` — استخراج بيانات MT5

الاتصال بـ MetaTrader 5 وجلب بيانات OHLCV. Thread-safe عبر `_mt5_api_lock`.

```python
initialize_mt5(login, password, server)  # الاتصال
df = fetch_historical_data("XAUUSD", "H1", bars=5000)  # جلب الشموع
tick = fetch_live_tick("XAUUSD")          # السعر الحي
validate_data_quality(df, min_bars=50)    # فحص الجودة
shutdown_mt5()                            # إغلاق الاتصال
```

**الإطارات الزمنية:** M1, M5, M15, M30, H1, H4, D1, W1

**أعمدة DataFrame:** `time` (index), `open`, `high`, `low`, `close`, `tick_volume`, `spread`, `real_volume`

#### `indicators.py` — المؤشرات الفنية

```python
df = add_technical_indicators(df)       # EMA 9/21/50, SMA 200, RSI, MACD, BB, ATR, Stoch, ADX, CCI, MFI, OBV
df = enrich_advanced_indicators(df)     # VWAP, Ichimoku
condition = get_market_condition(df)    # trending_up/down, ranging, volatile
session = get_market_session()          # london, new_york, asia, overlap
```

**المؤشرات المحسوبة:**

| المؤشر | العمود | الاستخدام |
|--------|--------|-----------|
| EMA 9/21/50 | `EMA_9`, `EMA_21`, `EMA_50` | اتجاه قصير/متوسط/طويل |
| SMA 200 | `SMA_200` | خط الاتجاه الكبير |
| RSI 14 | `RSI` | زخم (>70 ذروة شراء، <30 ذروة بيع) |
| MACD | `MACD`, `MACD_Signal`, `MACD_Hist` | زخم واتجاه |
| Bollinger | `BB_Upper`, `BB_Lower`, `BB_Width`, `BB_Pos` | تذبذب وموقع السعر |
| ATR 14 | `ATR` | تذبذب — أساس SL/TP وحجم الصفقة |
| Stochastic | `Stoch_K`, `Stoch_D` | ذروة شراء/بيع |
| ADX | `ADX` | قوة الاتجاه |
| Price Action | `Body_Size`, `Upper_Shadow`, `Lower_Shadow` | شكل الشمعة |

#### `mtf_analyzer.py` — تحليل إطارات متعددة

```python
mtf = MTFAnalyzer("XAUUSD").analyze_all_timeframes(bars=200)
# الناتج: { timeframes: {H4: {...}, H1: {...}, M15: {...}, M5: {...}},
#           confluence_score: 75, recommended_action: "BUY" }
```

يحلل H4, H1, M15, M5 بالتوازي ويحسب نسبة التوافق (confluence).

#### `external_data.py` — بيانات خارجية

- **DXY** (مؤشر الدولار): من MT5 أو Yahoo `DX-Y.NYB`
- **GC Spread** (عقود الذهب الآجلة vs السبوت): من Yahoo `GC=F`
- تُحقن في ميزات ML وprompt الـ LLM

---

### 2. محرك LLM

#### `trading_llm.py` — تشغيل نموذج GGUF

```python
llm = TradingLLM(
    model_path="./models/mistral-7b-instruct-v0.2.Q4_K_M.gguf",
    n_gpu_layers=0,      # 0=CPU, 20-35=جزئي GPU, -1=كل GPU
    n_ctx=4096,
    temperature=0.1,     # منخفض = قرارات حتمية
    max_tokens=300,
)
signal = llm.analyze_market(prompt, entry_price=2345.20)
```

**الناتج:**
```python
{
    "signal": "BUY",           # BUY / SELL / HOLD
    "confidence": 8,           # 1-10
    "stop_loss": 2330.50,
    "take_profit_1": 2380.00,
    "take_profit_2": 2395.00,
    "take_profit_3": 2410.00,
    "risk_reward": 2.3,
    "reason": "RSI محايد + MACD صاعد + توافق H4",
    "inference_ms": 12500,
}
```

**`EnhancedSignalParser`:** يحلل JSON أو نص حر، يتحقق من صحة SL/TP ونسبة RR.

#### `prompt_builder.py` — بناء الـ Prompts

يحوّل البيانات الرقمية إلى نص منظم يفهمه النموذج:

```
┌─────────────────────────────────────────┐
│  System Instructions                     │
│  "أنت محلل تداول خبير في الذهب..."      │
├─────────────────────────────────────────┤
│  Market Structure (MTF trends, S/R, Fib) │
├─────────────────────────────────────────┤
│  Trade Memory (أداء سابق + دروس)        │
├─────────────────────────────────────────┤
│  Economic Calendar (أحداث قادمة)        │
├─────────────────────────────────────────┤
│  ML Engine Context (تصويت النماذج)       │
├─────────────────────────────────────────┤
│  Current Candle Indicators               │
├─────────────────────────────────────────┤
│  Output: JSON schema صارم               │
└─────────────────────────────────────────┘
```

---

### 3. محرك ATIE (Advanced Trading Intelligence Engine)

#### `advanced_trading_intelligence.py`

محرك تحليل كمي **بدون LLM** — 6 طبقات تحليل تعمل بالتوازي:

| الطبقة | الوظيفة | القسم في التقرير |
|--------|---------|------------------|
| **Candlestick** | أنماط الشموع، engulfing، pin bar | `3_candle_intelligence` |
| **Statistical** | Z-score، انحراف، توزيع العوائد | `4_statistical_analysis` |
| **Behavioral** | سلوك المتداولين، فخاخ سيولة | `5_behavioral_analysis` |
| **Structural** | BOS, CHoCH, FVG, Order Blocks | `2_market_structure` |
| **MTF** | محاذاة الإطارات الزمنية | `19_mtf_detail` |
| **Patterns** | أنماط كلاسيكية + مكتشفة بالذكاء | `6_pattern_recognition` |

**مسار القرار:**
```
_run_layers_parallel (6 خيوط)
  → score_layers → dedupe → composite_score → score_to_signal
  → calibrate_confidence → compute_expected_value → kelly_fraction
  → run_plugins → record_prediction
```

**طبقة الأنماط (`atie_pattern_fast.py`):**
- وضع سريع (`fast_mode: true`): مسح متجهّي على نافذة تاريخية محدودة بدل حلقات `iloc`.
- بحث الأنماط المشابهة مرة واحدة في `_analyze_patterns` ثم إعادة استخدامها في `_build_knowledge_context`.
- MTF يُحمَّل داخل خيط طبقة MTF عند `defer_mtf: true` (انظر أدناه).

**تقرير ATIE (24 قسم):** من `1_executive_summary` إلى `24_position_sizing`، يتضمن SL/TP، حجم الصفقة، EV، ومعايرة.

#### `atie_runner.py` — منسق ATIE

- Singleton thread-safe
- `analyze_sync()` — تحليل متزامن
- `analyze_async()` — تحليل في خيط خلفي
- `schedule_knowledge_update()` — حفظ التعلم في الخلفية
- `check_atie_trading_allowed()` — إيقاف التداول عند أداء ضعيف

---

### 4. محرك ML

#### `ml_features.py` — هندسة الميزات

~40 ميزة أساسية + 3 خارجية (DXY, Gold-DXY Corr, GC Spread):

```python
df = apply_ml_feature_pipeline(df, config, dxy_series, gc_spread)
X, y, features, labeled_df = prepare_training_dataset(df, config)
# labeling_mode: triple_barrier (ATR-based SL/TP barriers)
```

#### `ml_trainer.py` — التدريب

```python
trainer = MLTrainer(config)
result = trainer.train_all(df)
# يدرب: Random Forest, Gradient Boosting, LSTM, CNN, Transformer
# + Meta-Model + RL Agent
# + Walk-Forward Validation
# + Deploy Gate (Sharpe, Profit Factor, Win Rate)
# + Champion/Challenger promotion
```

**دورة التدريب:**
```
بيانات → features → labels → train (staging)
→ SHAP explain → drift baseline → backtest
→ deploy gate → promote to production → reload predictor
```

#### `ml_predictor.py` — الاستدلال

```python
engine = MLPredictorEngine.get(config)
result = engine.predict(row, df)
# { signal: "BUY", confidence: 0.72, method: "ensemble",
#   votes: {random_forest: BUY, lstm: BUY, rl: HOLD}, models_count: 5 }
```

**أنماط التجميع:** `majority_vote` أو `weighted` — مع فلتر Meta-Model.

#### `ml_rl_agent.py` — التعلم المعزز

- **Tabular Q-Learning:** جدول Q مع حالات مجزأة
- **PPO/SAC (PyTorch):** شبكات عصبية للسياسة
- يُدرب داخل `MLTrainer` ويُصوّت في `MLPredictorEngine`

---

### 5. محرك رؤية الشارت (Chart Vision)

#### `chart_vision_engine.py`

يحلل الشارت **بصرياً** (بدون LLM) ويمكنه **تجاوز** إجماع المحركات الأخرى:

```python
engine = ChartVisionEngine.get(config)
result = engine.analyze(df, row, symbol="XAUUSD", timeframe="M5")
# { signal: "SELL", confidence: 0.78, mode: "contrarian_override",
#   trend: "bearish", patterns: ["double_top"], regime: "trending" }
```

**أنماط القرار:**
- `visual` — إشارة بصرية عادية
- `override` — تجاوز الإجماع
- `contrarian_override` — قرار معاكس للحشد
- `anomaly_blocked` — محظور بسبب شذوذ
- `hold` — لا إشارة كافية

**التحليل البصري (`chart_vision_cv.py`):**
- `detect_trend_geometry()` — انحدار خطي + R²
- `detect_support_resistance_visual()` — تجميع القمم/القيعان
- `detect_chart_patterns_visual()` — double top/bottom, breakouts
- `classify_regime()` — trending / ranging / breakout_setup
- `synthesize_visual_signal()` — تصويت مرجح

**MTF بصري (`chart_vision_mtf.py`):** محاذاة M15, H1, H4, D1, W1

**CNN اختياري:** تدريب على صور شارت → `chart_cnn.pt`

**المعايرة:** `vision_backtester.py` → `vision_calibration.py` → تعديل الثقة الحية

---

### 6. التحليل الكمي

#### `quant_analysis.py`

```python
qa = QuantAnalysisEngine(mc_paths=2000, horizon_bars=12)
report = qa.analyze(df, signal, atie_report, knowledge)
```

**الأقسام:** توزيع العوائد، VaR/CVaR، Hurst exponent، Monte Carlo P(TP before SL)، Kelly criterion، Bayesian update، signal quality score (0-100).

---

### 7. ذكاء الأخبار

#### `news_fetcher.py`
يجمع RSS من BBC, Investing.com, GoldSeek, CNBC, MarketWatch — مع تصنيف وتسجيل صلة بالذهب.

#### `news_analyzer.py`
`NewsAnalysisJob` — تحليل دوري (كل 10 دقائق) بـ LLM:
```
{ direction: "UP", confidence: 7, summary: "...", key_factors: [...],
  news_impacts: [...], knowledge_updates: [...] }
```

#### `news_knowledge.py`
قاعدة معرفة ديناميكية (`data/news_knowledge.json`):
- قواعد مكتسبة، ارتباطات أخبار-ذهب، تنبؤات مع تحقق لاحق

#### `economic_calendar.py`
أحداث عالية التأثير من ForexFactory — مع تحذير أحداث USD خلال 60 دقيقة.

---

### 8. طبقة القرار

#### `decision_engine.py` — القلب النابض

```python
signal, meta = finalize_decision(
    llm_signal, atie_report, ml_result, vision_result,
    quant_report, rl_result, anomaly_result, config, ...
)
```

**المراحل:**
1. **جمع الأصوات** — تحويل كل محرك لتوزيع احتمالي
2. **الدمج الاحتمالي** — أوزان مرجحة (atie: 0.30, llm: 0.25, ml: 0.20...)
3. **فلتر الاستقرار** — منع تقلب الاتجاه بدون Δp كافٍ
4. **جودة السوق (MQS)** — 0-100 من السبريد والتذبذب والشذوذ
5. **حل النزاعات** — LLM يقول BUY و ATIE يقول SELL → قرار احتمالي
6. **معايرة الثقة** — تعديل بناءً على win rate التاريخي
7. **SL/TP ديناميكية** — `dynamic_levels.py`
8. **شجرة قرار** — `explainable_decision.py`
9. **تحذيرات ما قبل التداول** — أحداث اقتصادية، شذوذ، سبريد عالٍ

#### `signal_fusion.py` + `decision_mediator.py`

غلاف رفيع يفوض لـ `mediate_decision()` مع معايرة ATIE وتعديلات Vision.

---

### 9. إدارة المخاطر

#### `risk_manager.py`

```python
risk_mgr = build_risk_manager_from_config(config)

# فحوصات ما قبل التداول:
risk_mgr.can_trade(signal, account, positions, mtf_data, calendar)
# ├── validate_signal() — HOLD/confidence/RR
# ├── check_daily_loss() — خسارة يومية
# ├── check_drawdown() — أقصى تراجع
# ├── check_mtf_filter() — توافق MTF
# ├── check_news_filter() — أحداث اقتصادية
# ├── check_atie_performance() — kill switch
# └── check_spread() — سبريد عالٍ

# حسابات:
sl, tp = risk_mgr.calculate_sl_tp(signal, atr, entry_price)
lots = risk_mgr.calculate_position_size(balance, risk_pct, sl_distance)

# إدارة الصفقة المفتوحة:
risk_mgr.trailing_stop(position, atr)
risk_mgr.partial_close_action(position, stage)
```

**معادلة حجم الصفقة:**
```
المبلغ المعرض = رأس المال × نسبة المخاطرة%
نقاط SL = |سعر الدخول - SL| / حجم النقطة
حجم الصفقة = المبلغ المعرض / (نقاط SL × قيمة النقطة)
```

---

### 10. التنفيذ

#### `executor.py`

```python
executor = MT5TradeExecutor(
    symbol="XAUUSD",
    magic_number=98765,
    risk_manager=risk_mgr,
    dry_run=True,  # True = لا يرسل أوامر حقيقية
)

executor.execute_signal(signal, risk_percent=0.5, atr=12.5)
executor.manage_open_positions(atr)  # trailing, breakeven, partial close
executor.sync_closed_trades()        # تعلم من الصفقات المغلقة
```

**آلية الإرسال:** `order_check` → `order_send` مع إعادة محاولة (IOC/FOK/RETURN).

---

### 11. التعلم الذاتي

#### `adaptive_knowledge.py`
قاعدة معرفة تكيفية (`data/adaptive_knowledge.json`):
- أنماط مكتشفة (بحث بالتشابه الجيبي)
- أوزان طبقات ATIE (تتعدل مع كل صفقة)
- تنبؤات + تحقق + Brier score
- Concept drift detection

#### `trade_memory.py`
ذاكرة SQLite (`data/trade_memory.db`):
- سجل كل صفقة (مفتوحة/مغلقة)
- إحصائيات: win rate, profit factor, أفضل جلسة/ساعة
- دروس ديناميكية تُحقن في prompt الـ LLM

#### `learning_bridge.py`
```python
learn_from_closed_trade(trade, config)  # → KnowledgeBase + AdaptiveKnowledge
build_unified_prompt_context(row, condition, memory)  # → سياق موحد للـ LLM
```

#### `projection_tracker.py`
يتتبع دقة إسقاط 3 شموع مستقبلية ويعدّل معاملات النموذج:
- `direction_bias`, `noise_scale`, `atr_move_scale`, `volatility_scale`

#### `self_learning.py`
مراجعة دورية (كل 30 دقيقة): يقارن تنبؤات ATIE بالسعر الفعلي ويحدّث المعرفة.

---

### 12. Backtesting

| النوع | الوحدة | الوصف |
|-------|--------|-------|
| **LLM** | `backtester.py` | محاكاة bar-by-bar مع prompts |
| **ATIE** | `atie_backtester.py` | ATIE فقط بدون LLM |
| **ML** | `ml_backtester.py` | إشارات ML مع walk-forward |
| **Vision** | `vision_backtester.py` | إشارات بصرية + معايرة |

**مقاييس مشتركة:** Win Rate, Max Drawdown, Sharpe, Sortino, Calmar, Profit Factor, Expectancy

---

## 🔄 مسار اتخاذ القرار

### التحليل الكامل (Dashboard / CLI analyze)

```
1. load_market_snapshot()
   ├── fetch_historical_data() + indicators (+ MTF اختياري)
   └── tick حي + جلسة السوق + precomputed (S/R، أنماط، Fib)

2. محركات متوازية (مع تتبع مراحل حي):
   ├── ATIE: ATIERunner.analyze_sync() — 6 طبقات بالتوازي
   ├── Intel: extract → understand → prompt (تحديثات تدريجية)
   ├── LLM: يبدأ فور جاهزية الـ Prompt (لا ينتظر ATIE)
   └── مساعدة لاحقاً: ML + Vision + Quant + Anomaly + News

3. finalize_decision()
   ├── signal_fusion → decision_mediator
   ├── probabilistic fusion (أوزان مرجحة)
   ├── stability filter (منع التقلب)
   ├── MQS gate (جودة السوق)
   ├── confidence calibration
   ├── dynamic SL/TP
   └── explainable decision tree

4. عرض وتنفيذ:
   ├── signal_presenter (شرح عربي)
   ├── price_projection (3 شموع)
   └── executor (إذا auto_trade مفعّل)
```

> **للتفاصيل الكاملة عن المراحل المرئية، التوازي، وإعدادات الأداء:** راجع [هيكلية مسار التحليل والمراحل الحية](#-هيكلية-مسار-التحليل-والمراحل-الحية).

### حلقة التداول الآلي (TradingBot)

```
كل check_interval ثانية:
  ├── جلب بيانات + مؤشرات + MTF (متوازي)
  ├── ATIE.analyze_sync()
  ├── LLM.analyze_market()
  ├── fuse_signals() (أخف من finalize_decision)
  ├── manage_open_positions()
  └── execute_signal() إذا ليس HOLD
```

> **ملاحظة:** البوت يستخدم `signal_fusion` مباشرة (بدون MQS/stability/explain tree). التحليل الكامل عبر Dashboard/CLI يستخدم `finalize_decision`.

---

## 🔬 هيكلية مسار التحليل والمراحل الحية

هذا القسم يوثّق **كيف يعمل مسار التحليل** في اللوحة (Analyze / ATIE)، وكيف تُحدَّث المراحل في الواجهة، والتعديلات البرمجية لتحسين السرعة دون الإضرار بجودة النتائج.

### المكوّنات الرئيسية

| الملف | الدور |
|-------|------|
| `analysis_pipeline.py` | `AnalysisJob` — مهمة خلفية، مراحل، نبضات حية، أوضاع `full` / `atie` / `parallel` |
| `market_snapshot.py` | لقطة سوق موحّدة (بيانات + مؤشرات + precomputed) |
| `advanced_trading_intelligence.py` | محرك ATIE — 6 طبقات متوازية + دمج قرار |
| `atie_runner.py` | منسّق ATIE (singleton، قفل تحليل واحد في الوقت) |
| `atie_pattern_fast.py` | اكتشاف أنماط سريع (NumPy) |
| `analyze_runner.py` | نفس منطق التحليل للـ CLI بدون `AnalysisJob` |
| `web_app.py` | `/api/analyze/status` + `/api/analyze/stream` (SSE) |
| `static/js/dashboard.js` | عرض مسار العمل (workflow) + عدّاد زمني حي |

### أوضاع التحليل في اللوحة

| الوضع | `mode` | الوصف |
|-------|--------|-------|
| **تحليل السوق (Analyze)** | `full` | LLM + ATIE + دمج قرار كامل |
| **تحليل ATIE فقط** | `atie` | بدون استدلال LLM — أسرع للمراقبة المستمرة |
| **متوازي** | `parallel` | نفس `full` مع تتبع حالة LLM وATIE جنباً إلى جنب |

### مراحل مسار Analyze (`STAGES`)

يُعرَّف في `analysis_pipeline.py` ويُحدَّث عبر `_set_stage()`:

| ID | التسمية | ماذا يحدث |
|----|---------|-----------|
| `connect` | الاتصال بمصدر البيانات | التحقق من MT5 |
| `fetch` | جلب البيانات | شموع + تيك حي |
| `indicators` | حساب المؤشرات | RSI, MACD, EMA, BB, ATR... |
| `extract` | استخراج المعلومات | `build_extracted_info()` |
| `understand` | فهم السياق | `build_model_understanding()` |
| `intelligence` | محرك ATIE | `ATIERunner.analyze_sync()` |
| `prompt` | بناء الـ Prompt | `convert_to_text_prompt()` |
| `inference` | استدلال النموذج | `TradingLLM.analyze_market()` |
| `conclude` | استخلاص النتائج | `finalize_decision()` |
| `knowledge` | تطبيق المعرفة | دمج أنماط متعلّمة |
| `complete` | اكتمال | حفظ `last_analyze.json` |

### مراحل مسار ATIE (`ATIE_STAGES`)

| ID | التسمية | مصدر التحديث |
|----|---------|--------------|
| `connect` … `indicators` | اتصال / جلب / مؤشرات | `_run_atie()` |
| `layer_candle` … `layer_patterns` | الطبقات الست | `_atie_layer_callback()` ← `on_layer` |
| `layer_knowledge` | المعرفة التكيفية | داخل `analyze()` بعد الطبقات |
| `decision` | اتخاذ القرار | دمج الطبقات + ثقة |
| `learning` | تحديث التعلم | `schedule_knowledge_update()` |
| `complete` | اكتمال | نهاية المسار |

### مخطط التوازي (وضع Analyze الكامل)

```mermaid
flowchart TB
    subgraph snapshot [لقطة السوق]
        A[fetch + indicators] --> B[precomputed]
        A --> C{defer_mtf?}
        C -->|true| D[mtf_data فارغ]
        C -->|false| E[MTFAnalyzer 4 أطر]
    end

    subgraph parallel [تنفيذ متوازي]
        F[ATIE 6 طبقات]
        G[extract + understand + prompt]
        H[LLM inference]
    end

    snapshot --> parallel
    G -->|Prompt جاهز| H
    F --> I[as_completed — إغلاق كل مرحلة فور انتهائها]
    H --> I
    I --> J[finalize_decision]
```

**قواعد التوازي المهمة:**
1. **ATIE يبدأ فوراً** مع بيانات اللقطة (لا ينتظر LLM).
2. **LLM يبدأ فور جاهزية الـ Prompt** (لا ينتظر ATIE).
3. **`as_completed`** يُغلق مرحلة `intelligence` أو `inference` بمجرد انتهاء المحرك المعني.
4. مراحل `extract` / `understand` / `prompt` تُحدَّث **تدريجياً** داخل خيط بناء الـ Prompt.

### طبقات ATIE المتوازية

داخل `AdvancedTradingIntelligenceEngine._run_layers_parallel()`:

| الطبقة | الدالة | ملاحظات أداء |
|--------|--------|--------------|
| Candlestick | `_analyze_candlestick` | سريعة |
| Statistical | `_analyze_statistical` | `_first_passage_probs` متجهّي (NumPy) |
| Behavioral | `_analyze_behavioral` | سريعة |
| Structural | `_analyze_structural` | يستخدم `precomputed.levels` |
| MTF | `_analyze_mtf_lazy` | يجلب MTF عند الحاجة إذا `defer_mtf: true` |
| Patterns | `_analyze_patterns` + `discover_patterns_fast` | بحث مشابهة مرة واحدة |

كل طبقة تُبلّغ الواجهة عبر:
```python
on_layer(stage_id, "active", label)   # عند بدء الخيط
on_layer(stage_id, "done", detail)    # عند الاكتمال
```

### نظام تتبع المراحل في الواجهة

#### Backend (`AnalysisJob`)

| الآلية | الوظيفة |
|--------|---------|
| `_set_stage()` | مراحل Analyze — يحدّث التقدّم دائماً عبر `_refresh_stage_pointer()` |
| `_set_atie_stage(..., exclusive=False)` | طبقات ATIE متوازية — لا تُنهي الطبقات الأخرى خطأً |
| `_refresh_atie_pointer()` | مؤشر المرحلة الحالية + `atie_progress` من عدد `done` / `active` |
| `_start_heartbeat()` | `heartbeat_ts` كل ~180ms أثناء التشغيل — يحرّك SSE حتى أثناء عمل طويل |
| `get_status()` | أثناء `running` يُرجع الحالة مباشرة **بدون قراءة القرص** |

#### Frontend (`dashboard.js`)

| الآلية | الوظيفة |
|--------|---------|
| `streamAnalysis()` | SSE من `/api/analyze/stream` (تحديث ~150ms أثناء التشغيل) |
| `pollAnalysisFallback()` | polling كل 400ms عند فشل SSE |
| `formatStageDuration()` | عدّاد حي للمرحلة النشطة من `stage.ts` |
| `renderWorkflowPanel()` | شريط تقدّم + مؤشر «هنا الآن» |

#### API البث

```
GET /api/analyze/stream   → Server-Sent Events (حالة كاملة JSON)
GET /api/analyze/status   → polling يدوي
POST /api/analyze/start   → body: { "mode": "full" | "atie" }
```

### تحسينات الأداء (تعديلات 2026-06)

| المشكلة السابقة | الحل | الملفات |
|-----------------|------|---------|
| التقدّم لا يتحرك عند `done` | `_refresh_stage_pointer()` بعد كل تحديث مرحلة | `analysis_pipeline.py` |
| MTF (4 أطر) يبطئ بداية المسار | `defer_mtf: true` — MTF داخل طبقة ATIE فقط | `market_snapshot.py`, `advanced_trading_intelligence.py` |
| «استدلال النموذج» ينتظر ATIE | `as_completed` + تفعيل inference عند بدء LLM فقط | `analysis_pipeline.py` |
| طبقة الأنماط تبدو متوقفة | تتبع متوازٍ `exclusive=False` + إشعارات `layer_knowledge` / `decision` | `analysis_pipeline.py`, `advanced_trading_intelligence.py` |
| بحث أنماط مكرر | `find_similar_patterns` مرة واحدة + تمرير للسياق | `advanced_trading_intelligence.py`, `adaptive_knowledge.py` |
| حلقات إحصائية بطيئة | `vector_backtest` + `_first_passage_probs` متجهّي | `atie_pattern_fast.py`, `advanced_trading_intelligence.py` |
| قفل طويل على قاعدة المعرفة | نسخ قائمة الأنماط خارج القفل ثم البحث | `adaptive_knowledge.py` |
| SSE بطيء / قراءة ملف أثناء التشغيل | نبضات heartbeat + `get_status` بدون `_load_last_analyze` أثناء `running` | `analysis_pipeline.py`, `web_app.py` |

### إعدادات الأداء ذات الصلة

```yaml
decision_engine:
  snapshot_cache: true    # إعادة استخدام لقطة نفس الشمعة
  defer_mtf: true         # تأجيل MTF لطبقة ATIE (موصى به — أسرع بداية)

intelligence_engine:
  statistical_lookback: 350
  mtf_bars: 120           # شموع MTF عند التحميل المؤجّل (أقل = أسرع)
  patterns:
    fast_mode: true       # مسح NumPy بدل الحلقات القديمة
    backtest_lookback: 320
    horizon_bars: 2
    min_samples: 8
    similar_search_limit: 40
  knowledge:
    max_patterns: 200
```

### تدفق الحالة (`AnalysisJob.state`)

حقول مهمة للواجهة:

```python
{
    "running": bool,
    "mode": "full" | "atie" | "parallel",
    "progress": 0-100,              # مسار Analyze
    "atie_progress": 0-100,         # مسار ATIE
    "current_stage": str,
    "current_stage_label": str,
    "current_atie_stage": str,
    "stages": [...],                # قائمة مراحل مع status/duration
    "atie_stages": [...],
    "parallel_status": {"llm": "...", "atie": "..."},
    "heartbeat_ts": float,            # نبضة حية
    "atie_report": {...},
    "signal": {...},
}
```

### اختبارات ذات صلة

```bash
pytest tests/test_atie_pattern_fast.py -v
pytest tests/test_analysis_pipeline.py -v
pytest tests/test_backtest_meta.py -v
```

### استكشاف بطء متبقٍ

| العرض في اللوحة | السبب المحتمل | ملاحظة |
|-----------------|---------------|--------|
| `استدلال النموذج` 30–120 ثانية | وقت تشغيل GGUF محلياً | طبيعي حسب CPU/GPU وحجم النموذج |
| `طبقة MTF` | جلب 4 أطر من MT5 | قلّل `mtf_bars` أو عطّل `defer_mtf: false` فقط إذا تحتاج MTF في الـ Prompt مبكراً |
| `طبقة إحصائية` | `statistical_lookback` كبير | خفّض إلى 200–250 |
| لا حركة في الشريط أصلاً | SSE معطّل | تحقق من Console؛ Fallback polling يعمل كل 400ms |

---

## ⚙️ ملف الإعدادات config.yaml

انسخ `config.yaml.example` إلى `config.yaml`. الأقسام الرئيسية:

### trading — إعدادات التداول
```yaml
trading:
  symbol: XAUUSD
  timeframe: H1
  risk_percent: 0.5          # نسبة المخاطرة لكل صفقة
  min_confidence: 7          # حد أدنى للثقة (1-10)
  max_daily_loss: 3.0        # أقصى خسارة يومية %
  max_open_positions: 3
  check_interval: 3600       # ثواني بين دورات البوت
```

### model — نموذج LLM
```yaml
model:
  path: ./models/mistral-7b-instruct-v0.2.Q4_K_M.gguf
  n_gpu_layers: 0            # 0=CPU, 20+=GPU
  n_ctx: 2048
  temperature: 0.1
  max_tokens: 500
  compact_prompt: true
  use_few_shot: false
  preload_on_start: true
```

### decision_engine — دمج القرارات
```yaml
decision_engine:
  enabled: true
  buy_threshold: 0.62
  sell_threshold: 0.38
  weights:
    atie: 0.30
    llm: 0.25
    ml: 0.20
    vision: 0.15
    rl: 0.05
    quant: 0.05
  stability_enabled: true
  mqs_hold_threshold: 25
  mqs_trade_threshold: 35
  calibration_enabled: true
  dynamic_levels_enabled: true
  snapshot_cache: true       # تخزين لقطة السوق لنفس الشمعة
  defer_mtf: true            # تأجيل MTF — يُحمَّل داخل طبقة ATIE (أسرع بداية)
```

### intelligence_engine — ATIE
```yaml
intelligence_engine:
  enabled: true
  auto_trade: false
  min_confidence: 0.55
  statistical_lookback: 350
  mtf_bars: 120              # عند defer_mtf — عدد شموع كل إطار MTF
  kelly_sizing_enabled: false
  patterns:
    fast_mode: true          # اكتشاف أنماط متجهّي (atie_pattern_fast.py)
    backtest_lookback: 320
    horizon_bars: 2
    min_samples: 8
    similar_search_limit: 40
  knowledge:
    max_patterns: 200
    min_occurrences: 3
    calibration_min_samples: 8
```

### ml_engine — التعلم الآلي
```yaml
ml_engine:
  enabled: true
  inject_llm_prompt: true
  model_dir: ./data/ml_models
  labeling_mode: triple_barrier
  sklearn_models: [random_forest, gradient_boosting]
  deep_models: [lstm, cnn, transformer]
  auto_retrain: true
  retrain_day: sunday
  reinforcement_learning:
    enabled: true
    algorithm: auto
  deploy_gate:
    enforce: true
    min_sharpe: 0.5
    min_profit_factor: 1.1
```

### chart_vision_engine — رؤية الشارت
```yaml
chart_vision_engine:
  enabled: true
  timeframe: M5
  use_cnn: false
  min_confidence: 0.52
  override_threshold: 0.72
  allow_contrarian_override: true
  mtf_timeframes: [M15, H1, H4, D1, W1]
  calibration_mode: auto
  backtest_schedule:
    enabled: false
    interval_hours: 24
```

### risk — إدارة المخاطر
```yaml
risk:
  max_risk_per_trade: 2.0
  max_daily_loss: 5.0
  max_total_drawdown: 20.0
  atr_sl_multiplier: 1.5
  atr_tp_multiplier: 3.0
  max_spread_pips: 3.0
upgrades:
  session_filter: true
  news_filter: true
  trailing_stop: true
  breakeven: true
  partial_close: true
  mtf_enabled: true
  volatility_adaptive: true
```

### أقسام أخرى
- `zcte` — محرك القرار بدون تعارض (انظر [قسم ZCTE](#-zcte--محرك-القرار-بدون-تعارض))
- `news_intelligence` — تحليل الأخبار
- `anomaly_detection` — كشف الشذوذ
- `external_data` — DXY/GC
- `security` — مصادقة + keyring
- `notifications` — Telegram/Email
- `projection_tracker` — تتبع التوقعات
- `web` — إعدادات لوحة التحكم

---

## 🖥️ لوحة التحكم Dashboard

### التشغيل

```bash
python main.py --mode dashboard
# http://127.0.0.1:8080
```

### التبويبات

| التبويب | المحتوى |
|---------|---------|
| **نظرة عامة** | شارت حي، ملخص الإشارة، إسقاط السعر |
| **السوق** | بيانات حية، لوحة مؤشرات، جدول شموع |
| **تحليل السوق** | مسار LLM، مراحل التحليل، شجرة القرار |
| **ATIE** | تقرير الذكاء الكامل (24 قسم) |
| **ML Engine** | تدريب، drift، نشر، ميزات pro |
| **الشفافية** | تفسير القرار، أصوات المحركات، معايرة |
| **Chart Vision** | تحليل بصري، backtest، CNN |
| **Backtests** | LLM / ATIE / ML backtest |
| **التداول** | تشغيل/إيقاف البوت، إعدادات المخاطر |
| **الصفقات** | مراكز مفتوحة، P&L |
| **الأداء** | إحصائيات، تحليل زمني |
| **الذاكرة** | سجل الصفقات + المعرفة |
| **GGUF** | كتالوج النماذج المحلية |
| **الإعدادات** | محرر config.yaml |
| **النظام** | صحة MT5، جدولة، نسخ احتياطي |
| **سجل التوقعات** | دقة الإسقاطات السابقة |

### الشريط العلوي (Navbar)

- **الرصيد الحالي** و **Equity** — يتحدّثان تلقائياً
- **تفعيل / تعطيل التداول الآلي** — زر تبديل (Demo افتراضياً)
- **إعدادات MT5** — رقم الحساب، السيرفر، كلمة المرور
- شارات الحالة: MT5 | Model | Bot | ZCTE

### أزرار إغلاق الصفقات

| الزر | الوظيفة |
|------|---------|
| إغلاق الرابحة | يغلق الصفقات ذات الربح العائم > 0 |
| إغلاق الخاسرة | يغلق الصفقات ذات الربح العائم < 0 |
| إغلاق الكل | يغلق جميع صفقات النظام (`magic_number`) |

### التداول الآلي من اللوحة

- **تفعيل التداول الآلي** → يشغّل البوت في وضع Demo
- **تعطيل التداول الآلي** → يوقف البوت
- زر **Live ⚠️** في تبويب التداول → تداول حقيقي (يتطلب تأكيد)

### التخطيط

```
┌──────────────┬──────────────────────────┬──────────────┐
│  Model Live  │                          │    News      │
│  Monitor     │     Center Tabs            │ Intelligence │
│  (CPU/RAM/   │     + Live Chart           │  (Prediction │
│   GPU/Lat)   │     + Signal Summary       │   + Sources) │
│              │                          │              │
│  Ops Log     │                          │  Impacts     │
└──────────────┴──────────────────────────┴──────────────┘
```

---

## 🌐 واجهة API

لوحة التحكم توفر ~100 endpoint REST. أهمها:

| المجال | Endpoints |
|--------|-----------|
| **مصادقة** | `/login`, `/api/auth/login`, `/api/auth/logout` |
| **MT5** | `/api/connect`, `/api/disconnect`, `/api/mt5/settings` |
| **تحليل** | `/api/analyze/start`, `/api/analyze/status`, `/api/analyze/stream` |
| **ATIE** | `/api/intelligence/status`, `/api/intelligence/backtest/*` |
| **ML** | `/api/ml/status`, `/api/ml/train`, `/api/ml/predict`, `/api/ml/drift` |
| **Vision** | `/api/vision/status`, `/api/vision/refresh`, `/api/vision/backtest` |
| **تداول** | `/api/trading/start`, `/api/trading/stop`, `/api/positions` |
| **أخبار** | `/api/news/status`, `/api/news/analyze`, `/api/calendar/today` |
| **نظام** | `/api/system/health`, `/api/config`, `/api/backup/run` |
| **ZCTE** | `/api/zcte/status`, `/api/zcte/reliability`, `/api/zcte/experts` |

### إغلاق الصفقات — مثال API

```json
POST /api/positions/close
{ "filter": "winners" }   // winners | losers | all
{ "ticket": 12345678 }    // صفقة واحدة
```

### نتائج Backtest المحفوظة

```
data/backtest_results/backtest_YYYYMMDD_HHMMSS.json
data/backtest_results/trades_YYYYMMDD_HHMMSS.json
data/backtest_results/report_YYYYMMDD_HHMMSS.html
```

---

## 💾 ملفات البيانات

| المسار | الوحدة | المحتوى |
|--------|--------|---------|
| `data/trade_memory.db` | trade_memory | سجل الصفقات SQLite |
| `data/adaptive_knowledge.json` | adaptive_knowledge | معرفة ATIE التكيفية |
| `data/news_knowledge.json` | news_knowledge | قواعد وأنماط الأخبار |
| `data/last_analyze.json` | analysis_pipeline | آخر تحليل |
| `data/last_news_analysis.json` | news_analyzer | آخر تحليل أخبار |
| `data/projection_history.json` | projection_tracker | سجل التوقعات |
| `data/vision_history.json` | chart_vision | سجل الرؤية البصرية |
| `data/vision_backtest.json` | vision_backtester | نتائج backtest الرؤية |
| `data/ml_models/` | ml_trainer | نماذج ML (joblib, pt) |
| `data/reliability_store.json` | reliability_engine | موثوقية محركات ZCTE |
| `data/feed_cache/` | feed_cache | تخزين مؤقت خارجي |
| `data/dashboard_auth.json` | dashboard_auth | بيانات المصادقة |
| `logs/trading.log` | loguru | سجل التداول |
| `logs/errors.log` | loguru | سجل الأخطاء |

---

## 🧪 الاختبارات

```bash
# كل الاختبارات
pytest tests/ -v

# وحدة محددة
pytest tests/test_decision_engine.py -v
pytest tests/test_atie_engine.py -v
pytest tests/test_ml_engine.py -v
```

**31 ملف اختبار** يغطي:

| الملف | التغطية |
|-------|---------|
| `test_decision_engine.py` | دمج احتمالي، استقرار، MQS، vision override |
| `test_atie_engine.py` | تسجيل طبقات ATIE، عتبات الإشارة |
| `test_atie_phase2.py` | معايرة، EV، Kelly، Brier score |
| `test_atie_phase34.py` | جلسات، spread cost، backtest ATIE |
| `test_ml_engine.py` | features، triple barrier، sklearn pipeline |
| `test_ml_v32.py` | HPO، PSI drift، incremental training |
| `test_ml_v33.py` | SMC features، PPO config |
| `test_ml_v34.py` | BOS/CHoCH، ML→LLM bridge |
| `test_chart_vision.py` | CV engine، regime، MTF، calibration |
| `test_decision_engine.py` | probabilistic fusion |
| `test_risk_manager.py` | SL/TP، خسارة يومية، MTF filter |
| `test_projection_tracker.py` | مقارنة شموع، تصحيح المعاملات |
| `test_dashboard_auth.py` | login، password change |
| `test_news_intelligence.py` | parsing، knowledge validation |
| `test_confidence_calibration.py` | معايرة الثقة |
| `test_explainable_decision.py` | شجرة القرار |
| `test_indicators.py` | مؤشرات فنية |
| `test_prompt_builder.py` | بناء prompts |
| `test_llm.py` | parsing بدون تحميل نموذج |
| `test_trade_memory.py` | CRUD صفقات |
| `test_learning_bridge.py` | سياق prompt موحد |
| `test_mtf_analyzer.py` | توافق MTF |
| `test_notifier.py` | Telegram |
| `test_volatility_adaptive.py` | مضاعفات تذبذب |
| `test_dynamic_levels.py` | SL/TP ديناميكية |
| `test_atie_pattern_fast.py` | مسح أنماط متجهّي، vector_backtest |
| `test_analysis_pipeline.py` | مسار التحليل ومراحل الواجهة |
| `test_zcte.py` | Decision Score، Execution Modes، تعارض |
| `test_zcte_integration.py` | تكامل ZCTE مع finalize_decision |
| `test_zcte_v12.py` | bootstrap، staged entry، WAIT |
| `test_zcte_v13.py` | isotonic calibration، plugins |
| `test_zcte_e2e.py` | مسار كامل بدون MT5 |
| `test_finalize_decision_integration.py` | تكامل finalize_decision |
| `test_signal_presenter.py` | عرض عربي |
| `test_ml_backtester.py` | backtest ML |

---

## 🔧 الأخطاء الشائعة

### فشل الاتصال بـ MT5
```
initialize(): failed, error code=-10005
```
- تأكد أن MT5 مفتوح ومسجل دخول
- فعّل "Allow DLL imports" في إعدادات MT5
- شغّل Python كـ Administrator

### نموذج GGUF لا يتحمل
```
llama_model_load: failed to load model
```
- تحقق من المسار في `config.yaml` → `model.path`
- تحقق من RAM المتاح (4GB+ للـ Q4_K_M)
- جرب نموذجاً أصغر (Phi-2 Q4_K_M = 1.7GB)

### CUDA out of memory
```yaml
model:
  n_gpu_layers: 10  # قلل من 35
```

### لوحة التحكم لا تفتح
- تحقق من المنفذ: `web.port` في config.yaml
- تحقق من جدار الحماية
- جرب: `python main.py -m dashboard --port 8080`

### الإشارات دائماً HOLD
- تحقق من `decision_engine.mqs_hold_threshold` (خفّضه)
- تحقق من `trading.min_confidence` (خفّضه)
- تأكد أن MT5 متصل وبيانات كافية

### تثبيت llama-cpp-python على Windows
```powershell
$env:TMP="C:\tmp"; $env:TEMP="C:\tmp"
.\install.ps1
```

---

## 🗺️ خارطة الطريق

### مكتمل ✅
- [x] 7 محركات تحليل مستقلة + دمج احتمالي
- [x] ATIE متعدد الطبقات (24 قسم)
- [x] ML Engine (sklearn + deep + RL + meta-model)
- [x] Chart Vision (OpenCV + CNN + MTF)
- [x] News Intelligence + Economic Calendar
- [x] لوحة تحكم عربية RTL (~100 API)
- [x] تعلم ذاتي + ذاكرة صفقات
- [x] Backtesting (LLM + ATIE + ML + Vision)
- [x] إدارة مخاطر متقدمة (trailing, breakeven, partial)
- [x] مصادقة + keyring + إشعارات
- [x] إسقاط سعر + تتبع دقة
- [x] 31 ملف اختبار
- [x] مسار تحليل متوازي مع مراحل حية (SSE + heartbeat)
- [x] طبقة أنماط ATIE سريعة (`atie_pattern_fast.py`)
- [x] تأجيل MTF وتحسين تتبع مراحل Analyze/ATIE
- [x] **ZCTE** — Zero-Conflict Trading Engine (محرك قرار بدون شلل التعارض)

### قيد التطوير 🔄
- [ ] Fine-tuning مخصص للذهب
- [ ] Telegram Bot للتحكم
- [ ] دعم أصول إضافية (EURUSD, BTC)
- [ ] Cloud deployment على VPS

---

## 🧠 ZCTE — محرك القرار بدون تعارض

> **Zero-Conflict Trading Engine** — محرك قرار الجيل التالي: يتداول بثقة حتى مع تعارض المحركات.

### المشكلة والحل

عند تفعيل التداول الآلي، كان النظام يتوقف عند تعارض المحركات (مثلاً Analyze يقول شراء وML يقول بيع).  
**ZCTE** يحل مشكلة «شلل التعارض» عبر تحويل التعارض إلى معلومة تُستخدم في القرار:

```
التعارض ≠ خطأ
التعارض = معلومة تُستخدم في القرار
```

| المخرج | الوصف |
|--------|--------|
| `decision_score` | درجة 0–100 تحدد قوة القرار |
| `execution_mode` | FULL / NORMAL / REDUCED / PROBE / WAIT / SKIP |
| `position_size_multiplier` | تعديل حجم اللوت تلقائياً |
| `conflict_index` | مقياس التعارض (معلومة لا عقوبة) |

### التفعيل

```yaml
zcte:
  enabled: true          # true = ZCTE | false = المسار الكلاسيكي
  min_trade_score: 60    # أقل score للتنفيذ
  online_learning: true  # تحديث الأوزان بعد كل صفقة
```

عند `enabled: false` يعمل النظام القديم (`decision_mediator` + `finalize_decision`) دون أي تغيير.

### المعمارية — 7 طبقات

```
┌─────────────────────────────────────────────────────────────┐
│  Layer 1 — Expert Agents (المحركات الخمسة + Quant + News)  │
├─────────────────────────────────────────────────────────────┤
│  Layer 2 — Evidence Normalizer (توزيعات احتمالية معايرة)   │
├─────────────────────────────────────────────────────────────┤
│  Layer 3 — Context Engine (نظام السوق، جلسة، أخبار)        │
├─────────────────────────────────────────────────────────────┤
│  Layer 4 — Reliability Engine (أداء كل محرك تاريخياً)      │
├─────────────────────────────────────────────────────────────┤
│  Layer 5 — Meta Decision Layer (دمج بايزي + Decision Score)  │
├─────────────────────────────────────────────────────────────┤
│  Layer 6 — Risk Orchestrator (حجم اللوت، SL/TP)            │
├─────────────────────────────────────────────────────────────┤
│  Layer 7 — Online Learning (تحديث بعد كل صفقة مغلقة)       │
└─────────────────────────────────────────────────────────────┘
```

**تدفق البيانات:**

```
Analyze ──┐
ATIE    ──┤
ML      ──┼──► ExpertEvidence[] ──► Meta Layer ──► MetaDecision ──► Executor
Vision  ──┤         ▲                    │
Indicators┘         │                    ├── Decision Score
Quant ──────────────┤                    ├── Execution Mode
News ───────────────┘                    └── position_size_multiplier
              Reliability Engine ◄──────── Online Learning
              Context Engine
```

### المحركات (Expert Agents)

| المحرك | الملف | المدخلات | المخرجات |
|--------|-------|----------|----------|
| **Analyze** | `adapters/analyze_adapter.py` | `llm_signal` | BUY/SELL/HOLD + ثقة |
| **ATIE** | `adapters/atie_adapter.py` | `atie_report` | اتجاه + TP/SL + أسباب |
| **ML** | `adapters/ml_adapter.py` | `ml_signal` / `rl_signal` | احتمال + ثقة |
| **Chart Vision** | `adapters/vision_adapter.py` | `vision_signal` | أنماط + اتجاه |
| **Indicators** | `adapters/indicators_adapter.py` | `row` + `df` | نسبة مؤشرات صاعد/هابط |
| **Quant** | `adapters/quant_adapter.py` | `quant_report` | اتجاه كمّي |
| **News** | `adapters/news_adapter.py` | `news_context` | اتجاه إخباري |

كل محرك يُخرج `ExpertEvidence` — **ليس قراراً نهائياً**.

### Decision Score (0–100)

| المحور | الوزن |
|--------|-------|
| جودة الاتجاه | 20% |
| توافق المحركات | 15% |
| قوة الإشارة | 15% |
| جودة البيانات (MQS) | 10% |
| موثوقية المحركات | 15% |
| ملاءمة النظام السوقي | 10% |
| Risk/Reward | 10% |
| بوابة المخاطر | 5% |

**عتبات التنفيذ:**

| Score | الوضع | حجم اللوت |
|-------|-------|-----------|
| 90–100 | FULL | 100% |
| 80–89 | NORMAL | 85% |
| 70–79 | REDUCED | 60% |
| 60–69 | PROBE / WAIT | 25% أو انتظار |
| < 60 | SKIP | لا تداول |

### التعامل مع التعارض

| Conflict Index | الإجراء |
|----------------|---------|
| 0.0–0.25 | تنفيذ كامل |
| 0.25–0.45 | حجم طبيعي |
| 0.45–0.65 | حجم مخفض |
| 0.65–0.80 | صفقة تجريبية (Probe) |
| > 0.80 + Score منخفض | SKIP فقط |

**لا يُوقف التداول** بسبب التعارض وحده — يُخفّض الحجم أو يُؤجّل القرار.

**مثال عملي:**

```
Analyze    → BUY  (68%)
ATIE       → BUY  (74%)
ML         → SELL (61%)
Vision     → BUY  (70%)
Indicators → SELL (58%)
```

- **النظام القديم:** تعارض → HOLD → لا تداول
- **ZCTE:** P(BUY)=0.71, Conflict=0.38, Score=76 → **BUY بحجم 60%**

### Reliability Engine

**الملف:** `src/decision/reliability_engine.py`  
**التخزين:** `data/reliability_store.json`

لكل محرك يُحسب: Win Rate (مع Bayesian Shrinkage)، Profit Factor، Precision/F1، Brier Score، Sharpe Rolling.

```
w_final = w_base × R_reliability × R_context
```

### Online Learning

**الملف:** `src/decision/online_learner.py`

بعد كل صفقة مغلقة (عبر `learning_bridge.py`):

1. تسجيل **Attribution** — أي محرك كان على الجانب الصحيح؟
2. تحديث `reliability_store.json`
3. تعديل منحنيات المعايرة (EMA بطيء = مقاومة overfitting)

### هيكل ملفات ZCTE

```
src/decision/
├── contracts.py           # ExpertEvidence, MetaDecision, DecisionContext
├── expert_registry.py     # سجل Plug-in للمحركات
├── evidence_normalizer.py
├── context_engine.py
├── reliability_engine.py
├── confidence_fusion.py   # دمج Bayesian Log-Odds
├── conflict_resolver.py   # Execution Modes
├── decision_scorer.py     # Decision Score 0-100
├── meta_decision_layer.py # الطبقة العليا
├── meta_ai_layer.py       # سرد تفسيري + Monte Carlo + Walk-Forward
├── online_learner.py
├── orchestrator.py        # نقطة الدخول: build_meta_decision()
├── risk_orchestrator.py   # دمج SL/TP + دخول مرحلي
├── staged_entry.py        # دخول على مرحلتين
├── shadow_mode.py         # مقارنة ZCTE vs القديم
├── calibration_store.py   # معايرة دائمة
├── zcte_bootstrap.py      # تحميل أوزان متعلّمة عند الإقلاع
├── zcte_isotonic.py       # معايرة Isotonic
├── zcte_plugins.py        # خبراء ديناميكيون
├── zcte_wait.py           # WAIT + إعادة تحليل
├── zcte_backtest.py       # دمج Backtest
├── zcte_monte_carlo.py
├── zcte_walk_forward.py
├── decision_brief.py      # ملخص أساس القرار للوحة التحكم
├── mtf_tiebreaker.py      # كسر التعارض عبر MTF
└── adapters/
    ├── analyze_adapter.py
    ├── atie_adapter.py
    ├── ml_adapter.py
    ├── rl_adapter.py
    ├── vision_adapter.py
    ├── indicators_adapter.py
    ├── quant_adapter.py
    └── news_adapter.py
```

### التكامل مع النظام الحالي

| الملف | التعديل |
|-------|---------|
| `decision_engine.py` | `finalize_decision()` يوجّه إلى ZCTE عند `zcte.enabled` |
| `analysis_pipeline.py` | يمرر `row`, `df`, `condition`, `session` |
| `trading_bot.py` | نفس مسار ZCTE + `should_allow_auto_trade` |
| `executor.py` | يطبّق `position_size_multiplier` على اللوت |
| `trade_memory.py` | يخزّن `engine_votes` في `market_context` |
| `learning_bridge.py` | يستدعي `online_learner` بعد الإغلاق |
| `atie_backtester.py` / `ml_backtester.py` | ZCTE عبر `gate_backtest_bar` |
| `continuous_reanalysis.py` | WAIT → إعادة تحليل تلقائية |

### إضافة محرك جديد (Plug-in)

```python
from src.decision.expert_registry import register_expert
from src.decision.contracts import DecisionContext, ExpertEvidence

@register_expert("order_flow", label="Order Flow", version="1.0")
def order_flow_expert(ctx: DecisionContext) -> ExpertEvidence:
    return ExpertEvidence(engine_id="order_flow", action="BUY", ...)
```

```yaml
zcte:
  experts:
    order_flow:
      enabled: true
```

### الإعدادات الكاملة

```yaml
zcte:
  enabled: true
  min_trade_score: 60
  min_direction_prob: 0.42
  mqs_skip_threshold: 25
  mqs_trade_threshold: 35
  conflict_penalty_alpha: 0.35
  online_learning: true
  base_weights:
    analyze: 0.20
    atie: 0.25
    ml: 0.15
    vision: 0.12
    indicators: 0.13
    quant: 0.08
    news: 0.07
  experts:
    analyze: { enabled: true }
    atie: { enabled: true }
    ml: { enabled: true }
    vision: { enabled: true }
    indicators: { enabled: true }
    quant: { enabled: true }
    news: { enabled: true }
  execution_modes:
    FULL: { lot_mult: 1.0 }
    NORMAL: { lot_mult: 0.85 }
    REDUCED: { lot_mult: 0.60 }
    PROBE: { lot_mult: 0.25 }
```

### اختبار ZCTE

```bash
pytest tests/test_zcte.py -v
pytest tests/test_zcte_integration.py -v
pytest tests/test_zcte_v12.py -v
pytest tests/test_zcte_v13.py -v
pytest tests/test_zcte_e2e.py -v
```

**قبل التداول الحقيقي:**

1. **Backtest** — مقارنة ZCTE vs القديم (`shadow_mode`)
2. **Walk-Forward** — `backtesting.walk_forward: true`
3. **Paper Trading** — `dry_run` مع `zcte.enabled: true`
4. **Monte Carlo** — عبر `zcte_monte_carlo.py` / `quant_analysis`

### KPIs للمراقبة

| المؤشر | الهدف |
|--------|-------|
| متوسط Decision Score | ≥ 72 |
| نسبة SKIP | < 40% |
| Conflict Index | 0.3–0.5 طبيعي |
| Reliability per engine | > 0.55 |
| Probe win rate | > 45% |

### مراحل التنفيذ (مكتملة — v1.3)

| المرحلة | المحتوى |
|---------|---------|
| **0** | `src/decision/` package، عقود، orchestrator، تكامل `finalize_decision` |
| **1** | `indicators_adapter`، إزالة شلل التعارض، `should_allow_auto_trade` |
| **2** | `reliability_engine`، `reliability_store.json`، `engine_votes` |
| **3** | `meta_decision_layer`، `confidence_fusion`، `conflict_resolver`، `decision_scorer` |
| **4** | `online_learner`، تكامل `learning_bridge` |
| **5** | `expert_registry`، اختبارات التكامل |
| **6** | معايرة دائمة، `rl_adapter`، `mtf_tiebreaker`، `risk_orchestrator`، `shadow_mode`، WAIT، backtest |
| **7** | `zcte_bootstrap`، `staged_entry`، إعادة تحليل WAIT، `meta_ai_layer`، Dashboard |
| **8** | `zcte_isotonic`، `zcte_plugins`، سرد LLM اختياري، اختبارات e2e |

---

## 🤝 المساهمة والترخيص

### المساهمة

1. Fork المشروع
2. `git checkout -b feature/اسم-الميزة`
3. `git commit -m 'إضافة: وصف الميزة'`
4. `git push origin feature/اسم-الميزة`
5. افتح Pull Request

### الترخيص

MIT License — يُسمح بالاستخدام الشخصي والتجاري والتعديل والتوزيع.

---

## ⚖️ إخلاء مسؤولية

هذا البرنامج للأغراض التعليمية والبحثية فقط. المطورون غير مسؤولين عن أي خسائر مالية. التداول في الأسواق المالية محفوف بمخاطر عالية. استشر مستشاراً مالياً مرخصاً قبل أي تداول.

---

<div align="center">

**منظومة تداول ذكية متعددة المحركات — صُنعت لمجتمع التداول العربي**

</div>
