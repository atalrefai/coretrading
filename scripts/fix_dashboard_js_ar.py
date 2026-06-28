from pathlib import Path

p = Path(__file__).resolve().parent.parent / "static" / "js" / "dashboard.js"
t = p.read_text(encoding="utf-8")
t = t.replace("\u0623\u0646" + "m" + "\u0627\u0637", "\u0623\u0646\u0645\u0627\u0637")
t = t.replace("\u0646\u0639" + "m", "\u0646\u0639\u0645")
p.write_text(t, encoding="utf-8")
print("fixed")
