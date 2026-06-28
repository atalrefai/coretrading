from pathlib import Path

p = Path(__file__).resolve().parent.parent / "templates" / "dashboard.html"
text = p.read_text(encoding="utf-8")

old_buttons = (
    '          <button class="atie-tab-btn" data-atie-tab="patterns">الأنmاط</button>\n'
    '          <button class="atie-tab-btn" data-atie-tab="decision">القرار</button>\n'
    '          <button class="atie-tab-btn" data-atie-tab="learning">التعلm</button>'
)
# fix unicode in file - use actual chars from file
old_buttons = (
    "          <button class=\"atie-tab-btn\" data-atie-tab=\"patterns\">"
    "\u0627\u0644\u0623\u0646\u0645\u0627\u0637</button>\n"
    "          <button class=\"atie-tab-btn\" data-atie-tab=\"decision\">"
    "\u0627\u0644\u0642\u0631\u0627\u0631</button>\n"
    "          <button class=\"atie-tab-btn\" data-atie-tab=\"learning\">"
    "\u0627\u0644\u062a\u0639\u0644\u0645</button>"
)
new_buttons = (
    "          <button class=\"atie-tab-btn\" data-atie-tab=\"patterns\">"
    "\u0627\u0644\u0623\u0646\u0645\u0627\u0637</button>\n"
    "          <button class=\"atie-tab-btn\" data-atie-tab=\"layers\">"
    "\u0645\u0633\u0627\u0647\u0645\u0629 \u0627\u0644\u0637\u0628\u0642\u0627\u062a</button>\n"
    "          <button class=\"atie-tab-btn\" data-atie-tab=\"mtf\">MTF</button>\n"
    "          <button class=\"atie-tab-btn\" data-atie-tab=\"knowledge\">"
    "\u0627\u0644\u0645\u0639\u0631\u0641\u0629</button>\n"
    "          <button class=\"atie-tab-btn\" data-atie-tab=\"decision\">"
    "\u0627\u0644\u0642\u0631\u0627\u0631</button>\n"
    "          <button class=\"atie-tab-btn\" data-atie-tab=\"audit\">"
    "\u062a\u062f\u0642\u064a\u0642 \u0627\u0644\u0642\u0631\u0627\u0631</button>\n"
    "          <button class=\"atie-tab-btn\" data-atie-tab=\"learning\">"
    "\u0627\u0644\u062a\u0639\u0644\u0645</button>"
)

old_divs = (
    '        <div class="atie-tab-content" id="atie-tab-patterns"></div>\n'
    '        <div class="atie-tab-content" id="atie-tab-decision"></div>\n'
    '        <div class="atie-tab-content" id="atie-tab-learning"></div>'
)
new_divs = (
    '        <div class="atie-tab-content" id="atie-tab-patterns"></div>\n'
    '        <div class="atie-tab-content" id="atie-tab-layers"></div>\n'
    '        <div class="atie-tab-content" id="atie-tab-mtf"></div>\n'
    '        <div class="atie-tab-content" id="atie-tab-knowledge"></div>\n'
    '        <div class="atie-tab-content" id="atie-tab-decision"></div>\n'
    '        <div class="atie-tab-content" id="atie-tab-audit"></div>\n'
    '        <div class="atie-tab-content" id="atie-tab-learning"></div>'
)

if old_buttons not in text:
    raise SystemExit("buttons block not found")
text = text.replace(old_buttons, new_buttons, 1)
if old_divs not in text:
    raise SystemExit("content divs not found")
text = text.replace(old_divs, new_divs, 1)
p.write_text(text, encoding="utf-8")
print("OK")
