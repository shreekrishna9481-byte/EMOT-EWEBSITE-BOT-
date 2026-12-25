"""Free Fire voice music player (from JXE_MusicBOT)."""
import asyncio, os, time, random, struct, shutil, tempfile, json, socket
from typing import Any, Dict, Optional, Tuple, List

APP_ID = "FFD58FB4F76F648C2A5E21EBCFA3AAE81B4C9B7D97"
VOICE_DISPATCHERS = [("148.222.67.12", 6674), ("148.222.82.60", 6674)]
VOICE_UUID = "549d9699-0c7f-4b19-89c5-4f5b56ea9708"
UDP_TOKEN = 0x6050BE7E
UDP_HELLO_K = bytes.fromhex("e4060000")
UDP_SILENCE = b"\x48"


def _voice_device_id(region: str = "BD") -> str:
    reg = str(region or "BD").upper()
    return f"{APP_ID}{reg}"


def _vi(n: int) -> bytes:
    o = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        o.append(b | (0x80 if n else 0))
        if not n:
            return bytes(o)


def _vs(f: int, v) -> bytes:
    b = v.encode() if isinstance(v, str) else v
    return _vi((f << 3) | 2) + _vi(len(b)) + b


def _vn(f: int, v: int) -> bytes:
    return _vi(f << 3) + _vi(int(v))


def _voice_inner(cmd_type: int, device_id: str) -> bytes:
    return (
        _vn(1, cmd_type) + _vn(2, 11) + _vn(3, 1) + _vs(4, "samsung") + _vs(5, "14")
        + _vn(6, 562135118) + _vs(7, "armeabi-v7a") + _vs(8, "") + _vs(9, VOICE_UUID)
        + _vs(10, device_id[:42]) + _vs(11, "voice") + _vs(12, "SM-E135F")
        + _vn(13, 1) + _vs(14, "exynos850")
    )


def built_voice_server_packet(chat_id: str, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    inner = _voice_inner(17, device_id)
    body = _vs(1, f"{device_id}_{chat_id}") + _vs(2, inner) + _vn(3, 2) + _vs(4, "ie")
    return struct.pack(">I", len(body)) + body


def built_voice_auth_packet(chat_id: str, uid: int, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    inner = _voice_inner(7, device_id)
    body = (
        _vs(1, inner) + _vs(2, f"{device_id}_{chat_id}") + _vn(4, 5) + _vn(5, 1) + _vn(6, 1104)
        + _vn(7, 0) + _vn(8, 0) + _vn(10, 1) + _vs(11, str(uid)) + _vn(12, 0) + _vn(14, 0) + _vn(16, 1)
    )
    return struct.pack(">I", len(body)) + body


def built_voice_ping_packet(session: int, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    inner = _voice_inner(9, device_id)
    body = _vs(1, inner) + _vn(2, int(session))
    return struct.pack(">I", len(body)) + body


def built_voice_bin_packet(session: int, uid: int, chat_id: str, server_ip: str, port: int, stamp: int, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    s16 = lambda x: (lambda b: struct.pack(">H", len(b)) + b)(x.encode() if isinstance(x, str) else x)
    body = (
        bytes.fromhex("feffff7f04b50001")
        + s16(VOICE_UUID)
        + s16(device_id[:42])
        + s16(device_id[42:] + "_" + str(chat_id))
        + s16(str(uid))
        + b"\x00\x00\x00\x00"
        + struct.pack(">H", int(session))
        + s16("0.0.0.0")
        + s16(server_ip)
        + b"\x00\x00"
        + struct.pack(">H", int(port))
        + struct.pack(">I", stamp & 0xFFFFFFFF)
        + b"\x00\x00\x00\x00"
    )
    return struct.pack(">I", len(body)) + body


def built_voice_type30_packet(session: int, chat_id: str, value: int = 1073121296, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    inner = _voice_inner(0x1E, device_id)
    body = _vs(1, inner) + _vn(2, int(session)) + _vs(3, f"{device_id}_{chat_id}") + _vn(4, int(value))
    return struct.pack(">I", len(body)) + body


def built_voice_join_batch(session: int, uid: int, chat_id: str, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    frame = lambda b: struct.pack(">I", len(b)) + b
    session = int(session)
    pkt_a = frame(_vs(1, _voice_inner(0x18, device_id)) + _vn(2, session) + _vs(3, str(uid)) + _vn(4, 0) + _vn(5, 0))
    pkt_b = frame(_vs(1, _voice_inner(0x18, device_id)) + _vn(2, session) + _vs(3, str(uid)) + _vn(4, 1) + _vn(5, 0))
    pkt_c = frame(
        _vs(1, _voice_inner(0x23, device_id)) + _vn(2, session) + _vs(3, f"{device_id}_{chat_id}")
        + _vn(4, 0) + _vn(5, 2**64 - 1) + _vn(6, 1)
    )
    return pkt_a + pkt_b + pkt_c


def built_voice_all_packet(session: int, chat_id: str, region: str = "BD") -> bytes:
    device_id = _voice_device_id(region)
    body = _vs(1, _voice_inner(0x37, device_id)) + _vn(2, int(session)) + _vs(3, f"{device_id}_{chat_id}") + _vs(4, "all")
    return struct.pack(">I", len(body)) + body


def built_udp_hello(session: int, token: int = UDP_TOKEN) -> bytes:
    return bytes([0x71, 0, 0, 0]) + UDP_HELLO_K + struct.pack(">II", token, int(session))


def built_udp_audio(seq: int, ts: int, session: int, opus_frame: bytes, ssrc: int) -> bytes:
    return b"\x41\x6f" + struct.pack(">HIII", seq & 0xFFFF, ts & 0xFFFFFFFF, ssrc & 0xFFFFFFFF, int(session)) + opus_frame


async def opus_frames_from_file(path: str, bitrate: str = "24k") -> List[bytes]:
    if not os.path.exists(path):
        print(f"[AUDIO] File not found: {path}")
        return []
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-loglevel", "error", "-i", path, "-vn", "-ac", "1", "-ar", "48000",
        "-c:a", "libopus", "-application", "voip", "-frame_duration", "20",
        "-b:a", bitrate, "-cutoff", "8000", "-f", "ogg", "pipe:1",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    data, err = await proc.communicate()
    if proc.returncode != 0 or not data:
        print(f"[AUDIO] ffmpeg failed: {err.decode(errors='ignore')[:200]}")
        return []
    pk, cur, p = [], b"", 0
    while p + 27 <= len(data) and data[p:p + 4] == b"OggS":
        n = data[p + 26]
        seg = data[p + 27:p + 27 + n]
        q = p + 27 + n
        for l in seg:
            cur += data[q:q + l]
            q += l
            if l < 255:
                pk.append(cur)
                cur = b""
        p = q
    return pk[2:]


def _clean_track_title(raw: str, max_len: int = 26) -> str:
    """Shorten YouTube titles cleanly for Free Fire's narrow in-game chat box."""
    import re
    s = str(raw or "Unknown").strip()
    s = re.sub(r'["\'`]+', "", s)
    s = re.sub(r'\([^)]*(?:official|lyric|audio|video|hd|4k|8k|full\s*song|slowed|reverb|status)[^)]*\)', '', s, flags=re.I)
    s = re.sub(r'\[[^\]]*(?:official|lyric|audio|video|hd|4k|8k|full\s*song)[^\]]*\]', '', s, flags=re.I)
    if "|" in s:
        parts = [p.strip() for p in s.split("|") if p.strip()]
        ascii_parts = [p for p in parts if any("a" <= c.lower() <= "z" for c in p)]
        s = ascii_parts[0] if ascii_parts else parts[0]
    s = re.sub(r'\s+', ' ', s).strip(" -|/,.")
    if len(s) > max_len:
        cut = s[:max_len].rstrip(" -|/,(")
        if " " in cut and len(cut) > 12:
            cut = cut.rsplit(" ", 1)[0]
        s = cut.rstrip(" -|/,(")
    return s or "Track"


class VoiceUDP:
    def __init__(self, ip: str, port: int, session: int, idle_silence: bool = True):
        self.ip, self.port, self.session = ip, int(port), int(session)
        self.idle_silence = idle_silence
        self.ssrc = random.getrandbits(32)
        self.start_ts = random.randint(0x10000000, 0x3FFFFFFF)
        self.ts = self.start_ts
        self.seq = random.getrandbits(16)
        self.transport = None
        self.task = None
        self.hello_ev = asyncio.Event()
        self.rx_count = 0
        self.queue: List[bytes] = []
        self.stats = {}
        self.is_running = False

    def _rx(self, data: bytes):
        self.rx_count += 1
        if data[:1] == b"\x71":
            self.hello_ev.set()
            print(f"[UDP] RX hello echo OK ({len(data)}B)")
            return
        if len(data) >= 16 and data[0] == 0x41:
            ssrc, sess = struct.unpack(">II", data[8:16])
            if ssrc == self.ssrc or sess == self.session:
                return
            payload = data[16:]
            st = self.stats.setdefault(sess, [0, 0])
            st[0] += 1
            if len(payload) > 1:
                st[1] += 1
                if st[1] == 1:
                    print(f"[UDP] First SPEECH frame from session={sess} ssrc={ssrc:08x} ({len(payload)}B)")

    async def hello(self, tries: int = 3, wait: float = 1.0) -> bool:
        outer = self
        class _Proto(asyncio.DatagramProtocol):
            def datagram_received(self, data, addr):
                outer._rx(data)
        loop = asyncio.get_running_loop()
        self.transport, _ = await loop.create_datagram_endpoint(_Proto, remote_addr=(self.ip, self.port))
        for _ in range(tries):
            pkt = built_udp_hello(self.session)
            self.transport.sendto(pkt)
            print(f"[UDP] TX hello -> {self.ip}:{self.port}")
            try:
                await asyncio.wait_for(self.hello_ev.wait(), wait)
                return True
            except asyncio.TimeoutError:
                pass
        print("[UDP] Warning: hello echo timeout (UDP may still work)")
        return False

    def start_stream(self):
        if self.task is None:
            self.is_running = True
            self.task = asyncio.create_task(self._run())

    async def _run(self):
        nxt = time.monotonic()
        speech_tx = 0
        try:
            while self.is_running:
                if self.queue:
                    frame = self.queue.pop(0)
                    speech_tx += 1
                    if speech_tx % 250 == 1:
                        print(f"[UDP] TX speech frame #{speech_tx} ({len(frame)}B, q={len(self.queue)})")
                else:
                    frame = UDP_SILENCE if self.idle_silence else None
                if frame is not None and self.transport is not None:
                    self.transport.sendto(built_udp_audio(self.seq, self.ts, self.session, frame, self.ssrc))
                    self.seq = (self.seq + 1) & 0xFFFF
                self.ts = (self.ts + 960) & 0xFFFFFFFF
                nxt += 0.02
                d = nxt - time.monotonic()
                if d > 0:
                    await asyncio.sleep(d)
                else:
                    nxt = time.monotonic()
        except asyncio.CancelledError:
            pass
        finally:
            self.is_running = False

    def stop_audio(self):
        self.queue.clear()

    async def stop(self):
        self.is_running = False
        self.queue.clear()
        if self.task:
            self.task.cancel()
            try: await self.task
            except Exception: pass
            self.task = None
        if self.transport:
            self.transport.close()
            self.transport = None


async def send_voice_server(chat_id: str, region: str = "BD", timeout: float = 8.0) -> Optional[Dict]:
    def _decode(body: bytes):
        def _rv(d, p):
            r = s = 0
            while p < len(d):
                b = d[p]; p += 1
                r |= (b & 0x7F) << s
                if not (b & 0x80): return r, p
                s += 7
            raise ValueError("truncated varint")
        out, p = {}, 0
        while p < len(body):
            t, p = _rv(body, p)
            fn, wt = t >> 3, t & 7
            if wt == 0:
                v, p = _rv(body, p)
            elif wt == 2:
                l, p = _rv(body, p)
                v = body[p:p + l]; p += l
                try:
                    x = v.decode()
                    v = x if x.isprintable() else v
                except Exception:
                    pass
            else:
                raise ValueError(f"unsupported wire type {wt}")
            out[fn] = v
        return out

    pkt = built_voice_server_packet(chat_id, region)
    for host, port in VOICE_DISPATCHERS:
        writer = None
        try:
            print(f"[VOICE] Connecting dispatcher {host}:{port} | room={region}_{chat_id}")
            reader, writer = await asyncio.wait_for(asyncio.open_connection(host, int(port)), timeout)
            writer.write(pkt[:4]); await writer.drain()
            writer.write(pkt[4:]); await writer.drain()
            hdr = await asyncio.wait_for(reader.readexactly(4), timeout)
            n = struct.unpack(">I", hdr)[0]
            if n == 0 or n > 65535:
                continue
            body = await asyncio.wait_for(reader.readexactly(n), timeout)
            res = _decode(body)
            ip, prt = res.get(1), res.get(2)
            if isinstance(ip, str) and isinstance(prt, int):
                print(f"[VOICE] Redirect -> {ip}:{prt}")
                return res
        except Exception as e:
            print(f"[VOICE] Dispatcher {host}:{port} error: {e}")
        finally:
            if writer:
                writer.close()
                try: await writer.wait_closed()
                except Exception: pass
    return None


async def run_voice_session(bot, ip: str, port: int, chat_id: str, uid: int, audio_file: str = "s1.mp3", cleanup: bool = False, timeout: float = 8.0):
    region = str(getattr(bot, "region", "BD") or "BD").upper()

    def _rv(d, p):
        r = s = 0
        while p < len(d):
            b = d[p]; p += 1
            r |= (b & 0x7F) << s
            if not (b & 0x80): return r, p
            s += 7
        raise ValueError("truncated varint")

    def _decode(body):
        out, p = {}, 0
        while p < len(body):
            t, p = _rv(body, p)
            fn, wt = t >> 3, t & 7
            if wt == 0:
                v, p = _rv(body, p)
            elif wt == 2:
                l, p = _rv(body, p)
                raw = body[p:p + l]; p += l
                if not raw:
                    v = ""
                else:
                    try:
                        x = raw.decode()
                        if x.isprintable(): v = x
                        else: raise ValueError
                    except Exception:
                        try:
                            n = _decode(raw)
                            v = n if n else raw.hex()
                        except Exception:
                            v = raw.hex()
            else:
                raise ValueError(f"unsupported wire type {wt}")
            if fn in out:
                if not isinstance(out[fn], list):
                    out[fn] = [out[fn]]
                out[fn].append(v)
            else:
                out[fn] = v
        return out

    def _decode_bin(b):
        p = 8
        def s16():
            nonlocal p
            l = struct.unpack(">H", b[p:p + 2])[0]; p += 2
            v = b[p:p + l].decode(errors="ignore"); p += l
            return v
        d = {"type": "BIN", "uuid": s16(), "device42": s16(), "dev_chat": s16(), "uid": s16()}
        p += 4; d["session"] = struct.unpack(">H", b[p:p + 2])[0]; p += 2
        d["local_ip"] = s16(); d["server_ip"] = s16()
        p += 2; d["port"] = struct.unpack(">H", b[p:p + 2])[0]; p += 2
        d["stamp"] = struct.unpack(">I", b[p:p + 4])[0]
        return d

    async def rx(reader, t=None):
        t = t or timeout
        hdr = await asyncio.wait_for(reader.readexactly(4), t)
        n = struct.unpack(">I", hdr)[0]
        if n == 0 or n > 65535:
            raise ValueError(f"bad response length: {n}")
        body = await asyncio.wait_for(reader.readexactly(n), t)
        return _decode_bin(body) if body[:4] == b"\xfe\xff\xff\x7f" else _decode(body)

    async def tx(writer, pkt, name):
        writer.write(pkt[:4]); await writer.drain()
        writer.write(pkt[4:]); await writer.drain()
        print(f"[VOICE2] TX {name} ({len(pkt)}B)")

    now_stamp = lambda: int(time.time() * 1000) & 0xFFFFFFFF

    writer = None
    pump_task = None
    ping_task = None
    udp = None
    events = []

    try:
        print(f"[VOICE2] Connecting {ip}:{port} | chat_id={chat_id} | uid={uid}")
        reader, writer = await asyncio.wait_for(asyncio.open_connection(ip, int(port)), timeout)

        await tx(writer, built_voice_auth_packet(chat_id, uid, region), "AUTH(type 7)")
        auth = await rx(reader)
        st_obj = auth.get(1) if isinstance(auth.get(1), dict) else {}
        auth_status = st_obj.get(2)
        session = auth.get(3)
        udp_port = auth.get(2)
        if not isinstance(session, int) or not isinstance(udp_port, int):
            print(f"[VOICE2] Invalid AUTH response: {auth}")
            return
        print(f"[VOICE2] status={auth_status} session={session} udp_port={udp_port}")

        async def pump():
            try:
                while True:
                    try:
                        ev = await rx(reader, 30)
                    except asyncio.TimeoutError:
                        continue  # server is only quiet, keep playing
                    events.append(ev)
                    if isinstance(ev, dict):
                        if ev.get("type") == "BIN":
                            print(f"[VOICE2] RX Peer BIN uid={ev.get('uid')} sess={ev.get('session')} dev={ev.get('dev_chat')}")
                        else:
                            f1 = ev.get(1) if isinstance(ev.get(1), dict) else ev.get(1)
                            print(f"[VOICE2] RX TCP cmd={f1} keys={list(ev.keys())}")
            except asyncio.CancelledError:
                pass
            except asyncio.IncompleteReadError:
                print("[VOICE2] Server closed the TCP connection")
            except Exception as e:
                print(f"[VOICE2] Reader error: {e}")

        pump_task = asyncio.create_task(pump())

        def seen(typ):
            return any(isinstance(e, dict) and isinstance(e.get(1), dict) and e[1].get(1) == typ for e in events)

        async def wait_type(typ, t):
            end = time.time() + t
            while time.time() < end:
                if seen(typ): return True
                await asyncio.sleep(0.05)
            return False

        await tx(writer, built_voice_ping_packet(session, region), "PING(type 9)")
        await asyncio.sleep(0.1)
        await tx(writer, built_voice_bin_packet(session, uid, chat_id, ip, int(port), now_stamp(), region), "BIN(#8)")

        udp = VoiceUDP(ip, udp_port, session, idle_silence=True)
        await udp.hello()
        await asyncio.sleep(1.5)

        burst = (
            built_voice_type30_packet(session, chat_id, value=udp.start_ts, region=region)
            + built_voice_join_batch(session, uid, chat_id, region)
            + built_voice_all_packet(session, chat_id, region)
        )
        await tx(writer, burst, "0x1e + JOIN x3 + ALL")

        udp.start_stream()
        bot._active_voice_client = udp

        ok_1f = await wait_type(0x1F, 4.0)
        ok_24 = await wait_type(0x24, 4.0)
        ok_38 = await wait_type(0x38, 4.0)
        print(f"[VOICE2] Ready acks: 0x1f={ok_1f} 0x24={ok_24} 0x38={ok_38}")
        await tx(writer, built_voice_bin_packet(session, uid, chat_id, ip, int(port), now_stamp(), region), "BIN(#13)")

        if audio_file:
            await bot._play_file_into_udp(audio_file, cleanup=cleanup)

        print("[VOICE2] Voice active! Keep-alive PING running (5s).")

        async def ping_loop():
            try:
                while not writer.is_closing():
                    await asyncio.sleep(5)
                    await tx(writer, built_voice_ping_packet(session, region), "PING(type 9)")
            except asyncio.CancelledError:
                pass
            except Exception as e:
                print(f"[VOICE2] Ping error: {e}")

        ping_task = asyncio.create_task(ping_loop())
        while not pump_task.done():
            await asyncio.sleep(1)
        print("[VOICE2] Voice TCP connection closed by server.")

    except asyncio.CancelledError:
        pass
    except Exception as e:
        print(f"[VOICE2] Error: {e}")
    finally:
        if ping_task:
            ping_task.cancel()
        if udp:
            if bot._active_voice_client is udp:
                bot._active_voice_client = None
            await udp.stop()
        if pump_task:
            pump_task.cancel()
        if writer:
            writer.close()
            try: await writer.wait_closed()
            except Exception: pass
        bot.busy = False


def trigger_music_pipeline(bot, gvoice_room_id, gvoice_squad_id, audio_file="s1.mp3", cleanup=False):
    async def _run():
        region = str(getattr(bot, "region", "BD") or "BD").upper()
        chat_id = str(gvoice_room_id)
        for _pfx in ("VN_", "BB_", "IDC1_", f"{region}_"):
            if chat_id.startswith(_pfx):
                chat_id = chat_id[len(_pfx):]
                break
        res = await send_voice_server(chat_id, region)
        if not res or not isinstance(res.get(1), str) or not isinstance(res.get(2), int):
            print("[VOICE] Failed to get voice server redirect")
            bot.busy = False
            return
        await bot._stop_voice_session()
        bot._voice_task = asyncio.create_task(
            run_voice_session(bot, res[1], res[2], chat_id, bot.account_uid, audio_file=audio_file, cleanup=cleanup)
        )

    if bot._main_loop and bot._main_loop.is_running():
        asyncio.run_coroutine_threadsafe(_run(), bot._main_loop)
    else:
        asyncio.create_task(_run())


class ProtoBuf:
 def __init__(self, data):
  self.data = data

 def varint(self, buffer: bytes, pos: int = 0) -> Tuple[int, int]:
  result, shift = 0, 0
  while shift < 64 and pos < len(buffer):
   byte = buffer[pos]
   pos += 1
   result |= (byte & 0x7F) << shift
   if not (byte & 0x80):
    return result, pos
   shift += 7
  return result, pos

 def repeated(self, data: bytes) -> List[int]:
  pos, out = 0, []
  while pos < len(data):
   val, pos = self.varint(data, pos)
   out.append(val)
  return out

 def string(self, buffer: bytes, pos: int) -> Tuple[str, int]:
  length, pos = self.varint(buffer, pos)
  newpos = min(pos + length, len(buffer))
  value = buffer[pos:newpos]
  try: value = value.decode("utf-8")
  except: pass
  return value, newpos

 def fixed32(self, buffer: bytes, pos: int) -> Tuple[int, int]:
  return (struct.unpack("<I", buffer[pos:pos + 4])[0], pos + 4) if pos + 4 <= len(buffer) else (0, pos)

 def fixed64(self, buffer: bytes, pos: int) -> Tuple[int, int]:
  return (struct.unpack("<Q", buffer[pos:pos + 8])[0], pos + 8) if pos + 8 <= len(buffer) else (0, pos)

 def parse_field(self, buffer: bytes, pos: int) -> Tuple[int, Any, int]:
  if pos >= len(buffer): return 0, None, pos
  key, pos = self.varint(buffer, pos)
  field_number, wire_type = key >> 3, key & 0x7
  try:
   if wire_type == 0: value, pos = self.varint(buffer, pos)
   elif wire_type == 1: value, pos = self.fixed64(buffer, pos)
   elif wire_type == 2: value, pos = self.string(buffer, pos)
   elif wire_type == 5: value, pos = self.fixed32(buffer, pos)
   else: return field_number, None, pos
  except (struct.error, IndexError):
   return field_number, None, pos
  return field_number, value, pos

 def protobuf(self, buffer: Optional[bytes] = None, offset: int = 0) -> Dict[str, Any]:
  if buffer is None:
   buffer = self.data
  result = {}
  while offset < len(buffer):
   field_number, value, offset = self.parse_field(buffer, offset)
   if isinstance(value, bytes) and value:
    try:
     nested = self.protobuf(value)
     if nested: value = nested
    except: pass
   key = str(field_number)
   result.setdefault(key, []).append(value)
  return {k: v[0] if len(v) == 1 else v for k, v in result.items()}

 def fieldsRaw(self, buf: bytes, pos: int) -> Tuple[int, int, bytes, int, int]:
  start = pos
  key, pos = self.varint(buf, pos)
  num, wt = key >> 3, key & 0x7
  if wt == 0: _, end = self.varint(buf, pos)
  elif wt == 1: end = pos + 8
  elif wt == 2:
   length, lp = self.varint(buf, pos)
   end = lp + length
  elif wt == 5: end = pos + 4
  else: return num, wt, b'', pos, pos
  return num, wt, buf[start:end], pos, end

 def EXTRACT_FIELDS(self, fields: List[int], mode: str = "repeated") -> List:
  cur = self.data
  for depth, target in enumerate(fields):
   pos = 0; found = False
   if depth == len(fields) - 1:
    results = []
    while pos < len(cur):
     num, wt, raw, val_start, val_end = self.fieldsRaw(cur, pos)
     if num == target:
      if mode == "repeated":
       if wt == 0:
        val, _ = self.varint(cur, val_start)
        results.append(val)
       elif wt == 2:
        _, lp = self.varint(cur, val_start)
        packed = cur[lp:val_end]
        results += self.repeated(packed)
      elif mode == "bytes":
       if wt == 2:
        _, lp = self.varint(cur, val_start)
        results.append(cur[lp:val_end])
       else:
        results.append(cur[val_start:val_end])
     pos = val_end
    if len(results) == 0: return []
    if len(results) == 1: return results[0]
    return results
   else:
    while pos < len(cur):
     num, wt, raw, val_start, val_end = self.fieldsRaw(cur, pos)
     if num == target and wt == 2:
      _, lp = self.varint(cur, val_start)
      cur = cur[lp:val_end]
      found = True; break
     pos = val_end
    if not found: return []
  return []


def _normalize_local_track_name(value: str) -> str:
    """Normalize a requested title and an MP3 filename for local matching."""
    import unicodedata
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    value = os.path.splitext(os.path.basename(value))[0]
    return "".join(ch for ch in value if ch.isalnum())


def find_local_mp3(song: str, root: Optional[str] = None) -> Optional[str]:
    """Find an MP3 by title in the bot folder or its subfolders."""
    if root is None:
        root = os.path.dirname(os.path.abspath(__file__))
    wanted = _normalize_local_track_name(song)
    if not wanted:
        return None
    matches = []
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in {".git", "__pycache__", ".venv", "venv"}]
        for filename in names:
            if not filename.lower().endswith(".mp3"):
                continue
            full = os.path.join(base, filename)
            title = _normalize_local_track_name(filename)
            if title == wanted:
                return full
            if len(wanted) >= 3 and wanted in title:
                matches.append((abs(len(title) - len(wanted)), full))
    if matches:
        matches.sort(key=lambda item: (item[0], item[1].casefold()))
        return matches[0][1]
    return None


def download_youtube_audio(query: str, max_seconds: int = 600) -> Optional[Tuple[str, str]]:
    """Search YouTube and download the first result's audio. Returns (path, title)."""
    import yt_dlp
    folder = tempfile.mkdtemp(prefix="ffmusic_")
    opts = {
        "format": "bestaudio/best",
        "outtmpl": os.path.join(folder, "%(id)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 20,
        "match_filter": yt_dlp.utils.match_filter_func(f"!is_live & duration <= {max_seconds}"),
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"ytsearch1:{query}", download=True)
        entries = (info or {}).get("entries") or []
        files = [f for f in os.listdir(folder) if not f.endswith(".part")]
        if entries and files:
            return os.path.join(folder, files[0]), _clean_track_title(entries[0].get("title"))
    except Exception as e:
        print(f"[YOUTUBE] {e}")
    shutil.rmtree(folder, ignore_errors=True)
    return None


class MusicPlayer:
    def __init__(self):
        self.account_uid = 0
        self.region = "BD"
        self.room_id = None
        self.rank = 99
        self.busy = False
        self._active_voice_client = None
        self._voice_task = None
        self._main_loop = None
        # Only one requested track may own the outgoing audio queue at a time.
        self._play_lock = asyncio.Lock()
        self._current_track = None
        self._request_id = 0  # newest /play or /stop wins

    def on_squad_packet(self, packet: bytes, region, bot_uid):
        """Read the voice room id from a raw 0500 packet, the same way JXE does."""
        for header in range(3, 7):
            try:
                squad = ProtoBuf(packet[header:]).protobuf()["5"]
            except Exception:
                try:
                    squad = ProtoBuf(packet[header:]).protobuf()[5]
                except Exception:
                    continue
            if not isinstance(squad, dict):
                continue
            squad = {str(k): v for k, v in squad.items()}
            if not squad.get("1"):
                continue
            for rank, key in enumerate(("17", "14", "31", "33")):
                value = squad.get(key)
                if not isinstance(value, (str, int)):
                    continue
                room = str(value)
                for prefix in ("VN_", "BB_", "IDC1_"):
                    if room.startswith(prefix):
                        room = room[len(prefix):]
                        break
                # keep the first room found; only a better field may replace it
                if len(room) < 8 or not (room.isdigit() or "_" in room):
                    continue
                if rank < self.rank or (rank == 0 and room != self.room_id):
                    if self._voice_task and room != self.room_id:
                        self._voice_task.cancel()  # moved to another team
                    self.rank, self.room_id = rank, room
                    self.region, self.account_uid = region, int(bot_uid)
                    print(f"[MUSIC] Voice room: {room} (field {key})")
                    return
            return

    async def _stop_voice_session(self):
        if self._active_voice_client is not None:
            await self._active_voice_client.stop()
            self._active_voice_client = None
        if self._voice_task and not self._voice_task.done():
            self._voice_task.cancel()
            try:
                await self._voice_task
            except asyncio.CancelledError:
                pass
        self._voice_task = None

    async def _play_file_into_udp(self, audio_file, cleanup=False):
        # Clear the previous song first, so it stops immediately while the
        # replacement MP3 is being decoded. The lock prevents two /play
        # requests from interleaving their audio frames.
        async with self._play_lock:
            udp = self._active_voice_client
            if udp is None or not udp.is_running:
                return False
            udp.stop_audio()
            self._current_track = None
            try:
                frames = await opus_frames_from_file(audio_file)
                # The voice session may have ended while decoding.
                if not frames or self._active_voice_client is not udp or not udp.is_running:
                    return False
                udp.queue.clear()
                udp.queue.extend(frames)
                self._current_track = os.path.basename(audio_file)
                print(f"[MUSIC] Replaced previous track -> {self._current_track} ({len(frames) * 0.02:.0f}s)")
                return True
            finally:
                if cleanup:
                    shutil.rmtree(os.path.dirname(audio_file), ignore_errors=True)

    async def play(self, song="", notify=None):
        """Play a local MP3; if none matches, play it from YouTube."""
        song = str(song or "").strip()
        if not song:
            return "[FF0000]ব্যবহার: /play গানের নাম"
        if not self.room_id:
            return "[FF0000]আগে /join <code> দাও"

        # Search the project folder and every nested folder. The user only
        # needs to type the filename/title; ".mp3" and letter case are optional.
        local_path = find_local_mp3(song)
        self._request_id += 1
        request_id = self._request_id
        cleanup, label = False, ""
        if local_path:
            print(f"[MUSIC] Local MP3 matched: {os.path.basename(local_path)}")
        else:
            if notify:
                await notify("[FFFF00]YouTube থেকে গান খোঁজা হচ্ছে...")
            found = await asyncio.to_thread(download_youtube_audio, song)
            if request_id != self._request_id or not self.room_id:
                if found:
                    shutil.rmtree(os.path.dirname(found[0]), ignore_errors=True)
                return "[FFFF00]আগের অনুরোধ বাতিল"
            if not found:
                return "[FF0000]YouTube থেকে গান আনা যায়নি"
            local_path, title = found
            cleanup, label = True, f": {title}"
        self._main_loop = asyncio.get_running_loop()

        if self._active_voice_client is not None and self._active_voice_client.is_running:
            ok = await self._play_file_into_udp(local_path, cleanup=cleanup)
            return f"[00FF00]গান চালু হচ্ছে{label}" if ok else "[FF0000]গান চালানো যায়নি"

        self.busy = True
        trigger_music_pipeline(self, self.room_id, None, audio_file=local_path, cleanup=cleanup)
        return f"[00FF00]গান চালু হচ্ছে{label}"

    async def stop(self, leave=False):
        self._request_id += 1
        async with self._play_lock:
            if self._active_voice_client is not None:
                self._active_voice_client.stop_audio()
            self._current_track = None
        await self._stop_voice_session()
        self.busy = False
        if leave:
            self.room_id = None
            self.rank = 99


music = MusicPlayer()
