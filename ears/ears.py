#!/usr/bin/env python3
"""Ears (optional): wake word, fast speech recognition, voice ID and face ID for the owner. Everything runs on this
machine. Runs in its own container (compose profile "ears") on port 8771, inside the stack's network only:
  /api/v1/audio/transcriptions   Open WebUI's microphone button (same answer format; the proxy falls back to Open WebUI's
                                 own Whisper if this service is down)
  /hud/ears/*                    the HUD: wake word "<assistant's name>", teach my voice / face, who is there
  /who?name=                     the core asks who spoke last, to tell the brain (not reachable through the proxy)
Voice and face profiles are biometric data: they stay here, encrypted (AES-256-GCM, key in /data/ears.key).
Audio and pictures are processed in memory and never written to disk.

EARS_DEVICE=cuda uses Whisper large-v3-turbo on an NVIDIA GPU; cpu (default) uses Whisper small.
EARS_LANGUAGES=en,es  the languages spoken at home (others are re-read as the first one).
"""
import hashlib, io, json, os, re, secrets, sys, threading, time, urllib.request
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import numpy as np

DATA = os.environ.get("EARS_DATA", "/data")
MODELS = os.path.join(DATA, "models")
PROF_DIR = os.path.join(DATA, "profiles")
KEY_FILE = os.path.join(DATA, "ears.key")
VOCAB_FILE = os.path.join(DATA, "vocab.txt")
OWUI = os.environ.get("JARVIS_OWUI_URL", "http://openwebui:8080")
PORT = int(os.environ.get("JARVIS_EARS_PORT", "8771"))
DEVICE = os.environ.get("EARS_DEVICE", "cpu").lower()
LANGS = [x.strip() for x in os.environ.get("EARS_LANGUAGES", "en").split(",") if x.strip()] or ["en"]
NAME = re.sub(r"[^A-Za-z ]", "", os.environ.get("JARVIS_NAME", "Jarvis")).strip() or "Jarvis"
SR = 16000
VOICE_MATCH, VOICE_MAYBE = 0.45, 0.30          # ECAPA cosine: same person usually 0.5-0.8, others < 0.3
FACE_MATCH = 0.40                              # SFace cosine (OpenCV recommends 0.363)
# OpenCV Zoo face models (Apache-2.0), checked by SHA-256 after download
FACE_MODELS = {
    "yunet.onnx": ("https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
                   "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"),
    "sface.onnx": ("https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx",
                   "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"),
}


def _wake_re(name):
    """'Jarvis, ...' / 'hey Jarvis' (plus a few common mishearings of the name's start)."""
    words = [re.escape(name.lower())]
    first = name.split()[0].lower()
    if len(first) >= 5: words.append(re.escape(first[:-1]))
    return re.compile(r"^\W*(?:(?:hey|hi|ok|okay|yo|oye)\W+)?(?:%s)\w{0,2}\b[\s,.!?:;-]*" % "|".join(words), re.I)


WAKE = _wake_re(NAME)


def log(m):
    print(time.strftime("%F %T ") + m, flush=True)


# ------------------------------------------------------------------ models
def fetch_face_models():
    os.makedirs(MODELS, exist_ok=True)
    for fn, (url, sha) in FACE_MODELS.items():
        p = os.path.join(MODELS, fn)
        if os.path.exists(p) and hashlib.sha256(open(p, "rb").read()).hexdigest() == sha:
            continue
        log("downloading %s" % fn)
        b = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "byoj-ears"}), timeout=300).read()
        if hashlib.sha256(b).hexdigest() != sha:
            raise RuntimeError("%s: checksum mismatch, not used" % fn)
        with open(p + ".tmp", "wb") as f: f.write(b)
        os.replace(p + ".tmp", p)


class Models:
    def __init__(self):
        self.lock = threading.Lock(); self.w = None; self.device = "loading"; self.enc = None; self.det = None; self.rec = None
        self.error = ""

    def load(self):
        from faster_whisper import WhisperModel
        if DEVICE == "cuda":
            try:
                self.w = WhisperModel("large-v3-turbo", device="cuda", compute_type="float16", download_root=MODELS); self.device = "GPU"
            except Exception as e:
                log("GPU Whisper failed (%s): using small on the CPU" % e)
        if self.w is None:
            self.w = WhisperModel("small", device="cpu", compute_type="int8", download_root=MODELS); self.device = "CPU"
        from speechbrain.inference.speaker import EncoderClassifier
        self.enc = EncoderClassifier.from_hparams(source="speechbrain/spkrec-ecapa-voxceleb", savedir=os.path.join(MODELS, "ecapa"),
                                                  run_opts={"device": "cpu"})
        import cv2
        self.cv2 = cv2
        try:
            fetch_face_models()
            self.det = cv2.FaceDetectorYN.create(os.path.join(MODELS, "yunet.onnx"), "", (320, 320), 0.8)
            self.rec = cv2.FaceRecognizerSF.create(os.path.join(MODELS, "sface.onnx"), "")
        except Exception as e:
            self.error = "face ID unavailable: %s" % e; log(self.error)
        self.transcribe(np.zeros(SR, dtype=np.float32), LANGS[0])          # warm up so the first real request is fast
        log("models ready (Whisper %s on %s, wake word '%s')" % ("large-v3-turbo" if self.device == "GPU" else "small", self.device, NAME))

    def transcribe(self, audio, language=None):
        with self.lock:
            segs, info = self.w.transcribe(audio, language=language, beam_size=5 if self.device == "GPU" else 1, vad_filter=True,
                                           initial_prompt=vocabulary(), condition_on_previous_text=False, temperature=0.0)
            text = " ".join(s.text.strip() for s in segs).strip()
        return text, info


M = Models()


def decode(raw):
    from faster_whisper.audio import decode_audio
    return decode_audio(io.BytesIO(raw), sampling_rate=SR)


_vocab = {"at": 0, "text": ""}


def vocabulary():
    """Words Whisper should expect: the assistant's name, a few product names, plus /data/vocab.txt (one per line)."""
    if time.time() - _vocab["at"] < 600: return _vocab["text"]
    words = [NAME, "Proxmox", "TrueNAS", "Tailscale", "Open WebUI", "Ollama"]
    if os.path.exists(VOCAB_FILE):
        words += [w.strip() for w in open(VOCAB_FILE) if w.strip() and not w.startswith("#")]
    seen, out = set(), []
    for w in words:
        if w and w.lower() not in seen: seen.add(w.lower()); out.append(w)
    _vocab.update(at=time.time(), text=", ".join(out[:60]) + ".")
    return _vocab["text"]


def transcribe(audio):
    text, info = M.transcribe(audio)
    if info.language not in LANGS and text:
        text, info = M.transcribe(audio, LANGS[0])
    # Whisper's well-known hallucinations on silence/noise
    if re.fullmatch(r"\W*(thanks? (you )?for watching|thank you\.?|you|bye\.?|\.+|subtitles by.*)\W*", text, re.I): text = ""
    return text, info.language


def voice_embedding(audio):
    import torch
    with torch.no_grad():
        e = M.enc.encode_batch(torch.tensor(audio)[None]).squeeze().numpy()
    return (e / (np.linalg.norm(e) + 1e-9)).astype(np.float32)


def face_feature(jpeg):
    if M.det is None: return None, M.error or "face ID unavailable"
    cv2 = M.cv2
    img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    if img is None: return None, "not a picture"
    h, w = img.shape[:2]
    if max(h, w) > 1280:
        k = 1280 / max(h, w); img = cv2.resize(img, (int(w * k), int(h * k))); h, w = img.shape[:2]
    M.det.setInputSize((w, h))
    _, faces = M.det.detect(img)
    if faces is None or not len(faces): return None, "no face in view"
    f = max(faces, key=lambda r: r[2] * r[3])
    if f[2] < 60: return None, "face too small - move closer"
    feat = M.rec.feature(M.rec.alignCrop(img, f)).flatten()
    return (feat / (np.linalg.norm(feat) + 1e-9)).astype(np.float32), ""


# ------------------------------------------------------------------ encrypted profiles
def _key():
    if not os.path.exists(KEY_FILE):
        os.makedirs(DATA, exist_ok=True)
        fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600); os.write(fd, secrets.token_bytes(32)); os.close(fd)
    return open(KEY_FILE, "rb").read()


def _pfile(uid): return os.path.join(PROF_DIR, hashlib.sha256(uid.encode()).hexdigest()[:24] + ".enc")


PLOCK = threading.Lock()


def pload(uid):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    p = _pfile(uid)
    if not os.path.exists(p): return {"voice": [], "voice_adapt": [], "face": [], "updated": None}
    b = open(p, "rb").read()
    if b[:6] != b"EARS1\n": raise ValueError("unknown profile format")
    return json.loads(AESGCM(_key()).decrypt(b[6:18], b[18:], uid.encode()))


def psave(uid, d):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    os.makedirs(PROF_DIR, mode=0o700, exist_ok=True)
    d["updated"] = time.strftime("%F %T")
    n = secrets.token_bytes(12)
    b = b"EARS1\n" + n + AESGCM(_key()).encrypt(n, json.dumps(d).encode(), uid.encode())
    tmp = _pfile(uid) + ".tmp"
    with open(tmp, "wb") as f: f.write(b)
    os.chmod(tmp, 0o600); os.replace(tmp, _pfile(uid))


def score(emb, samples):
    if not samples: return None
    S = np.array(samples, dtype=np.float32)
    sims = S @ emb
    c = S.mean(0); c /= np.linalg.norm(c) + 1e-9
    top = np.sort(sims)[-3:].mean()
    return float(0.5 * float(c @ emb) + 0.5 * top)


WHO = {}          # user name (lower) -> {"voice": {...}, "face": {...}, "text": {...}}


def who_set(u, **kw):
    w = WHO.setdefault(u["name"].lower(), {})
    for k, v in kw.items(): w[k] = dict(v, at=time.time()) if isinstance(v, dict) else v


def identify_voice(u, audio):
    if len(audio) < SR * 1.0: return {"label": "too short", "score": None}
    with PLOCK: d = pload(u["id"])
    if not d["voice"]: return {"label": "not taught yet", "score": None}
    e = voice_embedding(audio)
    s = score(e, d["voice"] + d["voice_adapt"])
    label = "owner" if s >= VOICE_MATCH else "unsure" if s >= VOICE_MAYBE else "someone else"
    if s >= 0.60 and len(audio) >= SR * 2:                  # learn how the owner sounds over time (mics, rooms, mornings)
        with PLOCK:
            d = pload(u["id"]); d["voice_adapt"] = (d["voice_adapt"] + [e.tolist()])[-40:]; psave(u["id"], d)
    return {"label": label, "score": round(s, 3)}


# ------------------------------------------------------------------ auth (the signed-in Open WebUI user)
_tok = {}


def owui_user(auth):
    if not auth.startswith("Bearer ") or len(auth) > 4096: return None
    h = hashlib.sha256(auth.encode()).hexdigest(); c = _tok.get(h)
    if c and c[0] > time.time(): return c[1]
    try:
        req = urllib.request.Request(OWUI + "/api/v1/auths/", headers={"Authorization": auth})
        with urllib.request.urlopen(req, timeout=5) as r: u = json.loads(r.read() or b"{}")
    except Exception: u = {}
    if not u.get("id"): return None
    u = {"id": u["id"], "name": u.get("name") or "owner", "role": u.get("role")}
    if len(_tok) > 200: _tok.clear()
    _tok[h] = (time.time() + 120, u); return u


def token_from_cookie(cookie):
    m = re.search(r"(?:^|;\s*)token=([^;]+)", cookie or "")
    return "Bearer " + m.group(1) if m else ""


# ------------------------------------------------------------------ HTTP
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a): pass

    def _json(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(b)

    def _raw(self, limit=25 * 2**20):
        n = int(self.headers.get("Content-Length", 0) or 0)
        if n > limit:
            self.close_connection = True; raise ValueError("too big")
        return self.rfile.read(n) if n else b""

    def _user(self):
        return owui_user(self.headers.get("Authorization", "") or token_from_cookie(self.headers.get("Cookie")))

    def do_GET(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path in ("/health", "/hud/ears/health"):
            return self._json(200 if M.w is not None else 503, {"ok": M.w is not None, "device": M.device})
        if u.path == "/who" and not self.headers.get("X-Forwarded-For"):      # the core, inside the stack; never via the proxy
            w = WHO.get(q.get("name", "").lower(), {})
            return self._json(200, {k: dict(v, ago=round(time.time() - v["at"])) for k, v in w.items() if isinstance(v, dict)})
        user = self._user()
        if not user: return self._json(401, {"error": "sign in"})
        if u.path == "/hud/ears/profile":
            with PLOCK: d = pload(user["id"])
            return self._json(200, {"voice_samples": len(d["voice"]), "voice_learned": len(d["voice_adapt"]), "face_samples": len(d["face"]),
                                    "updated": d["updated"], "device": M.device, "wake": NAME, "name": user["name"]})
        return self._json(404, {})

    def do_POST(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try: raw = self._raw()
        except Exception: return self._json(413, {"error": "too big"})
        user = self._user()
        if not user: return self._json(401, {"detail": "Not authenticated"})
        if M.w is None: return self._json(503, {"detail": "Ears is still loading"})
        try:
            if u.path == "/api/v1/audio/transcriptions":          # Open WebUI's microphone button
                ct = self.headers.get("Content-Type", "")
                msg = BytesParser(policy=policy.HTTP).parsebytes(b"Content-Type: " + ct.encode() + b"\r\n\r\n" + raw)
                part = next((p for p in msg.iter_parts() if p.get_param("name", header="content-disposition") == "file"), None)
                if part is None: return self._json(400, {"detail": "no file"})
                audio = decode(part.get_payload(decode=True))
                t0 = time.time(); text, lang = transcribe(audio)
                v = identify_voice(user, audio)
                who_set(user, voice=v, text={"text": text[:200]})
                log("mic %.1fs audio -> %.2fs, voice %s" % (len(audio) / SR, time.time() - t0, v["label"]))
                return self._json(200, {"text": text, "filename": part.get_filename() or "audio"})
            if u.path == "/hud/ears/listen":                        # wake word: one utterance from the HUD
                audio = decode(raw)
                t0 = time.time(); text, lang = transcribe(audio)
                m = WAKE.match(text)
                follow = q.get("follow") == "1"                      # the HUD already heard the name and waits for the request
                out = {"text": text, "wake": bool(m), "command": text[m.end():].strip() if m else (text if follow else ""),
                       "seconds": round(time.time() - t0, 2), "language": lang}
                if m or follow:
                    v = identify_voice(user, audio); out["voice"] = v; who_set(user, voice=v, text={"text": text[:200]})
                return self._json(200, out)
            if u.path == "/hud/ears/enroll/voice":
                audio = decode(raw)
                if len(audio) < SR * 2: return self._json(200, {"ok": False, "message": "Too short - read the whole sentence."})
                rms = float(np.sqrt(np.mean(audio ** 2)))
                if rms < 0.005: return self._json(200, {"ok": False, "message": "Too quiet - is the right microphone picked?"})
                text, _ = transcribe(audio); e = voice_embedding(audio)
                with PLOCK:
                    d = pload(user["id"]); d["voice"] = (d["voice"] + [e.tolist()])[-30:]; psave(user["id"], d)
                log("voice sample %d saved" % len(d["voice"]))
                return self._json(200, {"ok": True, "samples": len(d["voice"]), "heard": text})
            if u.path in ("/hud/ears/enroll/face", "/hud/ears/face"):
                f, why = face_feature(raw)
                if f is None: return self._json(200, {"ok": False, "message": why})
                with PLOCK:
                    d = pload(user["id"])
                    if u.path.endswith("enroll/face"):
                        d["face"] = (d["face"] + [f.tolist()])[-30:]; psave(user["id"], d)
                        log("face sample %d saved" % len(d["face"]))
                        return self._json(200, {"ok": True, "samples": len(d["face"])})
                if not d["face"]: return self._json(200, {"ok": False, "message": "face not taught yet"})
                s = float(np.max(np.array(d["face"]) @ f))
                r = {"label": "owner" if s >= FACE_MATCH else "someone else", "score": round(s, 3)}
                who_set(user, face=r)
                return self._json(200, dict(r, ok=True))
            if u.path == "/hud/ears/reset":
                what = q.get("what", "")
                with PLOCK:
                    d = pload(user["id"])
                    if what in ("voice", "all"): d["voice"], d["voice_adapt"] = [], []
                    if what in ("face", "all"): d["face"] = []
                    psave(user["id"], d)
                log("reset %s" % what)
                return self._json(200, {"ok": True})
        except Exception as e:
            log("error %s: %s" % (u.path, e))
            return self._json(500, {"detail": "Ears error: %s" % str(e)[:200]})
        return self._json(404, {})


if __name__ == "__main__":
    class Srv(ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request, client_address):       # a client hanging up early is normal: don't print a traceback
            if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
                super().handle_error(request, client_address)
    srv = Srv(("0.0.0.0", PORT), H)                         # inside the stack's network only; no port on the host
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log("listening on :%d, loading models (the first start downloads about %s)" % (PORT, "2 GB" if DEVICE == "cuda" else "600 MB"))
    try:
        M.load()
    except Exception as e:
        M.error = str(e); log("models failed to load: %s" % e); sys.exit(1)
    while True:
        time.sleep(3600)
