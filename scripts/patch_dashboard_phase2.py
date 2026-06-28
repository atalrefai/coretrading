"""Patch dashboard for ATIE Phase 2 UI tabs."""
from pathlib import Path

root = Path(__file__).resolve().parent.parent
html = root / "templates" / "dashboard.html"
text = html.read_text(encoding="utf-8")

btn_old = (
    "          <button class=\"atie-tab-btn\" data-atie-tab=\"audit\">"
    "\u062a\u062f\u0642\u064a\u0642 \u0627\u0644\u0642\u0631\u0627\u0631</button>\n"
    "          <button class=\"atie-tab-btn\" data-atie-tab=\"learning\">"
    "\u0627\u0644\u062a\u0639\u0644\u0645</button>"
)
btn_new = (
    "          <button class=\"atie-tab-btn\" data-atie-tab=\"ev\">EV / Kelly</button>\n"
    "          <button class=\"atie-tab-btn\" data-atie-tab=\"calibration\">"
    "\u0627\u0644\u0645\u0639\u0627\u064a\u0631\u0629</button>\n"
    "          <button class=\"atie-tab-btn\" data-atie-tab=\"performance\">"
    "\u0627\u0644\u0623\u062f\u0627\u0621</button>\n"
    "          <button class=\"atie-tab-btn\" data-atie-tab=\"audit\">"
    "\u062a\u062f\u0642\u064a\u0642 \u0627\u0644\u0642\u0631\u0627\u0631</button>\n"
    "          <button class=\"atie-tab-btn\" data-atie-tab=\"learning\">"
    "\u0627\u0644\u062a\u0639\u0644\u0645</button>"
)
if btn_old in text:
    text = text.replace(btn_old, btn_new, 1)
else:
    print("btn block not found, skip")

div_old = (
    '        <div class="atie-tab-content" id="atie-tab-audit"></div>\n'
    '        <div class="atie-tab-content" id="atie-tab-learning"></div>'
)
div_new = (
    '        <div class="atie-tab-content" id="atie-tab-ev"></div>\n'
    '        <div class="atie-tab-content" id="atie-tab-calibration"></div>\n'
    '        <div class="atie-tab-content" id="atie-tab-performance"></div>\n'
    '        <div class="atie-tab-content" id="atie-tab-audit"></div>\n'
    '        <div class="atie-tab-content" id="atie-tab-learning"></div>'
)
if div_old in text:
    text = text.replace(div_old, div_new, 1)

panel_old = '      <div class="panel-title intelligence-knowledge-title">'
panel_ins = '''      <div class="glass-panel" id="atie-global-performance" style="margin-top:1rem">
        <div class="panel-title">أداء ATIE و المعايرة (مباشر)</div>
        <div id="atie-global-performance-body" class="atie-grid"></div>
        <div id="atie-reliability-chart" class="atie-reliability-chart"></div>
        <div id="atie-performance-timeline" class="atie-performance-timeline"></div>
      </div>

'''
if panel_old in text and "atie-global-performance" not in text:
    text = text.replace(panel_old, panel_ins + panel_old, 1)

html.write_text(text, encoding="utf-8")
print("dashboard html patched")
