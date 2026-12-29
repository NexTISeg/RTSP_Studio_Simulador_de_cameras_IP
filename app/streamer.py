import os, json, time, hashlib, subprocess as sp
from functools import lru_cache
from common import *

procs, conv, last_cfg = {}, None, None
PUB = ENV["PUB_PASS"]
NOWIN = 0x08000000 if os.name == "nt" else 0

@lru_cache(256)
def probe(path, mtime):
    o = sp.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,pix_fmt,has_b_frames", "-of", "json", path], capture_output=True, timeout=30, creationflags=NOWIN).stdout
    st = json.loads(o or b"{}").get("streams") or []
    v = next((s for s in st if s.get("codec_type") == "video"), {})
    return dict(v, audio=any(s.get("codec_type") == "audio" for s in st))

def config(cams):
    users = [{"user": "publisher", "pass": PUB, "ips": ["127.0.0.1"],
              "permissions": [{"action": "publish"}, {"action": "read"}, {"action": "api"}]}]
    for c in cams:
        perms = [{"action": "read", "path": f"camera{c['id']}{s}"} for s in ("", "_sub")]
        users.append({"user": c["user"], "pass": dec(c["password"]), "permissions": perms} if c.get("auth_rtsp", c["auth"])
                     else {"user": "any", "permissions": perms})
    p = int(ENV["RTP_PORT"])
    return json.dumps({"logLevel": "info" if get("onvif_debug") == "1" else "warn", "api": True, "apiAddress": f"127.0.0.1:{ENV['API_PORT']}",
        "rtmp": False, "hls": True, "hlsAddress": f"127.0.0.1:{ENV.get('HLS_PORT', '18888')}", "webrtc": False, "srt": False,
        "rtspAddress": f":{RTSP_PORT}", "rtpAddress": f":{p}", "rtcpAddress": f":{p+1}",
        "multicastRTPPort": p+2, "multicastRTCPPort": p+3, "rtspAuthMethods": {"both": ["basic", "digest"], "basic": ["basic"], "digest": ["digest"]}.get(get("rtsp_auth", "basic"), ["basic"]),
        "authInternalUsers": users, "paths": {"all_others": {}}}, indent=1)

def source(src, res, fps, br, codec, audio):
    """Retorna o arquivo pronto para cópia direta; converte uma única vez se preciso."""
    global conv
    m = os.path.getmtime(src)
    i = probe(src, m)
    want = "hevc" if codec == "h265" else "h264"
    if not (res or fps or br) and src.lower().endswith((".mp4", ".mov", ".mkv")) and \
       i.get("codec_name") == want and i.get("pix_fmt") == "yuv420p" and not i.get("has_b_frames"):
        return src
    key = hashlib.md5(f"{src}{m}{res}{fps}{br}{codec}{audio}".encode()).hexdigest()
    out, bad = f"{DATA}/cache/{key}.mp4", f"{DATA}/cache/{key}.err"
    if os.path.exists(out): return out
    if os.path.exists(bad): raise RuntimeError("conversão falhou: " + open(bad).read()[-300:])
    if conv and conv[0].poll() is not None:
        p, tmp, dst, err = conv
        os.replace(tmp, dst) if p.returncode == 0 else os.replace(tmp + ".log", err)
        conv = None
    elif not conv:
        vf = (f"scale={res.replace('x', ':')}," if res else "scale=trunc(iw/2)*2:trunc(ih/2)*2,") + "format=yuv420p"
        rate = ["-b:v", f"{br}k", "-maxrate", f"{br}k", "-bufsize", f"{br*2}k"] if br else ["-crf", "23"]
        enc = ["-c:v", "libx265", "-preset", "veryfast", "-tag:v", "hvc1", "-x265-params", "bframes=0:keyint=50:log-level=error"] if codec == "h265" else \
              ["-c:v", "libx264", "-preset", "veryfast", "-bf", "0", "-force_key_frames", "expr:gte(t,n_forced*2)"]
        aud = ["-map", "0:a:0?", "-c:a", "aac", "-b:a", "64k"] if audio else ["-an"]
        tmp = out + ".tmp.mp4"
        cmd = [*(["nice"] if os.name != "nt" else []), "ffmpeg", "-v", "error", "-y", "-i", src, "-map", "0:v:0", *aud, "-vf", vf,
               *(["-r", str(fps)] if fps else []), *enc, *rate, tmp]
        conv = (sp.Popen(cmd, stderr=open(tmp + ".log", "w"), creationflags=NOWIN), tmp, out, bad)
        syslog("INFO", "streamer", f"convertendo vídeo {os.path.basename(src)} ({codec})")
    return None

def stop(path):
    p = procs.pop(path, None)
    if p:
        p["p"].terminate()
        try: p["p"].wait(3)
        except sp.TimeoutExpired: p["p"].kill()

def ensure(path, c, res, fps, br):
    src = f"{VIDEOS}/{c['video']}"
    codec, aud = c.get("codec", "h264"), bool(c.get("audio"))
    sig = (src, res, fps, br, c["restart"], codec, aud)
    cur = procs.get(path)
    if cur and cur["sig"] != sig: stop(path); cur = None
    log = f"{DATA}/logs/{path}.log"
    if cur:
        if cur["p"].poll() is None: return "running", ""
        if not cur.get("lg"): cur["lg"] = 1; syslog("ERROR", "streamer", f"{path}: ffmpeg encerrou (código {cur['p'].returncode}) {open(log).read()[-200:]}")
        if time.time() - cur["t"] < 5: return "erro", open(log).read()[-300:]
        procs.pop(path)
    f = source(src, res, fps, br, codec, aud)
    if not f: return "iniciando", ""
    ha = aud and probe(f, os.path.getmtime(f)).get("audio")
    cmd = ["ffmpeg", "-v", "error", "-re", "-fflags", "+genpts", "-stream_loop", "-1", "-i", f]
    if aud and not ha: cmd += ["-re", "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono"]
    cmd += ["-map", "0:v:0", "-c:v", "copy"] + (["-map", "0:a:0" if ha else "1:a:0", "-c:a", "aac", "-b:a", "64k"] if aud else ["-an"])
    cmd += ["-f", "rtsp", "-rtsp_transport", "tcp", f"rtsp://publisher:{PUB}@127.0.0.1:{RTSP_PORT}/{path}"]
    procs[path] = {"p": sp.Popen(cmd, stderr=open(log, "w"), creationflags=NOWIN), "sig": sig, "t": time.time()}
    syslog("INFO", "streamer", f"{path}: transmissão iniciada")
    return "iniciando", ""

def faulted(c):
    now, d = time.time(), get(f"down:{c['id']}")
    if d and now < float(d): return True
    ev, dur = c.get("fault_every", 0), c.get("fault_dur", 0)
    return bool(ev and dur and now % (ev * 60 + dur) >= ev * 60)

syslog("INFO", "streamer", "serviço de vídeo iniciado")
while True:
    try:
        cams = cameras()
        cfg = config(cams)
        if cfg != last_cfg:
            with open(os.open(f"{DATA}/mediamtx.yml", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f: f.write(cfg)
            last_cfg = cfg; syslog("INFO", "streamer", "configuração do servidor RTSP atualizada")
        wanted = set()
        for c in cams:
            state, err = "offline", ""
            if c["enabled"]:
                if faulted(c): err = "Falha simulada"
                else:
                    streams = [(f"camera{c['id']}", c["resolution"], c["fps"], c["bitrate"])]
                    if c["sub"]: streams.append((f"camera{c['id']}_sub", c["sub_resolution"], c["sub_fps"], c["sub_bitrate"]))
                    for path, *opt in streams:
                        wanted.add(path)
                        try: s, e = ensure(path, c, *opt)
                        except Exception as ex: s, e = "erro", str(ex)
                        if path.endswith("_sub"):
                            if s == "erro": err = err or "sub: " + e
                        else: state, err = s, e
            if (state, err) != (c["status"], c["error"]):
                q("UPDATE cam SET status=?, error=? WHERE id=?", state, err, c["id"])
                syslog("ERROR" if state == "erro" else "INFO", "streamer", f"camera{c['id']} ({c['name']}): {state}" + (f" - {err[:150]}" if err else ""))
        for path in set(procs) - wanted: stop(path)
        put("hb_streamer", time.time())
    except Exception as e: syslog("ERROR", "streamer", e)
    time.sleep(2)
