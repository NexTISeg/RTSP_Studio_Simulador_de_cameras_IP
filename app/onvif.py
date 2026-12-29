import re, time, base64, hashlib, socket, struct, threading, uuid, random, os, subprocess
from collections import deque
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from xml.sax.saxutils import escape
from common import *

CAMS, servers = {}, {}
NS = ('xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:tds="http://www.onvif.org/ver10/device/wsdl" '
      'xmlns:trt="http://www.onvif.org/ver10/media/wsdl" xmlns:tt="http://www.onvif.org/ver10/schema" '
      'xmlns:ter="http://www.onvif.org/ver10/error" xmlns:tev="http://www.onvif.org/ver10/events/wsdl" xmlns:wsnt="http://docs.oasis-open.org/wsn/b-2" xmlns:wsa="http://www.w3.org/2005/08/addressing" xmlns:wstop="http://docs.oasis-open.org/wsn/t-1" xmlns:tns1="http://www.onvif.org/ver10/topics" xmlns:xs="http://www.w3.org/2001/XMLSchema"')
EV, SUBS, NEXT, SEEN, SEQ, START = {}, {}, {}, {}, [0], time.time()
PREAUTH = {"GetSystemDateAndTime", "GetCapabilities", "GetServices", "GetServiceCapabilities", "GetScopes", "GetEventProperties"}
EMPTY_TRT = {"GetAudioSources", "GetAudioSourceConfigurations", "GetAudioEncoderConfigurations", "GetMetadataConfigurations", "GetVideoAnalyticsConfigurations", "GetCompatibleVideoAnalyticsConfigurations", "GetCompatibleMetadataConfigurations", "GetCompatibleAudioSourceConfigurations", "GetCompatibleAudioEncoderConfigurations", "GetOSDs"}
EMPTY_TDS = {"GetUsers", "GetRelayOutputs", "GetDPAddresses"}
iso = lambda s=0: datetime.fromtimestamp(time.time() + s, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
def fire(i):
    d = EV.setdefault(i, deque(maxlen=200)); SEQ[0] += 1; d.append((SEQ[0], time.time(), True))
    def off(): SEQ[0] += 1; d.append((SEQ[0], time.time(), False))
    threading.Timer(5, off).start()
def note(e):
    return ('<wsnt:NotificationMessage><wsnt:Topic Dialect="http://www.onvif.org/ver10/tev/topicExpression/ConcreteSet">tns1:RuleEngine/CellMotionDetector/Motion</wsnt:Topic><wsnt:Message>'
            f'<tt:Message UtcTime="{datetime.fromtimestamp(e[1], timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}" PropertyOperation="Changed"><tt:Source><tt:SimpleItem Name="VideoSourceConfigurationToken" Value="vsc"/>'
            '<tt:SimpleItem Name="VideoAnalyticsConfigurationToken" Value="vac"/><tt:SimpleItem Name="Rule" Value="MyMotionDetectorRule"/></tt:Source>'
            f'<tt:Data><tt:SimpleItem Name="IsMotion" Value="{"true" if e[2] else "false"}"/></tt:Data></tt:Message></wsnt:Message></wsnt:NotificationMessage>')
EVPROPS = ('<tev:TopicNamespaceLocation>http://www.onvif.org/onvif/ver10/topics/topicns.xml</tev:TopicNamespaceLocation><wsnt:FixedTopicSet>true</wsnt:FixedTopicSet>'
 '<wstop:TopicSet><tns1:RuleEngine><CellMotionDetector><Motion wstop:topic="true"><tt:MessageDescription IsProperty="true"><tt:Source><tt:SimpleItemDescription Name="VideoSourceConfigurationToken" Type="tt:ReferenceToken"/><tt:SimpleItemDescription Name="VideoAnalyticsConfigurationToken" Type="tt:ReferenceToken"/><tt:SimpleItemDescription Name="Rule" Type="xs:string"/></tt:Source><tt:Data><tt:SimpleItemDescription Name="IsMotion" Type="xs:boolean"/></tt:Data></tt:MessageDescription></Motion></CellMotionDetector></tns1:RuleEngine></wstop:TopicSet>'
 '<wsnt:TopicExpressionDialect>http://www.onvif.org/ver10/tev/topicExpression/ConcreteSet</wsnt:TopicExpressionDialect>'
 '<tev:MessageContentFilterDialect>http://www.onvif.org/ver10/tev/messageContentFilter/ItemFilter</tev:MessageContentFilterDialect><tev:MessageContentSchemaLocation>http://www.onvif.org/onvif/ver10/schema/onvif.xsd</tev:MessageContentSchemaLocation>')
def snapshot(c):
    src = f"{VIDEOS}/{c['video']}"
    try: out = f"{DATA}/cache/snap_{hashlib.md5((src + str(os.path.getmtime(src))).encode()).hexdigest()}.jpg"
    except OSError: return None
    for ss in ("1", "0"):
        if os.path.exists(out): break
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", ss, "-i", src, "-frames:v", "1", "-vf", "scale='min(1280,iw)':-2", out], timeout=30, creationflags=0x08000000 if os.name == "nt" else 0)
    return open(out, "rb").read() if os.path.exists(out) else None

env = lambda b: f'<?xml version="1.0" encoding="UTF-8"?><s:Envelope {NS}><s:Body>{b}</s:Body></s:Envelope>'
fault = lambda code, msg: env(f'<s:Fault><s:Code><s:Value>s:Sender</s:Value><s:Subcode><s:Value>ter:{code}</s:Value></s:Subcode></s:Code><s:Reason><s:Text xml:lang="en">{msg}</s:Text></s:Reason></s:Fault>')

def tag(x, name):
    m = re.search(rf'<(?:[\w-]+:)?{name}\b[^>]*>([^<]*)<', x)
    return m.group(1).strip() if m else ""

def authorized(c, x):
    if not c.get("auth_onvif", c["auth"]): return True
    pw, sent, nonce, created = dec(c["password"]), tag(x, "Password"), tag(x, "Nonce"), tag(x, "Created")
    if tag(x, "Username") != c["user"]: return False
    if "#PasswordDigest" not in x: return sent == pw
    try: return sent == base64.b64encode(hashlib.sha1(base64.b64decode(nonce) + created.encode() + pw.encode()).digest()).decode()
    except ValueError: return False

def size(c, sub):
    r = c["sub_resolution"] if sub else (c["resolution"] or c.get("src_resolution") or "1920x1080")
    return r.split("x")

def encoder(c, sub, el="tt:VideoEncoderConfiguration"):
    w, h = size(c, sub); n = "sub" if sub else "main"
    fps = (c["sub_fps"] if sub else c["fps"]) or c.get("src_fps") or 25
    br = (c["sub_bitrate"] if sub else c["bitrate"]) or 4096
    return (f'<{el} token="enc_{n}"><tt:Name>enc_{n}</tt:Name><tt:UseCount>1</tt:UseCount><tt:Encoding>{"H265" if c.get("codec") == "h265" else "H264"}</tt:Encoding>'
            f'<tt:Resolution><tt:Width>{w}</tt:Width><tt:Height>{h}</tt:Height></tt:Resolution><tt:Quality>5</tt:Quality>'
            f'<tt:RateControl><tt:FrameRateLimit>{fps}</tt:FrameRateLimit><tt:EncodingInterval>1</tt:EncodingInterval><tt:BitrateLimit>{br}</tt:BitrateLimit></tt:RateControl>'
            + (f'<tt:H264><tt:GovLength>{fps*2}</tt:GovLength><tt:H264Profile>Main</tt:H264Profile></tt:H264>' if c.get("codec") != "h265" else '') +
            '<tt:Multicast><tt:Address><tt:Type>IPv4</tt:Type><tt:IPv4Address>0.0.0.0</tt:IPv4Address></tt:Address><tt:Port>0</tt:Port><tt:TTL>1</tt:TTL><tt:AutoStart>false</tt:AutoStart></tt:Multicast>'
            f'<tt:SessionTimeout>PT60S</tt:SessionTimeout></{el}>')

def vsource(c, el="tt:VideoSourceConfiguration"):
    w, h = size(c, False)
    return f'<{el} token="vsc"><tt:Name>vsc</tt:Name><tt:UseCount>2</tt:UseCount><tt:SourceToken>vs</tt:SourceToken><tt:Bounds x="0" y="0" width="{w}" height="{h}"/></{el}>'

def profile(c, sub, el):
    n = "sub" if sub else "main"
    return f'<{el} token="{n}" fixed="true"><tt:Name>{n}</tt:Name>{vsource(c)}{encoder(c, sub)}</{el}>'

def scopes(c):
    name = re.sub(r"[^\w-]", "_", c["name"])
    return [f"onvif://www.onvif.org/{s}" for s in ("Profile/Streaming", "type/video_encoder", "type/Network_Video_Transmitter",
            f"name/{name}", f"hardware/{re.sub(r'[^\w-]', '_', c['model'])}")]

def handle(c, op, x, path):
    base = f"http://{ip()}:{ONVIF_BASE + c['id'] - 1}/onvif"
    media = "media" in path
    subs = [False, True] if c["sub"] else [False]
    ok = lambda body, p="tds": env(f"<{p}:{op}Response>{body}</{p}:{op}Response>")
    if op == "GetSystemDateAndTime":
        d = datetime.now(timezone.utc)
        return ok('<tds:SystemDateAndTime><tt:DateTimeType>NTP</tt:DateTimeType><tt:DaylightSavings>false</tt:DaylightSavings><tt:TimeZone><tt:TZ>UTC0</tt:TZ></tt:TimeZone>'
                  f'<tt:UTCDateTime><tt:Time><tt:Hour>{d.hour}</tt:Hour><tt:Minute>{d.minute}</tt:Minute><tt:Second>{d.second}</tt:Second></tt:Time><tt:Date><tt:Year>{d.year}</tt:Year><tt:Month>{d.month}</tt:Month><tt:Day>{d.day}</tt:Day></tt:Date></tt:UTCDateTime></tds:SystemDateAndTime>')
    if op not in PREAUTH and not authorized(c, x): return fault("NotAuthorized", "Sender not authorized")
    if op == "GetDeviceInformation":
        return ok("".join(f"<tds:{k}>{escape(str(v))}</tds:{k}>" for k, v in (("Manufacturer", c["manufacturer"]), ("Model", c["model"]),
                  ("FirmwareVersion", "1.0"), ("SerialNumber", c["serial"]), ("HardwareId", c["model"]))))
    if op == "GetCapabilities":
        return ok(f'<tds:Capabilities><tt:Device><tt:XAddr>{base}/device_service</tt:XAddr></tt:Device><tt:Media><tt:XAddr>{base}/media_service</tt:XAddr>'
                  '<tt:StreamingCapabilities><tt:RTPMulticast>false</tt:RTPMulticast><tt:RTP_TCP>true</tt:RTP_TCP><tt:RTP_RTSP_TCP>true</tt:RTP_RTSP_TCP></tt:StreamingCapabilities></tt:Media><tt:Events><tt:XAddr>{base}/events_service</tt:XAddr><tt:WSSubscriptionPolicySupport>false</tt:WSSubscriptionPolicySupport><tt:WSPullPointSupport>true</tt:WSPullPointSupport><tt:WSPausableSubscriptionManagerInterfaceSupport>false</tt:WSPausableSubscriptionManagerInterfaceSupport></tt:Events></tds:Capabilities>')
    if op == "GetServices":
        return ok("".join(f"<tds:Service><tds:Namespace>http://www.onvif.org/ver10/{n}/wsdl</tds:Namespace><tds:XAddr>{base}/{n}_service</tds:XAddr><tds:Version><tt:Major>2</tt:Major><tt:Minor>0</tt:Minor></tds:Version></tds:Service>" for n in ("device", "media", "events")))
    if op == "GetServiceCapabilities" and "events" in path: return ok('<tev:Capabilities WSPullPointSupport="true"/>', "tev")
    if op == "GetServiceCapabilities":
        return ok('<trt:Capabilities SnapshotUri="true"><trt:ProfileCapabilities MaximumNumberOfProfiles="2"/><trt:StreamingCapabilities RTP_TCP="true" RTP_RTSP_TCP="true"/></trt:Capabilities>', "trt") if media else ok('<tds:Capabilities><tds:Network/><tds:Security UsernameToken="true"/><tds:System/></tds:Capabilities>')
    if op == "GetScopes":
        return ok("".join(f"<tds:Scopes><tt:ScopeDef>Fixed</tt:ScopeDef><tt:ScopeItem>{s}</tt:ScopeItem></tds:Scopes>" for s in scopes(c)))
    if op == "GetHostname":
        return ok(f"<tds:HostnameInformation><tt:FromDHCP>false</tt:FromDHCP><tt:Name>camera{c['id']}</tt:Name></tds:HostnameInformation>")
    if op == "GetNetworkInterfaces":
        mac = "02:00:00:00:00:%02x" % c["id"]
        return ok(f'<tds:NetworkInterfaces token="eth0"><tt:Enabled>true</tt:Enabled><tt:Info><tt:Name>eth0</tt:Name><tt:HwAddress>{mac}</tt:HwAddress></tt:Info></tds:NetworkInterfaces>')
    sub = tag(x, "ProfileToken") == "sub" and c["sub"]
    if op == "GetProfiles": return ok("".join(profile(c, s, "trt:Profiles") for s in subs), "trt")
    if op == "GetProfile": return ok(profile(c, sub, "trt:Profile"), "trt")
    if op == "GetVideoSources":
        w, h = size(c, False)
        return ok(f'<trt:VideoSources token="vs"><tt:Framerate>{c["fps"] or 25}</tt:Framerate><tt:Resolution><tt:Width>{w}</tt:Width><tt:Height>{h}</tt:Height></tt:Resolution></trt:VideoSources>', "trt")
    if op == "GetVideoSourceConfigurations": return ok(vsource(c, "trt:Configurations"), "trt")
    if op == "GetVideoEncoderConfigurations": return ok("".join(encoder(c, s, "trt:Configurations") for s in subs), "trt")
    if op == "GetStreamUri":
        uri = f"rtsp://{ip()}:{RTSP_PORT}/camera{c['id']}{'_sub' if sub else ''}"
        return ok(f"<trt:MediaUri><tt:Uri>{uri}</tt:Uri><tt:InvalidAfterConnect>false</tt:InvalidAfterConnect><tt:InvalidAfterReboot>false</tt:InvalidAfterReboot><tt:Timeout>PT0S</tt:Timeout></trt:MediaUri>", "trt")
    if op == "GetSnapshotUri":
        return ok(f"<trt:MediaUri><tt:Uri>{base}/snapshot.jpg</tt:Uri><tt:InvalidAfterConnect>false</tt:InvalidAfterConnect><tt:InvalidAfterReboot>false</tt:InvalidAfterReboot><tt:Timeout>PT0S</tt:Timeout></trt:MediaUri>", "trt")
    if op == "GetVideoEncoderConfigurationOptions":
        w, h = size(c, False); k = "H265" if c.get("codec") == "h265" else "H264"
        return ok(f'<trt:Options><tt:QualityRange><tt:Min>1</tt:Min><tt:Max>10</tt:Max></tt:QualityRange><tt:{k}><tt:ResolutionsAvailable><tt:Width>{w}</tt:Width><tt:Height>{h}</tt:Height></tt:ResolutionsAvailable><tt:GovLengthRange><tt:Min>1</tt:Min><tt:Max>120</tt:Max></tt:GovLengthRange><tt:FrameRateRange><tt:Min>1</tt:Min><tt:Max>60</tt:Max></tt:FrameRateRange><tt:EncodingIntervalRange><tt:Min>1</tt:Min><tt:Max>1</tt:Max></tt:EncodingIntervalRange><tt:{k}ProfilesSupported>Main</tt:{k}ProfilesSupported></tt:{k}></trt:Options>', "trt")
    if op == "GetVideoSourceConfigurationOptions":
        w, h = size(c, False)
        return ok(f'<trt:Options><tt:BoundsRange><tt:XRange><tt:Min>0</tt:Min><tt:Max>0</tt:Max></tt:XRange><tt:YRange><tt:Min>0</tt:Min><tt:Max>0</tt:Max></tt:YRange><tt:WidthRange><tt:Min>{w}</tt:Min><tt:Max>{w}</tt:Max></tt:WidthRange><tt:HeightRange><tt:Min>{h}</tt:Min><tt:Max>{h}</tt:Max></tt:HeightRange></tt:BoundsRange><tt:VideoSourceTokensAvailable>vs</tt:VideoSourceTokensAvailable></trt:Options>', "trt")
    if op == "GetEventProperties": return ok(EVPROPS, "tev")
    if op == "CreatePullPointSubscription":
        tok = uuid.uuid4().hex; SUBS[tok] = {"cam": c["id"], "last": SEQ[0]}
        return ok(f'<tev:SubscriptionReference><wsa:Address>{base}/subscription/{tok}</wsa:Address></tev:SubscriptionReference><wsnt:CurrentTime>{iso()}</wsnt:CurrentTime><wsnt:TerminationTime>{iso(3600)}</wsnt:TerminationTime>', "tev")
    if "subscription" in path:
        tok = path.rsplit("/", 1)[-1]; s = SUBS.get(tok)
        if not s or s["cam"] != c["id"]: return fault("InvalidSubscription", "Unknown subscription")
        if op == "Unsubscribe": SUBS.pop(tok, None); return env("<wsnt:UnsubscribeResponse/>")
        if op == "Renew": return env(f"<wsnt:RenewResponse><wsnt:TerminationTime>{iso(3600)}</wsnt:TerminationTime><wsnt:CurrentTime>{iso()}</wsnt:CurrentTime></wsnt:RenewResponse>")
        if op == "SetSynchronizationPoint": return env("<tev:SetSynchronizationPointResponse/>")
        if op == "PullMessages":
            m = re.search(r"PT(?:(\d+)M)?(?:(\d+)S)?", tag(x, "Timeout"))
            end = time.time() + (min(30, int(m.group(1) or 0) * 60 + int(m.group(2) or 0)) if m else 5)
            lim = int(tag(x, "MessageLimit") or 10)
            while True:
                ev = [e for e in EV.get(c["id"], ()) if e[0] > s["last"]][:lim]
                if ev or time.time() >= end: break
                time.sleep(0.5)
            if ev: s["last"] = ev[-1][0]
            return env(f'<tev:PullMessagesResponse><tev:CurrentTime>{iso()}</tev:CurrentTime><tev:TerminationTime>{iso(3600)}</tev:TerminationTime>' + "".join(note(e) for e in ev) + '</tev:PullMessagesResponse>')
    if op == "GetVideoEncoderConfiguration": return ok(encoder(c, tag(x, "ConfigurationToken") == "enc_sub" and c["sub"], "trt:Configuration"), "trt")
    if op == "GetVideoSourceConfiguration": return ok(vsource(c, "trt:Configuration"), "trt")
    if op == "SetSystemDateAndTime": return ok("", "tds")
    if op in ("SetSynchronizationPoint", "SetVideoEncoderConfiguration"): return ok("", "trt")
    if op == "GetOSDOptions": return ok('<trt:OSDOptions><tt:MaximumNumberOfOSDs Total="0"/></trt:OSDOptions>', "trt")
    if op == "GetCompatibleVideoEncoderConfigurations": return ok("".join(encoder(c, s, "trt:Configurations") for s in subs), "trt")
    if op == "GetCompatibleVideoSourceConfigurations": return ok(vsource(c, "trt:Configurations"), "trt")
    if op in EMPTY_TRT: return ok("", "trt")
    if op in EMPTY_TDS: return ok("", "tds")
    return fault("ActionNotSupported", "Not implemented")

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        c = CAMS.get(self.server.cam)
        if c and self.path.startswith("/onvif/device_service"):
            b = b"RTSP Studio ONVIF"; self.send_response(200); self.send_header("Content-Type", "text/plain"); self.send_header("Content-Length", str(len(b))); self.end_headers(); return self.wfile.write(b)
        if not c or not self.path.startswith("/onvif/snapshot"):
            syslog("WARN", "onvif", f"camera{self.server.cam}: GET {self.path} não suportado (origem {self.client_address[0]})"); return self.send_error(404)
        if c.get("auth_onvif", c["auth"]):
            try: u, p = base64.b64decode(self.headers.get("Authorization", "")[6:]).decode().split(":", 1)
            except Exception: u = p = None
            if u != c["user"] or p != dec(c["password"]):
                self.send_response(401); self.send_header("WWW-Authenticate", 'Basic realm="camera"'); self.send_header("Content-Length", "0"); self.end_headers(); return
        b = snapshot(c)
        if not b: return self.send_error(503)
        self.send_response(200); self.send_header("Content-Type", "image/jpeg"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        c = CAMS.get(self.server.cam)
        if not c or n > 65536: return self.send_error(400)
        x = self.rfile.read(n).decode(errors="ignore")
        m = re.search(r'<(?:[\w-]+:)?Body\b[^>]*>\s*<(?:[\w-]+:)?(\w+)', x)
        op = m.group(1) if m else ""
        r = handle(c, op, x, self.path)
        st = "NotAuthorized" if "ter:NotAuthorized" in r else "ActionNotSupported" if "ter:ActionNotSupported" in r else "ok"
        if (st != "ok" and not (st == "NotAuthorized" and not tag(x, "Username"))) or get("onvif_debug") == "1":
            u = tag(x, 'Username')
            why = "" if st != "NotAuthorized" else ("sem credenciais" if not u else "usuário diferente do cadastrado na câmera (esperado: " + c["user"] + ")" if u != c["user"] else "senha incorreta ou digest inválido")
            syslog("WARN" if st != "ok" else "INFO", "onvif", f"camera{c['id']} {op or '?'} -> {st} (usuário recebido: {u or 'nenhum'}; origem {self.client_address[0]})" + (f"; motivo: {why}" if why else ""))
        b = r.encode()
        self.send_response(400 if "<s:Fault>" in r else 200)
        self.send_header("Content-Type", "application/soap+xml; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)

def discovery():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("", 3702))
    joined = None
    s.settimeout(5)
    while True:
        try:
            if ip() != joined:
                s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, struct.pack("4s4s", socket.inet_aton("239.255.255.250"), socket.inet_aton(ip())))
                joined = ip()
            data, addr = s.recvfrom(65535)
            x = data.decode(errors="ignore")
            if "discovery/Probe<" not in x.replace(" ", ""): continue
            mid = escape(tag(x, "MessageID"))
            for c in list(CAMS.values()):
                if not c["enabled"]: continue
                r = ('<?xml version="1.0" encoding="UTF-8"?><s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
                     'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" xmlns:dn="http://www.onvif.org/ver10/network/wsdl"><s:Header>'
                     f'<a:MessageID>urn:uuid:{uuid.uuid4()}</a:MessageID><a:RelatesTo>{mid}</a:RelatesTo><a:To>http://schemas.xmlsoap.org/ws/2004/08/addressing/role/anonymous</a:To>'
                     '<a:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/ProbeMatches</a:Action></s:Header><s:Body><d:ProbeMatches><d:ProbeMatch>'
                     f'<a:EndpointReference><a:Address>urn:uuid:{c["uuid"]}</a:Address></a:EndpointReference><d:Types>dn:NetworkVideoTransmitter</d:Types>'
                     f'<d:Scopes>{" ".join(scopes(c))}</d:Scopes><d:XAddrs>http://{ip()}:{ONVIF_BASE+c["id"]-1}/onvif/device_service</d:XAddrs>'
                     '<d:MetadataVersion>1</d:MetadataVersion></d:ProbeMatch></d:ProbeMatches></s:Body></s:Envelope>')
                s.sendto(r.encode(), addr)
        except socket.timeout: pass
        except Exception as e: syslog("ERROR", "onvif", f"descoberta: {e}"); time.sleep(2)

syslog("INFO", "onvif", "serviço ONVIF iniciado")
threading.Thread(target=discovery, daemon=True).start()
while True:
    try:
        CAMS = {c["id"]: c for c in cameras()}
        for i, c in CAMS.items():
            if not c["enabled"]: NEXT.pop(i, None); continue
            t = get(f"trig:{i}")
            if t and float(t) > SEEN.get(i, START): SEEN[i] = float(t); fire(i)
            m, lo = c.get("ev_mode", "off"), c.get("ev_min", 30)
            if m == "off": NEXT.pop(i, None)
            elif time.time() >= NEXT.setdefault(i, time.time() + 1):
                fire(i); NEXT[i] = time.time() + (lo if m == "periodic" else random.uniform(lo, max(lo, c.get("ev_max", 120))))
        on = {i for i, c in CAMS.items() if c["enabled"]}
        for i in set(servers) - on:
            s = servers.pop(i); s.shutdown(); s.server_close(); syslog("INFO", "onvif", f"camera{i}: ONVIF desativado")
        for i in on - set(servers):
            try:
                s = ThreadingHTTPServer(("0.0.0.0", ONVIF_BASE + i - 1), H); s.cam = i
                threading.Thread(target=s.serve_forever, daemon=True).start(); servers[i] = s; syslog("INFO", "onvif", f"camera{i}: ONVIF ativo na porta {ONVIF_BASE + i - 1}")
            except OSError as e: syslog("ERROR", "onvif", f"camera{i}: {e}")
        put("hb_onvif", time.time())
    except Exception as e: syslog("ERROR", "onvif", e)
    time.sleep(2)
