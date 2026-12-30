#!/usr/bin/env python3
"""Packs an Electron app folder into the official Electron runtimes, without Node or electron-builder.
Electron runs resources/app/ when there is no app.asar, so the app files go there.
usage: pack-electron.py <electron-zips-dir> <electron-version> <app-src-dir> <out-dir>"""
import json, os, plistlib, shutil, stat, sys, tarfile, tempfile, zipfile

ZD, EV, SRC, OUT = sys.argv[1:5]
pkg = json.load(open(os.path.join(SRC, "package.json")))
NAME = pkg.get("productName", "Assistant"); VER = pkg.get("version", "1.0.0")
APP_FILES = pkg.get("build", {}).get("files", ["main.js", "package.json"]) + ["package.json"]

def unzip(zpath, dest):  # keeps symlinks and modes (needed for the Mac frameworks)
    with zipfile.ZipFile(zpath) as z:
        for i in z.infolist():
            mode = (i.external_attr >> 16) & 0xFFFF
            t = os.path.join(dest, i.filename)
            if i.is_dir():
                os.makedirs(t, exist_ok=True); continue
            os.makedirs(os.path.dirname(t), exist_ok=True)
            data = z.read(i)
            if stat.S_ISLNK(mode):
                os.symlink(data.decode(), t)
            else:
                open(t, "wb").write(data); os.chmod(t, (mode & 0o777) or 0o644)

def put_app(res_dir):
    a = os.path.join(res_dir, "app"); os.makedirs(a, exist_ok=True)
    for f in dict.fromkeys(APP_FILES):
        shutil.copy(os.path.join(SRC, f), a)
    dflt = os.path.join(res_dir, "default_app.asar")
    if os.path.exists(dflt): os.remove(dflt)

def tgz(parent, name, out):
    with tarfile.open(out, "w:gz") as t: t.add(os.path.join(parent, name), arcname=name)
    print("built", os.path.basename(out), os.path.getsize(out) // 1048576, "MB")

os.makedirs(OUT, exist_ok=True)
# Windows
tmp = tempfile.mkdtemp(); root = os.path.join(tmp, NAME); unzip(os.path.join(ZD, f"electron-v{EV}-win32-x64.zip"), root)
os.rename(os.path.join(root, "electron.exe"), os.path.join(root, NAME + ".exe")); put_app(os.path.join(root, "resources"))
out = os.path.join(OUT, f"{NAME}-{VER}-win-x64.zip")
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for dp, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(dp, f); z.write(p, os.path.relpath(p, tmp))
print("built", os.path.basename(out), os.path.getsize(out) // 1048576, "MB"); shutil.rmtree(tmp)
# Linux
tmp = tempfile.mkdtemp(); root = os.path.join(tmp, NAME); unzip(os.path.join(ZD, f"electron-v{EV}-linux-x64.zip"), root)
os.rename(os.path.join(root, "electron"), os.path.join(root, NAME)); put_app(os.path.join(root, "resources"))
tgz(tmp, NAME, os.path.join(OUT, f"{NAME}-{VER}-linux-x64.tar.gz")); shutil.rmtree(tmp)
# Mac: the bundle changes, so Apple's seal must be renewed on the Mac: "Open me first.command" ad-hoc signs it there
for arch in ("arm64", "x64"):
    tmp = tempfile.mkdtemp(); top = os.path.join(tmp, NAME); os.makedirs(top)
    unzip(os.path.join(ZD, f"electron-v{EV}-darwin-{arch}.zip"), top)
    for junk in ("LICENSE", "LICENSES.chromium.html", "version"):
        if os.path.exists(os.path.join(top, junk)): os.remove(os.path.join(top, junk))
    app = os.path.join(top, NAME + ".app"); os.rename(os.path.join(top, "Electron.app"), app)
    c = os.path.join(app, "Contents"); put_app(os.path.join(c, "Resources"))
    pl = os.path.join(c, "Info.plist"); p = plistlib.load(open(pl, "rb"))
    p.update(CFBundleName=NAME, CFBundleDisplayName=NAME, CFBundleIdentifier="io.github.byoj.desktop",
             CFBundleShortVersionString=VER, CFBundleVersion=VER,
             NSMicrophoneUsageDescription="The assistant listens when you press the microphone button.",
             NSCameraUsageDescription="The assistant uses the camera only when you turn it on.")
    plistlib.dump(p, open(pl, "wb"))
    cmd = os.path.join(top, "Open me first.command")
    open(cmd, "w").write(f"""#!/bin/sh
# Renews the app's signature on this Mac (the download is not notarized), then opens it.
cd "$(dirname "$0")"
xattr -cr "{NAME}.app"
codesign --force --deep --sign - "{NAME}.app"
cp -R "{NAME}.app" /Applications/ 2>/dev/null && open "/Applications/{NAME}.app" || open "{NAME}.app"
""")
    os.chmod(cmd, 0o755)
    tgz(tmp, NAME, os.path.join(OUT, f"{NAME}-{VER}-mac-{arch}.tar.gz")); shutil.rmtree(tmp)
