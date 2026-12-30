#!/usr/bin/env python3
"""Writes <dir>/index.html: Download buttons for whatever app files are in <dir>.
usage: make-page.py <dir> <ai-name> <address>"""
import html, os, sys

d, name, addr = sys.argv[1], sys.argv[2], sys.argv[3].rstrip("/") + "/"
files = sorted(f for f in os.listdir(d) if not f.startswith(".") and f != "index.html")
def size(f):
    n = os.path.getsize(os.path.join(d, f)); return "%.0f MB" % (n / 1e6) if n > 1e6 else "%.0f KB" % (n / 1e3)
KINDS = [  # (match, platform, label, how)
    ("win", "Windows", "Windows 10/11 (64-bit)", "Unzip, then run %s.exe. If SmartScreen warns, choose More info > Run anyway."),
    ("mac-arm64", "macOS", "Mac with Apple Silicon (M1-M4)", "Double-click to unpack, move %s.app to Applications, right-click > Open the first time."),
    ("mac-x64", "macOS", "Mac with Intel", "Double-click to unpack, move %s.app to Applications, right-click > Open the first time."),
    ("linux", "Linux", "Linux (64-bit, x86)", "tar xzf the file, then run ./%s inside the folder."),
    (".apk", "Android", "Android phone or tablet", "Open the file on the phone and allow \"install unknown apps\" once."),
    ("root-ca", "Certificate", "This server's certificate", "Optional: install it so browsers stop warning about the address."),
]
cards = []
for match, plat, label, how in KINDS:
    for f in files:
        if match in f.lower():
            cards.append(f"""<div class="card"><div class="plat">{plat}</div><div class="lbl">{html.escape(label)}</div>
<a class="btn" href="{html.escape(f)}" download>Download</a><div class="meta">{html.escape(f)} &middot; {size(f)}</div>
<p>{html.escape(how % name if '%s' in how else how)}</p></div>""")
N = html.escape(name)
page = f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Get the {N} apps</title><style>
body{{margin:0;background:radial-gradient(circle at 50% -20%,#123,#05080c 60%);color:#d8f3ff;font:16px/1.5 system-ui,sans-serif}}
main{{max-width:980px;margin:auto;padding:32px 20px}} h1{{font-weight:300;letter-spacing:.2em;text-transform:uppercase;color:#6fe3ff}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:16px}}
.card{{border:1px solid #1d4a5c;border-radius:14px;padding:18px;background:#08141bcc}}
.plat{{font-size:22px;color:#fff}} .lbl{{color:#8fb9c9;margin-bottom:12px}}
.btn{{display:inline-block;background:#18b6e6;color:#001018;font-weight:700;padding:10px 22px;border-radius:10px;text-decoration:none}}
.btn:hover{{background:#5fd8ff}} .meta{{font-size:12px;color:#6b8c99;margin-top:6px}} p{{font-size:14px;color:#a9c6d1}}
.web{{margin:22px 0;padding:16px;border:1px dashed #1d4a5c;border-radius:12px}} code{{color:#fff}}</style>
<main><h1>{N}</h1>
<div class="web">Use it in the browser right now: <a class="btn" href="/">Open {N}</a>
<p>Every app asks for this address the first time: <code>{html.escape(addr)}</code></p></div>
<div class="grid">{''.join(cards) or '<p>No app files were included in this install.</p>'}</div>
<p style="margin-top:28px;font-size:13px">The browser and the apps warn about the certificate the first time: it is {N}'s own,
made on this computer. Continue, or install the certificate above.</p></main></html>"""
open(os.path.join(d, "index.html"), "w").write(page)
print("page with", len(cards), "downloads")
