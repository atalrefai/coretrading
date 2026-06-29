/* واجهة الإعدادات الرسومية — schema-driven */

const SETTINGS_TIMEFRAMES = ['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1', 'W1'];
const SETTINGS_DAYS = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'];
const SETTINGS_LOG_LEVELS = ['DEBUG', 'INFO', 'WARNING', 'ERROR'];

const SETTINGS_SECTIONS = [
  {
    id: 'trading',
    label: 'التداول',
    icon: '📈',
    groups: [
      {
        title: 'أساسي',
        fields: [
          { path: 'trading.symbol', label: 'رمز التداول', type: 'text', hint: 'مثال: XAUUSD@' },
          { path: 'trading.timeframe', label: 'الإطار الزمني', type: 'select', options: SETTINGS_TIMEFRAMES },
          { path: 'trading.check_interval', label: 'فاصل الفحص (ثانية)', type: 'number', min: 60, step: 60 },
          { path: 'trading.risk_percent', label: 'نسبة المخاطرة %', type: 'number', min: 0.1, max: 10, step: 0.1 },
          { path: 'trading.min_confidence', label: 'الحد الأدنى للثقة (1–10)', type: 'number', min: 1, max: 10, step: 1 },
          { path: 'trading.max_daily_loss', label: 'أقصى خسارة يومية %', type: 'number', min: 0.5, max: 50, step: 0.5 },
          { path: 'trading.max_open_positions', label: 'أقصى صفقات مفتوحة', type: 'number', min: 1, max: 20, step: 1 },
        ],
      },
    ],
  },
  {
    id: 'risk',
    label: 'المخاطر',
    icon: '🛡️',
    groups: [
      {
        title: 'حدود المخاطرة',
        fields: [
          { path: 'risk.max_risk_per_trade', label: 'مخاطرة لكل صفقة %', type: 'number', min: 0.1, max: 10, step: 0.1 },
          { path: 'risk.max_daily_loss', label: 'خسارة يومية %', type: 'number', min: 0.5, max: 50, step: 0.5 },
          { path: 'risk.max_total_drawdown', label: 'أقصى انخفاض إجمالي %', type: 'number', min: 5, max: 80, step: 1 },
          { path: 'risk.max_concurrent_trades', label: 'صفقات متزامنة', type: 'number', min: 1, max: 20, step: 1 },
          { path: 'risk.min_model_confidence', label: 'ثقة النموذج الدنيا', type: 'number', min: 1, max: 10, step: 1 },
          { path: 'risk.max_spread_pips', label: 'أقصى سبريد (نقاط)', type: 'number', min: 0.5, max: 20, step: 0.5 },
        ],
      },
      {
        title: 'وقف الخسارة / جني الأرباح (ATR)',
        fields: [
          { path: 'risk.atr_sl_multiplier', label: 'مضاعف SL', type: 'number', min: 0.5, max: 5, step: 0.1 },
          { path: 'risk.atr_tp_multiplier', label: 'مضاعف TP', type: 'number', min: 1, max: 10, step: 0.1 },
        ],
      },
    ],
  },
  {
    id: 'decision_engine',
    label: 'محرك القرار',
    icon: '⚖️',
    groups: [
      {
        title: 'عام',
        fields: [
          { path: 'decision_engine.enabled', label: 'تفعيل المحرك', type: 'bool' },
          { path: 'decision_engine.buy_threshold', label: 'عتبة الشراء', type: 'number', min: 0.5, max: 0.95, step: 0.01 },
          { path: 'decision_engine.sell_threshold', label: 'عتبة البيع', type: 'number', min: 0.05, max: 0.5, step: 0.01 },
          { path: 'decision_engine.vision_override_min_conf', label: 'حد تجاوز الرؤية', type: 'number', min: 0.5, max: 0.95, step: 0.01 },
          { path: 'decision_engine.stability_enabled', label: 'استقرار الإشارة', type: 'bool' },
          { path: 'decision_engine.direction_change_threshold', label: 'عتبة تغيير الاتجاه', type: 'number', min: 0.05, max: 0.5, step: 0.01 },
          { path: 'decision_engine.probabilistic_conflict_resolution', label: 'حل التعارض الاحتمالي', type: 'bool' },
          { path: 'decision_engine.auto_trade_gate_enabled', label: 'بوابة التداول الآلي', type: 'bool' },
          { path: 'decision_engine.block_on_high_warnings', label: 'حظر عند تحذيرات عالية', type: 'bool' },
          { path: 'decision_engine.calibration_enabled', label: 'معايرة الثقة', type: 'bool' },
          { path: 'decision_engine.calibration_min_trades', label: 'حد أدنى صفقات للمعايرة', type: 'number', min: 3, max: 100, step: 1 },
          { path: 'decision_engine.calibration_lookback', label: 'نافذة المعايرة', type: 'number', min: 10, max: 500, step: 5 },
          { path: 'decision_engine.dynamic_levels_enabled', label: 'مستويات ديناميكية', type: 'bool' },
          { path: 'decision_engine.snapshot_cache', label: 'ذاكرة اللقطة', type: 'bool' },
          { path: 'decision_engine.mqs_hold_threshold', label: 'عتبة MQS — انتظار', type: 'number', min: 0, max: 100, step: 1 },
          { path: 'decision_engine.mqs_trade_threshold', label: 'عتبة MQS — تداول', type: 'number', min: 0, max: 100, step: 1 },
        ],
      },
      {
        title: 'أوزان المحركات (weights)',
        fields: [
          { path: 'decision_engine.weights.atie', label: 'ATIE', type: 'number', min: 0, max: 1, step: 0.01 },
          { path: 'decision_engine.weights.llm', label: 'LLM', type: 'number', min: 0, max: 1, step: 0.01 },
          { path: 'decision_engine.weights.ml', label: 'ML', type: 'number', min: 0, max: 1, step: 0.01 },
          { path: 'decision_engine.weights.vision', label: 'Vision', type: 'number', min: 0, max: 1, step: 0.01 },
          { path: 'decision_engine.weights.rl', label: 'RL', type: 'number', min: 0, max: 1, step: 0.01 },
          { path: 'decision_engine.weights.quant', label: 'Quant', type: 'number', min: 0, max: 1, step: 0.01 },
        ],
      },
      {
        title: 'أوزان المحركات (engine_weights)',
        fields: [
          { path: 'decision_engine.engine_weights.atie', label: 'ATIE', type: 'number', min: 0, max: 1, step: 0.01 },
          { path: 'decision_engine.engine_weights.llm', label: 'LLM', type: 'number', min: 0, max: 1, step: 0.01 },
          { path: 'decision_engine.engine_weights.ml', label: 'ML', type: 'number', min: 0, max: 1, step: 0.01 },
          { path: 'decision_engine.engine_weights.vision', label: 'Vision', type: 'number', min: 0, max: 1, step: 0.01 },
          { path: 'decision_engine.engine_weights.rl', label: 'RL', type: 'number', min: 0, max: 1, step: 0.01 },
          { path: 'decision_engine.engine_weights.quant', label: 'Quant', type: 'number', min: 0, max: 1, step: 0.01 },
          { path: 'decision_engine.engine_weights.news', label: 'News', type: 'number', min: 0, max: 1, step: 0.01 },
        ],
      },
    ],
  },
  {
    id: 'ml_engine',
    label: 'التعلم الآلي',
    icon: '🤖',
    groups: [
      {
        title: 'عام',
        fields: [
          { path: 'ml_engine.enabled', label: 'تفعيل ML', type: 'bool' },
          { path: 'ml_engine.primary_model', label: 'النموذج الأساسي', type: 'select', options: ['random_forest', 'gradient_boosting', 'lstm', 'cnn', 'transformer'] },
          { path: 'ml_engine.ensemble_mode', label: 'وضع المجموعة', type: 'select', options: ['majority_vote', 'weighted', 'stacking'] },
          { path: 'ml_engine.min_confidence', label: 'الحد الأدنى للثقة', type: 'number', min: 0.3, max: 0.95, step: 0.01 },
          { path: 'ml_engine.future_bars', label: 'شموع المستقبل', type: 'number', min: 1, max: 50, step: 1 },
          { path: 'ml_engine.profit_threshold', label: 'عتبة الربح', type: 'number', min: 0.0005, max: 0.01, step: 0.0005 },
          { path: 'ml_engine.labeling_mode', label: 'وضع التصنيف', type: 'select', options: ['triple_barrier', 'fixed_horizon', 'meta_label'] },
          { path: 'ml_engine.inject_llm_prompt', label: 'حقن LLM في التدريب', type: 'bool' },
          { path: 'ml_engine.auto_retrain', label: 'إعادة تدريب تلقائية', type: 'bool' },
          { path: 'ml_engine.retrain_mode', label: 'وضع إعادة التدريب', type: 'select', options: ['full', 'incremental'] },
          { path: 'ml_engine.retrain_day', label: 'يوم إعادة التدريب', type: 'select', options: SETTINGS_DAYS },
          { path: 'ml_engine.retrain_hour', label: 'ساعة إعادة التدريب', type: 'number', min: 0, max: 23, step: 1 },
          { path: 'ml_engine.retrain_minute', label: 'دقيقة إعادة التدريب', type: 'number', min: 0, max: 59, step: 1 },
          { path: 'ml_engine.rolling_window_bars', label: 'نافذة التدريب (شموع)', type: 'number', min: 500, max: 20000, step: 100 },
          { path: 'ml_engine.test_split', label: 'نسبة الاختبار', type: 'number', min: 0.1, max: 0.4, step: 0.05 },
          { path: 'ml_engine.deep_epochs', label: 'epochs (Deep)', type: 'number', min: 5, max: 100, step: 1 },
          { path: 'ml_engine.use_meta_labels', label: 'Meta Labels', type: 'bool' },
          { path: 'ml_engine.separate_meta_model', label: 'نموذج Meta منفصل', type: 'bool' },
        ],
      },
      {
        title: 'ATR و Embargo',
        fields: [
          { path: 'ml_engine.atr_sl_mult', label: 'مضاعف SL', type: 'number', min: 0.5, max: 5, step: 0.1 },
          { path: 'ml_engine.atr_tp_mult', label: 'مضاعف TP', type: 'number', min: 1, max: 10, step: 0.1 },
          { path: 'ml_engine.wf_embargo_bars', label: 'Embargo (شموع)', type: 'number', min: 0, max: 50, step: 1 },
        ],
      },
      {
        title: 'Meta Model',
        fields: [
          { path: 'ml_engine.meta_model.enabled', label: 'تفعيل', type: 'bool' },
          { path: 'ml_engine.meta_model.min_probability', label: 'احتمال أدنى', type: 'number', min: 0.3, max: 0.95, step: 0.01 },
        ],
      },
      {
        title: 'Reinforcement Learning',
        fields: [
          { path: 'ml_engine.reinforcement_learning.enabled', label: 'تفعيل RL', type: 'bool' },
          { path: 'ml_engine.reinforcement_learning.algorithm', label: 'الخوارزمية', type: 'select', options: ['auto', 'q_learning', 'policy_gradient'] },
          { path: 'ml_engine.reinforcement_learning.episodes', label: 'حلقات التدريب', type: 'number', min: 10, max: 500, step: 10 },
          { path: 'ml_engine.reinforcement_learning.use_policy_network', label: 'شبكة Policy', type: 'bool' },
        ],
      },
      {
        title: 'MTF',
        fields: [
          { path: 'ml_engine.mtf.enabled', label: 'تفعيل MTF', type: 'bool' },
          { path: 'ml_engine.mtf.timeframes', label: 'الأطر الزمنية', type: 'multiselect', options: SETTINGS_TIMEFRAMES },
        ],
      },
      {
        title: 'Deploy Gate',
        fields: [
          { path: 'ml_engine.deploy_gate.enforce', label: 'فرض البوابة', type: 'bool' },
          { path: 'ml_engine.deploy_gate.allow_first_deploy', label: 'السماح بالنشر الأول', type: 'bool' },
          { path: 'ml_engine.deploy_gate.min_sharpe', label: 'Sharpe أدنى', type: 'number', min: 0, max: 3, step: 0.1 },
          { path: 'ml_engine.deploy_gate.min_profit_factor', label: 'Profit Factor أدنى', type: 'number', min: 0.5, max: 3, step: 0.1 },
          { path: 'ml_engine.deploy_gate.min_trades', label: 'صفقات أدنى', type: 'number', min: 5, max: 200, step: 5 },
          { path: 'ml_engine.deploy_gate.min_win_rate', label: 'Win Rate % أدنى', type: 'number', min: 20, max: 80, step: 1 },
        ],
      },
      {
        title: 'Drift Monitor',
        fields: [
          { path: 'ml_engine.drift.auto_retrain_on_drift', label: 'إعادة تدريب عند الانحراف', type: 'bool' },
          { path: 'ml_engine.drift.check_interval_sec', label: 'فاصل الفحص (ث)', type: 'number', min: 300, max: 86400, step: 300 },
          { path: 'ml_engine.drift.z_threshold', label: 'Z Threshold', type: 'number', min: 1, max: 5, step: 0.1 },
          { path: 'ml_engine.drift.psi_threshold', label: 'PSI Threshold', type: 'number', min: 0.05, max: 0.5, step: 0.05 },
          { path: 'ml_engine.drift.retrain_mode', label: 'وضع إعادة التدريب', type: 'select', options: ['full', 'incremental'] },
          { path: 'ml_engine.drift.min_features_for_retrain', label: 'ميزات أدنى للإعادة', type: 'number', min: 1, max: 20, step: 1 },
        ],
      },
      {
        title: 'تكاليف المعاملات',
        fields: [
          { path: 'ml_engine.transaction_costs.spread_pips', label: 'السبريد (نقاط)', type: 'number', min: 0, max: 10, step: 0.5 },
          { path: 'ml_engine.transaction_costs.slippage_pct', label: 'انزلاق %', type: 'number', min: 0, max: 0.001, step: 0.00001 },
          { path: 'ml_engine.transaction_costs.commission_pct', label: 'عمولة %', type: 'number', min: 0, max: 0.001, step: 0.00001 },
          { path: 'ml_engine.transaction_costs.pip_value_pct', label: 'قيمة النقطة %', type: 'number', min: 0, max: 0.001, step: 0.00001 },
        ],
      },
    ],
  },
  {
    id: 'chart_vision_engine',
    label: 'رؤية الشارت',
    icon: '👁️',
    groups: [
      {
        title: 'عام',
        fields: [
          { path: 'chart_vision_engine.enabled', label: 'تفعيل الرؤية', type: 'bool' },
          { path: 'chart_vision_engine.timeframe', label: 'الإطار الزمني', type: 'select', options: SETTINGS_TIMEFRAMES },
          { path: 'chart_vision_engine.refresh_interval_sec', label: 'فاصل التحديث (ث)', type: 'number', min: 15, max: 600, step: 15 },
          { path: 'chart_vision_engine.render_bars', label: 'عدد الشموع', type: 'number', min: 50, max: 500, step: 10 },
          { path: 'chart_vision_engine.min_confidence', label: 'ثقة أدنى', type: 'number', min: 0.3, max: 0.95, step: 0.01 },
          { path: 'chart_vision_engine.override_threshold', label: 'عتبة التجاوز', type: 'number', min: 0.5, max: 0.95, step: 0.01 },
          { path: 'chart_vision_engine.contrarian_min_score', label: 'Contrarian Min', type: 'number', min: 0.3, max: 0.95, step: 0.01 },
          { path: 'chart_vision_engine.allow_contrarian_override', label: 'تجاوز Contrarian', type: 'bool' },
          { path: 'chart_vision_engine.block_override_on_anomaly', label: 'حظر التجاوز عند شذوذ', type: 'bool' },
          { path: 'chart_vision_engine.mt5_direct_only', label: 'MT5 مباشر فقط', type: 'bool' },
          { path: 'chart_vision_engine.use_cnn', label: 'استخدام CNN', type: 'bool' },
          { path: 'chart_vision_engine.use_rendered_image', label: 'تحليل من صورة الشارت', type: 'bool' },
          { path: 'chart_vision_engine.mtf_enabled', label: 'MTF', type: 'bool' },
          { path: 'chart_vision_engine.mtf_timeframes', label: 'أطر MTF', type: 'multiselect', options: SETTINGS_TIMEFRAMES },
          { path: 'chart_vision_engine.apply_backtest_calibration', label: 'معايرة Backtest', type: 'bool' },
          { path: 'chart_vision_engine.calibration_mode', label: 'وضع المعايرة', type: 'select', options: ['auto', 'manual', 'off'] },
          { path: 'chart_vision_engine.auto_apply_feedback', label: 'تطبيق Feedback تلقائي', type: 'bool' },
          { path: 'chart_vision_engine.save_snapshots', label: 'حفظ لقطات', type: 'bool' },
        ],
      },
      {
        title: 'Backtest',
        fields: [
          { path: 'chart_vision_engine.backtest.future_bars', label: 'شموع المستقبل', type: 'number', min: 1, max: 50, step: 1 },
          { path: 'chart_vision_engine.backtest.profit_threshold', label: 'عتبة الربح', type: 'number', min: 0.0005, max: 0.01, step: 0.0005 },
          { path: 'chart_vision_engine.backtest.step', label: 'خطوة', type: 'number', min: 1, max: 20, step: 1 },
          { path: 'chart_vision_engine.backtest.max_bars', label: 'أقصى شموع', type: 'number', min: 500, max: 10000, step: 100 },
        ],
      },
      {
        title: 'جدولة Backtest',
        fields: [
          { path: 'chart_vision_engine.backtest_schedule.enabled', label: 'تفعيل الجدولة', type: 'bool' },
          { path: 'chart_vision_engine.backtest_schedule.interval_hours', label: 'كل (ساعة)', type: 'number', min: 1, max: 168, step: 1 },
          { path: 'chart_vision_engine.backtest_schedule.auto_apply_feedback', label: 'تطبيق Feedback', type: 'bool' },
        ],
      },
    ],
  },
  {
    id: 'intelligence_engine',
    label: 'محرك الذكاء',
    icon: '🧠',
    groups: [
      {
        title: 'عام',
        fields: [
          { path: 'intelligence_engine.enabled', label: 'تفعيل', type: 'bool' },
          { path: 'intelligence_engine.auto_trade', label: 'تداول تلقائي', type: 'bool' },
          { path: 'intelligence_engine.min_confidence', label: 'ثقة أدنى', type: 'number', min: 0.3, max: 0.95, step: 0.01 },
          { path: 'intelligence_engine.prediction_horizon_hours', label: 'أفق التوقع (ساعات)', type: 'number', min: 1, max: 48, step: 1 },
          { path: 'intelligence_engine.pause_on_poor_performance', label: 'إيقاف عند أداء ضعيف', type: 'bool' },
          { path: 'intelligence_engine.min_win_rate', label: 'Win Rate أدنى', type: 'number', min: 0.1, max: 0.8, step: 0.05 },
          { path: 'intelligence_engine.min_trades_for_pause', label: 'صفقات قبل الإيقاف', type: 'number', min: 3, max: 50, step: 1 },
          { path: 'intelligence_engine.performance_window', label: 'نافذة الأداء', type: 'number', min: 5, max: 100, step: 5 },
          { path: 'intelligence_engine.self_learning_threshold_pct', label: 'عتبة التعلم الذاتي %', type: 'number', min: 0.01, max: 0.2, step: 0.01 },
        ],
      },
      {
        title: 'Knowledge',
        fields: [
          { path: 'intelligence_engine.knowledge.max_patterns', label: 'أقصى أنماط', type: 'number', min: 50, max: 500, step: 10 },
          { path: 'intelligence_engine.knowledge.min_occurrences', label: 'تكرارات أدنى', type: 'number', min: 1, max: 20, step: 1 },
          { path: 'intelligence_engine.knowledge.min_confidence', label: 'ثقة أدنى', type: 'number', min: 0.3, max: 0.95, step: 0.01 },
          { path: 'intelligence_engine.knowledge.pattern_decay_days', label: 'انتهاء النمط (يوم)', type: 'number', min: 7, max: 365, step: 7 },
          { path: 'intelligence_engine.knowledge.calibration_min_samples', label: 'عينات المعايرة', type: 'number', min: 3, max: 50, step: 1 },
        ],
      },
    ],
  },
  {
    id: 'news_intelligence',
    label: 'الأخبار',
    icon: '📰',
    groups: [
      {
        title: 'عام',
        fields: [
          { path: 'news_intelligence.enabled', label: 'تفعيل', type: 'bool' },
          { path: 'news_intelligence.auto_start', label: 'بدء تلقائي', type: 'bool' },
          { path: 'news_intelligence.interval_minutes', label: 'فاصل التحديث (دقيقة)', type: 'number', min: 5, max: 120, step: 5 },
          { path: 'news_intelligence.gold_only', label: 'ذهب فقط', type: 'bool' },
          { path: 'news_intelligence.max_news_items', label: 'أقصى أخبار', type: 'number', min: 3, max: 50, step: 1 },
          { path: 'news_intelligence.max_tokens', label: 'Max Tokens', type: 'number', min: 100, max: 1000, step: 20 },
          { path: 'news_intelligence.temperature', label: 'Temperature', type: 'number', min: 0, max: 1.5, step: 0.05 },
          { path: 'news_intelligence.compact_prompt', label: 'Prompt مضغوط', type: 'bool' },
          { path: 'news_intelligence.context_margin', label: 'هامش السياق', type: 'number', min: 16, max: 128, step: 8 },
        ],
      },
      {
        title: 'Knowledge',
        fields: [
          { path: 'news_intelligence.knowledge.max_analyses', label: 'أقصى تحليلات', type: 'number', min: 50, max: 500, step: 10 },
          { path: 'news_intelligence.knowledge.max_rules', label: 'أقصى قواعد', type: 'number', min: 20, max: 200, step: 10 },
          { path: 'news_intelligence.knowledge.max_predictions', label: 'أقصى توقعات', type: 'number', min: 50, max: 500, step: 10 },
          { path: 'news_intelligence.knowledge.horizon_hours', label: 'أفق (ساعات)', type: 'number', min: 1, max: 72, step: 1 },
        ],
      },
    ],
  },
  {
    id: 'model',
    label: 'نموذج LLM',
    icon: '💬',
    groups: [
      {
        title: 'النموذج',
        fields: [
          { path: 'model.path', label: 'مسار النموذج', type: 'text' },
          { path: 'model.preload_on_start', label: 'تحميل عند البدء', type: 'bool' },
          { path: 'model.temperature', label: 'Temperature', type: 'number', min: 0, max: 2, step: 0.1 },
          { path: 'model.max_tokens', label: 'Max Tokens', type: 'number', min: 100, max: 2000, step: 50 },
          { path: 'model.analysis_max_tokens', label: 'Tokens التحليل', type: 'number', min: 50, max: 500, step: 10 },
          { path: 'model.explain_max_tokens', label: 'Tokens الشرح', type: 'number', min: 50, max: 300, step: 10 },
          { path: 'model.compact_prompt', label: 'Prompt مضغوط', type: 'bool' },
          { path: 'model.use_few_shot', label: 'Few-shot', type: 'bool' },
        ],
      },
      {
        title: 'أداء المعالجة',
        fields: [
          { path: 'model.n_gpu_layers', label: 'طبقات GPU', type: 'number', min: 0, max: 99, step: 1 },
          { path: 'model.n_ctx', label: 'Context (n_ctx)', type: 'number', min: 512, max: 8192, step: 256 },
          { path: 'model.n_threads', label: 'Threads', type: 'number', min: 1, max: 32, step: 1 },
          { path: 'model.n_batch', label: 'Batch', type: 'number', min: 128, max: 2048, step: 128 },
        ],
      },
    ],
  },
  {
    id: 'upgrades',
    label: 'التحسينات',
    icon: '✨',
    groups: [
      {
        title: 'ميزات التداول',
        fields: [
          { path: 'upgrades.enhanced_prompt', label: 'Prompt محسّن', type: 'bool' },
          { path: 'upgrades.session_filter', label: 'فلتر الجلسات', type: 'bool' },
          { path: 'upgrades.news_filter', label: 'فلتر الأخبار', type: 'bool' },
          { path: 'upgrades.trailing_stop', label: 'Trailing Stop', type: 'bool' },
          { path: 'upgrades.breakeven', label: 'Breakeven', type: 'bool' },
          { path: 'upgrades.partial_close', label: 'إغلاق جزئي', type: 'bool' },
          { path: 'upgrades.ensemble', label: 'Ensemble', type: 'bool' },
          { path: 'upgrades.mtf_enabled', label: 'MTF', type: 'bool' },
          { path: 'upgrades.mtf_min_confluence', label: 'MTF Confluence %', type: 'number', min: 0, max: 100, step: 5 },
          { path: 'upgrades.volatility_adaptive', label: 'تكيّف التذبذب', type: 'bool' },
        ],
      },
    ],
  },
  {
    id: 'notifications',
    label: 'الإشعارات',
    icon: '🔔',
    groups: [
      {
        title: 'عام',
        fields: [
          { path: 'notifications.enabled', label: 'تفعيل الإشعارات', type: 'bool' },
          { path: 'notifications.sound_enabled', label: 'صوت', type: 'bool' },
          { path: 'notifications.telegram_token', label: 'Telegram Token', type: 'text', sensitive: true },
          { path: 'notifications.telegram_chat_id', label: 'Telegram Chat ID', type: 'text' },
          { path: 'notifications.email_enabled', label: 'البريد', type: 'bool' },
          { path: 'notifications.smtp_host', label: 'SMTP Host', type: 'text' },
          { path: 'notifications.smtp_port', label: 'SMTP Port', type: 'number', min: 1, max: 65535, step: 1 },
          { path: 'notifications.smtp_user', label: 'SMTP User', type: 'text' },
          { path: 'notifications.smtp_password', label: 'SMTP Password', type: 'password', sensitive: true },
          { path: 'notifications.email_to', label: 'إرسال إلى', type: 'text' },
        ],
      },
    ],
  },
  {
    id: 'web',
    label: 'الخادم',
    icon: '🌐',
    groups: [
      {
        title: 'Flask',
        fields: [
          { path: 'web.host', label: 'Host', type: 'text' },
          { path: 'web.port', label: 'Port', type: 'number', min: 1024, max: 65535, step: 1 },
          { path: 'web.threaded', label: 'Threaded', type: 'bool' },
          { path: 'web.chart_default_timeframe', label: 'إطار المخطط الافتراضي', type: 'select', options: SETTINGS_TIMEFRAMES },
        ],
      },
    ],
  },
  {
    id: 'mt5',
    label: 'MT5',
    icon: '🔗',
    groups: [
      {
        title: 'الاتصال',
        fields: [
          { path: 'mt5.login', label: 'رقم الحساب', type: 'number', min: 0, step: 1 },
          { path: 'mt5.server', label: 'السيرفر', type: 'text' },
          { path: 'mt5.magic_number', label: 'Magic Number', type: 'number', min: 1, step: 1 },
          { path: 'mt5.auto_connect', label: 'اتصال تلقائي', type: 'bool' },
        ],
      },
    ],
    note: 'كلمة مرور MT5 تُدار من زر «إعدادات MT5» في الشريط الجانبي.',
  },
  {
    id: 'security',
    label: 'الأمان',
    icon: '🔒',
    groups: [
      {
        title: 'عام',
        fields: [
          { path: 'security.use_keyring', label: 'استخدام Keyring', type: 'bool' },
        ],
      },
      {
        title: 'لوحة التحكم',
        fields: [
          { path: 'security.dashboard.enabled', label: 'تفعيل الحماية', type: 'bool' },
          { path: 'security.dashboard.username', label: 'اسم المستخدم', type: 'text' },
          { path: 'security.dashboard.password', label: 'كلمة المرور', type: 'password', sensitive: true },
          { path: 'security.dashboard.session_hours', label: 'مدة الجلسة (ساعة)', type: 'number', min: 1, max: 168, step: 1 },
        ],
      },
    ],
  },
  {
    id: 'backtesting',
    label: 'Backtest',
    icon: '📊',
    groups: [
      {
        title: 'عام',
        fields: [
          { path: 'backtesting.initial_capital', label: 'رأس المال', type: 'number', min: 100, max: 1000000, step: 100 },
          { path: 'backtesting.bars_history', label: 'تاريخ الشموع', type: 'number', min: 500, max: 20000, step: 100 },
          { path: 'backtesting.future_bars', label: 'شموع المستقبل', type: 'number', min: 1, max: 50, step: 1 },
          { path: 'backtesting.profit_threshold', label: 'عتبة الربح', type: 'number', min: 0.0005, max: 0.01, step: 0.0005 },
          { path: 'backtesting.step', label: 'خطوة', type: 'number', min: 1, max: 20, step: 1 },
          { path: 'backtesting.start_idx', label: 'بداية الفهرس', type: 'number', min: 20, max: 500, step: 5 },
          { path: 'backtesting.walk_forward', label: 'Walk Forward', type: 'bool' },
          { path: 'backtesting.window_days', label: 'نافذة (يوم)', type: 'number', min: 7, max: 365, step: 7 },
          { path: 'backtesting.test_days', label: 'اختبار (يوم)', type: 'number', min: 1, max: 90, step: 1 },
        ],
      },
    ],
  },
  {
    id: 'anomaly_detection',
    label: 'كشف الشذوذ',
    icon: '⚠️',
    groups: [
      {
        title: 'عام',
        fields: [
          { path: 'anomaly_detection.enabled', label: 'تفعيل', type: 'bool' },
          { path: 'anomaly_detection.pause_trading_on_critical', label: 'إيقاف التداول عند حرج', type: 'bool' },
          { path: 'anomaly_detection.z_threshold', label: 'Z Threshold', type: 'number', min: 1, max: 6, step: 0.1 },
          { path: 'anomaly_detection.volume_spike_ratio', label: 'نسبة ذروة الحجم', type: 'number', min: 1.5, max: 10, step: 0.5 },
          { path: 'anomaly_detection.return_window', label: 'نافذة العائد', type: 'number', min: 10, max: 200, step: 5 },
        ],
      },
    ],
  },
  {
    id: 'external_data',
    label: 'بيانات خارجية',
    icon: '🌍',
    groups: [
      {
        title: 'مصادر',
        fields: [
          { path: 'external_data.dxy_enabled', label: 'DXY', type: 'bool' },
          { path: 'external_data.gc_futures_enabled', label: 'Gold Futures', type: 'bool' },
          { path: 'external_data.cache_ttl_sec', label: 'Cache TTL (ث)', type: 'number', min: 60, max: 86400, step: 60 },
          { path: 'external_data.stale_ok_sec', label: 'Stale OK (ث)', type: 'number', min: 3600, max: 604800, step: 3600 },
          { path: 'external_data.timeout_sec', label: 'Timeout (ث)', type: 'number', min: 3, max: 60, step: 1 },
          { path: 'external_data.yahoo_range', label: 'Yahoo Range', type: 'select', options: ['1d', '5d', '1mo', '3mo', '6mo', '1y'] },
          { path: 'external_data.yahoo_fail_cooldown_sec', label: 'Yahoo Cooldown (ث)', type: 'number', min: 60, max: 3600, step: 60 },
          { path: 'external_data.mt5_tick_timeout_sec', label: 'MT5 Tick Timeout', type: 'number', min: 3, max: 30, step: 1 },
        ],
      },
    ],
  },
  {
    id: 'backup',
    label: 'نسخ احتياطي',
    icon: '💾',
    groups: [
      {
        title: 'جدولة',
        fields: [
          { path: 'backup.enabled', label: 'تفعيل', type: 'bool' },
          { path: 'backup.hour', label: 'الساعة', type: 'number', min: 0, max: 23, step: 1 },
          { path: 'backup.minute', label: 'الدقيقة', type: 'number', min: 0, max: 59, step: 1 },
        ],
      },
    ],
  },
  {
    id: 'scheduler',
    label: 'جدولة',
    icon: '📅',
    groups: [
      {
        title: 'تقرير يومي',
        fields: [
          { path: 'scheduler.daily_report_enabled', label: 'تفعيل', type: 'bool' },
          { path: 'scheduler.daily_report_hour', label: 'الساعة', type: 'number', min: 0, max: 23, step: 1 },
          { path: 'scheduler.daily_report_minute', label: 'الدقيقة', type: 'number', min: 0, max: 59, step: 1 },
        ],
      },
    ],
  },
  {
    id: 'performance',
    label: 'الأداء',
    icon: '⚡',
    groups: [
      {
        title: 'خيوط',
        fields: [
          { path: 'performance.threading_enabled', label: 'Threading', type: 'bool' },
          { path: 'performance.max_workers', label: 'Max Workers', type: 'number', min: 1, max: 16, step: 1 },
          { path: 'performance.mtf_workers', label: 'MTF Workers', type: 'number', min: 1, max: 16, step: 1 },
        ],
      },
    ],
  },
  {
    id: 'logging',
    label: 'السجلات',
    icon: '📝',
    groups: [
      {
        title: 'عام',
        fields: [
          { path: 'logging.level', label: 'المستوى', type: 'select', options: SETTINGS_LOG_LEVELS },
          { path: 'logging.trading_log', label: 'ملف trading', type: 'text' },
          { path: 'logging.errors_log', label: 'ملف errors', type: 'text' },
        ],
      },
    ],
  },
  {
    id: 'learning',
    label: 'التعلم',
    icon: '📚',
    groups: [
      {
        title: 'عام',
        fields: [
          { path: 'learning.enabled', label: 'تفعيل', type: 'bool' },
          { path: 'learning.max_patterns', label: 'أقصى أنماط', type: 'number', min: 20, max: 500, step: 10 },
          { path: 'learning.min_occurrences', label: 'تكرارات أدنى', type: 'number', min: 1, max: 20, step: 1 },
          { path: 'learning.min_confidence', label: 'ثقة أدنى', type: 'number', min: 0.3, max: 0.95, step: 0.01 },
        ],
      },
    ],
  },
  {
    id: 'health',
    label: 'الصحة',
    icon: '❤️',
    groups: [
      {
        title: 'مراقبة',
        fields: [
          { path: 'health.interval_sec', label: 'فاصل الفحص (ث)', type: 'number', min: 60, max: 3600, step: 60 },
        ],
      },
    ],
  },
  {
    id: 'analysis',
    label: 'التحليل',
    icon: '🔍',
    groups: [
      {
        title: 'عام',
        fields: [
          { path: 'analysis.min_bars', label: 'شموع أدنى', type: 'number', min: 20, max: 500, step: 5 },
        ],
      },
    ],
  },
  {
    id: 'historical_analysis',
    label: 'تحليل تاريخي',
    icon: '📜',
    groups: [
      {
        title: 'شموع',
        fields: [
          { path: 'historical_analysis.bars_12m', label: '12 شهر', type: 'number', min: 1000, max: 50000, step: 100 },
          { path: 'historical_analysis.bars_24m', label: '24 شهر', type: 'number', min: 2000, max: 100000, step: 100 },
        ],
      },
    ],
  },
  {
    id: 'projection_tracker',
    label: 'تتبع التوقعات',
    icon: '🎯',
    groups: [
      {
        title: 'عام',
        fields: [
          { path: 'projection_tracker.enabled', label: 'تفعيل', type: 'bool' },
          { path: 'projection_tracker.settings.match_win_threshold', label: 'عتبة المطابقة', type: 'number', min: 0.3, max: 0.95, step: 0.01 },
          { path: 'projection_tracker.settings.ohlc_tolerance_pct', label: 'تسامح OHLC %', type: 'number', min: 0.0005, max: 0.01, step: 0.0005 },
          { path: 'projection_tracker.settings.max_records', label: 'أقصى سجلات', type: 'number', min: 100, max: 5000, step: 50 },
          { path: 'projection_tracker.settings.max_improvements', label: 'أقصى تحسينات', type: 'number', min: 50, max: 1000, step: 10 },
        ],
      },
    ],
  },
];

let settingsConfigCache = {};

function settingsMergeFormIntoCache() {
  const root = document.getElementById('settings-forms');
  if (root?.querySelector('[data-path]')) {
    settingsConfigCache = settingsCollectFromForm(settingsConfigCache);
  }
  return settingsConfigCache;
}

function settingsGetByPath(obj, path) {
  if (!obj || !path) return undefined;
  return String(path).split('.').reduce((o, k) => (o != null ? o[k] : undefined), obj);
}

function settingsSetByPath(obj, path, value) {
  const parts = String(path).split('.');
  let cur = obj;
  for (let i = 0; i < parts.length - 1; i++) {
    const k = parts[i];
    if (!cur[k] || typeof cur[k] !== 'object' || Array.isArray(cur[k])) cur[k] = {};
    cur = cur[k];
  }
  cur[parts[parts.length - 1]] = value;
}

function settingsEscapeHtml(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function settingsFieldMatchesSearch(field, q) {
  if (!q) return true;
  const hay = `${field.label} ${field.path} ${field.hint || ''}`.toLowerCase();
  return hay.includes(q);
}

function settingsRenderField(field, config, idPrefix) {
  const val = settingsGetByPath(config, field.path);
  const fid = `${idPrefix}-${field.path.replace(/\./g, '-')}`;
  const hint = field.hint ? `<p class="form-hint">${settingsEscapeHtml(field.hint)}</p>` : '';

  if (field.type === 'bool') {
    const checked = val ? ' checked' : '';
    return `
      <div class="form-group form-group-check" data-path="${settingsEscapeHtml(field.path)}" data-type="bool">
        <label class="form-check-label">
          <input type="checkbox" id="${fid}" data-path="${settingsEscapeHtml(field.path)}" data-type="bool"${checked}>
          <span>${settingsEscapeHtml(field.label)}</span>
        </label>
        ${hint}
      </div>`;
  }

  if (field.type === 'select') {
    const opts = (field.options || []).map(o => {
      const sel = String(val) === String(o) ? ' selected' : '';
      return `<option value="${settingsEscapeHtml(o)}"${sel}>${settingsEscapeHtml(o)}</option>`;
    }).join('');
    return `
      <div class="form-group" data-path="${settingsEscapeHtml(field.path)}" data-type="select">
        <label for="${fid}">${settingsEscapeHtml(field.label)}</label>
        <select id="${fid}" data-path="${settingsEscapeHtml(field.path)}" data-type="select">${opts}</select>
        ${hint}
      </div>`;
  }

  if (field.type === 'multiselect') {
    const arr = Array.isArray(val) ? val.map(String) : [];
    const boxes = (field.options || []).map(o => {
      const cid = `${fid}-${o}`;
      const chk = arr.includes(String(o)) ? ' checked' : '';
      return `
        <label class="form-check-inline">
          <input type="checkbox" id="${cid}" data-path="${settingsEscapeHtml(field.path)}" data-type="multiselect" data-option="${settingsEscapeHtml(o)}"${chk}>
          <span>${settingsEscapeHtml(o)}</span>
        </label>`;
    }).join('');
    return `
      <div class="form-group" data-path="${settingsEscapeHtml(field.path)}" data-type="multiselect">
        <label>${settingsEscapeHtml(field.label)}</label>
        <div class="form-multiselect">${boxes}</div>
        ${hint}
      </div>`;
  }

  const inputType = field.type === 'password' ? 'password' : (field.type === 'number' ? 'number' : 'text');
  const attrs = [];
  if (field.min != null) attrs.push(`min="${field.min}"`);
  if (field.max != null) attrs.push(`max="${field.max}"`);
  if (field.step != null) attrs.push(`step="${field.step}"`);
  if (field.sensitive && val === '') attrs.push('placeholder="(محفوظ — اتركه فارغاً للإبقاء)"');
  const displayVal = val == null ? '' : (field.type === 'number' ? val : String(val));

  return `
    <div class="form-group" data-path="${settingsEscapeHtml(field.path)}" data-type="${inputType}">
      <label for="${fid}">${settingsEscapeHtml(field.label)}</label>
      <input type="${inputType}" id="${fid}" data-path="${settingsEscapeHtml(field.path)}" data-type="${inputType}" data-sensitive="${field.sensitive ? '1' : '0'}" value="${settingsEscapeHtml(displayVal)}" ${attrs.join(' ')}>
      ${hint}
    </div>`;
}

function settingsRenderSection(section, config, searchQ) {
  const groupsHtml = section.groups.map(group => {
    const fields = group.fields.filter(f => settingsFieldMatchesSearch(f, searchQ));
    if (!fields.length) return '';
    const fieldsHtml = fields.map(f => settingsRenderField(f, config, section.id)).join('');
    return `
      <div class="settings-group">
        <h4 class="settings-group-title">${settingsEscapeHtml(group.title)}</h4>
        <div class="settings-fields-grid">${fieldsHtml}</div>
      </div>`;
  }).join('');

  if (!groupsHtml.trim()) return '';

  const note = section.note ? `<p class="settings-section-note muted xs">${settingsEscapeHtml(section.note)}</p>` : '';
  return `
    <section class="settings-section glass-panel" id="settings-section-${section.id}" data-section="${section.id}">
      <div class="settings-section-header">
        <span class="settings-section-icon" aria-hidden="true">${section.icon || '⚙️'}</span>
        <h3>${settingsEscapeHtml(section.label)}</h3>
      </div>
      ${note}
      ${groupsHtml}
    </section>`;
}

function settingsRenderUI(config, activeSectionId) {
  const navEl = document.getElementById('settings-nav');
  const formsEl = document.getElementById('settings-forms');
  if (!navEl || !formsEl) return;

  settingsConfigCache = config || settingsConfigCache;
  settingsMergeFormIntoCache();

  const searchQ = (document.getElementById('settings-search')?.value || '').trim().toLowerCase();
  const active = activeSectionId || navEl.dataset.active || SETTINGS_SECTIONS[0].id;

  navEl.innerHTML = SETTINGS_SECTIONS.map(sec => {
    const visible = !searchQ || sec.groups.some(g => g.fields.some(f => settingsFieldMatchesSearch(f, searchQ)));
    if (!visible) return '';
    const cls = sec.id === active ? 'settings-nav-btn active' : 'settings-nav-btn';
    return `<button type="button" class="${cls}" data-section="${sec.id}"><span class="nav-icon">${sec.icon || '⚙️'}</span><span>${settingsEscapeHtml(sec.label)}</span></button>`;
  }).join('');

  const section = SETTINGS_SECTIONS.find(s => s.id === active) || SETTINGS_SECTIONS[0];
  const sectionHtml = settingsRenderSection(section, settingsConfigCache, searchQ);
  formsEl.innerHTML = sectionHtml || '<p class="muted">لا توجد إعدادات مطابقة للبحث.</p>';
  navEl.dataset.active = section.id;

  navEl.querySelectorAll('.settings-nav-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      settingsMergeFormIntoCache();
      settingsRenderUI(settingsConfigCache, btn.dataset.section);
    });
  });
}

function settingsReadFieldValue(el) {
  const path = el.dataset.path;
  const type = el.dataset.type;
  if (!path) return null;

  if (type === 'bool') {
    return { path, value: !!el.checked, skip: false };
  }
  if (type === 'select') {
    return { path, value: el.value, skip: false };
  }
  if (type === 'multiselect') {
    return null;
  }
  if (type === 'number') {
    const raw = el.value.trim();
    if (raw === '') return { path, value: null, skip: false };
    const n = Number(raw);
    return { path, value: Number.isFinite(n) ? n : raw, skip: false };
  }
  const raw = el.value;
  if (el.dataset.sensitive === '1' && raw === '') {
    return { path, value: null, skip: true };
  }
  return { path, value: raw, skip: false };
}

function settingsCollectFromForm(baseConfig) {
  const out = JSON.parse(JSON.stringify(baseConfig || {}));
  const root = document.getElementById('settings-forms');
  if (!root) return out;

  root.querySelectorAll('input[data-path], select[data-path]').forEach(el => {
    if (el.dataset.type === 'multiselect') return;
    const r = settingsReadFieldValue(el);
    if (!r || r.skip) return;
    if (r.value === null && el.dataset.type !== 'bool') return;
    settingsSetByPath(out, r.path, r.value);
  });

  const multiPaths = new Set();
  root.querySelectorAll('input[data-type="multiselect"]').forEach(el => multiPaths.add(el.dataset.path));
  multiPaths.forEach(path => {
    const selected = [];
    root.querySelectorAll(`input[data-type="multiselect"][data-path="${path}"]:checked`).forEach(el => {
      selected.push(el.dataset.option);
    });
    settingsSetByPath(out, path, selected);
  });

  return out;
}

function settingsIsAdvancedMode() {
  return !!document.getElementById('settings-advanced-toggle')?.checked;
}

function settingsToggleAdvancedMode(show) {
  const forms = document.getElementById('settings-forms');
  const nav = document.getElementById('settings-nav');
  const toolbar = document.querySelector('.settings-toolbar-main');
  const jsonWrap = document.getElementById('settings-json-wrap');
  if (forms) forms.hidden = show;
  if (nav) nav.hidden = show;
  if (toolbar) toolbar.hidden = show;
  if (jsonWrap) jsonWrap.hidden = !show;
}

function settingsInit(config) {
  settingsConfigCache = config || {};
  settingsRenderUI(settingsConfigCache);
  const advToggle = document.getElementById('settings-advanced-toggle');
  if (advToggle && !advToggle.dataset.bound) {
    advToggle.dataset.bound = '1';
    advToggle.addEventListener('change', () => {
      settingsToggleAdvancedMode(advToggle.checked);
      if (advToggle.checked) {
        settingsMergeFormIntoCache();
        const editor = document.getElementById('config-editor');
        if (editor) editor.value = JSON.stringify(settingsConfigCache, null, 2);
      }
    });
  }
  const search = document.getElementById('settings-search');
  if (search && !search.dataset.bound) {
    search.dataset.bound = '1';
    search.addEventListener('input', () => {
      settingsMergeFormIntoCache();
      settingsRenderUI(settingsConfigCache);
    });
  }
  settingsToggleAdvancedMode(settingsIsAdvancedMode());
}

window.settingsInit = settingsInit;
window.settingsCollectFromForm = settingsCollectFromForm;
window.settingsRenderUI = settingsRenderUI;
window.settingsIsAdvancedMode = settingsIsAdvancedMode;
