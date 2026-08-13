"""
Manual Platform Plugin: PJLinkPlugin
--------------------------------------
Wraps the standalone PJLink raw-socket implementation into the same
plugin shape used by the other manual platform plugins (see
LG55EF5GLPlugin) so it can be dropped into the framework alongside them.
 
PJLink is a vendor-neutral standard, so a single plugin instance here
covers ANY PJLink-compliant projector (Epson, Panasonic, NEC, Sony,
Sharp, BenQ, Optoma, Christie, Hitachi/Maxell, Canon, etc.) - there's
no per-model command table to maintain the way there is for Samsung
MDC or LG's ASCII protocol.
 
ASSUMPTION ABOUT THE FRAMEWORK CONTRACT: PJLink has no "Set ID" concept
the way Samsung/LG serial protocols do - instead it has an optional
per-device PJLink password. This plugin does NOT set supports_display_id,
and instead exposes `supports_password = True` / `default_password`, and
every method takes a `password=""` kwarg in the position other plugins
put `display_id`. If your dispatcher only ever calls
`plugin.query_status(ip, port, display_id)` positionally, pass the
device's PJLink password (or a blank string / "JBMIAPJLINK" default,
per-site convention) as that third positional argument - it lands in
the same slot. Adjust the signatures below if your framework's
`ManualPlatformPlugin` base expects something more specific.
 
Protocol details (framing, class 1 vs class 2, auth handshake, ERR
codes) are unchanged from the standalone script - see the module
docstring there for the full protocol reference.
"""
 
import hashlib
import socket
import time
 
from .base import ManualPlatformPlugin
 
 
class PJLinkPlugin(ManualPlatformPlugin):
    """PJLink projector plugin (Class 1 + Class 2) with control support over TCP 4352."""
 
    name = "pjlink"
    display_name = "PJLink Projector"
    description = "Any PJLink-compliant projector (Class 1/2), monitoring + control over TCP 4352"
    supports_display_id = False
    supports_port = True
    supports_password = True
    default_port = 4352
    default_password = ""
    SUPPORTED_MODELS = ["Any PJLink Class 1 or Class 2 compliant projector"]
 
    COMMANDS = {
        "power_on":  {"description": "Power projector ON", "params": []},
        "power_off": {"description": "Power projector OFF", "params": []},
        "av_mute_on":  {"description": "Mute video + audio", "params": []},
        "av_mute_off": {"description": "Unmute video + audio", "params": []},
        "mute_on":  {"description": "Mute video + audio (alias)", "params": []},
        "mute_off": {"description": "Unmute video + audio (alias)", "params": []},
        "freeze_on":  {"description": "Freeze image", "params": []},
        "freeze_off": {"description": "Unfreeze image", "params": []},
        "speaker_volume_up":   {"description": "Increase speaker volume", "params": []},
        "speaker_volume_down": {"description": "Decrease speaker volume", "params": []},
        "mic_volume_up":   {"description": "Increase microphone volume", "params": []},
        "mic_volume_down": {"description": "Decrease microphone volume", "params": []},
        "input": {
            "description": "Switch input (e.g. RGB1, DIGITAL1, NETWORK1, or 'next'/'prev')",
            "params": [{"name": "value", "type": "str"}],
        },
    }
 
    TIMEOUT = 5.0
 
    # â”€â”€ Class 1 (all PJLink projectors) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    CLASS1_QUERY = {
        "power":        "POWR",
        "input":        "INPT",
        "av_mute":      "AVMT",
        "error_status": "ERST",
        "lamp":         "LAMP",
        "input_list":   "INST",
        "name":         "NAME",
        "manufacturer": "INF1",
        "product_name": "INF2",
        "other_info":   "INFO",
        "class":        "CLSS",
    }
 
    # â”€â”€ Class 2 (only on projectors that report CLSS=2) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    CLASS2_QUERY = {
        "serial_number":            "SNUM",
        "software_version":         "SVER",
        "input_resolution":         "IRES",
        "recommended_resolution":   "RRES",
        "filter_usage":             "FILT",
        "lamp_replacement_model":   "RLMP",
        "filter_replacement_model": "RFIL",
        "speaker_volume":           "SVOL",
        "mic_volume":               "MVOL",
        "freeze":                   "FREZ",
        "input_name":               "INNM",  # needs a per-input parameter, e.g. "?11"
    }
 
    # Commands that SET a value: name -> (class, command word)
    SET_COMMANDS = {
        "power":          (1, "POWR"),
        "input":          (1, "INPT"),
        "av_mute":        (1, "AVMT"),
        "freeze":         (2, "FREZ"),
        "speaker_volume": (2, "SVOL"),
        "mic_volume":     (2, "MVOL"),
    }
 
    POWER_MAP = {0: "OFF", 1: "ON", 2: "COOLING", 3: "WARMING_UP"}
    POWER_NAME_TO_CODE = {"OFF": 0, "ON": 1}
 
    # INPT param = [source type digit][source number digit]
    INPUT_SOURCE_TYPE = {"RGB": 1, "VIDEO": 2, "DIGITAL": 3, "STORAGE": 4, "NETWORK": 5}
    INPUT_TYPE_NAME = {v: k for k, v in INPUT_SOURCE_TYPE.items()}
 
    AVMT_MAP = {
        "11": "VIDEO_MUTE_ON", "21": "AUDIO_MUTE_ON", "31": "AV_MUTE_ON",
        "10": "VIDEO_MUTE_OFF", "20": "AUDIO_MUTE_OFF", "30": "AV_MUTE_OFF",
    }
    AVMT_NAME_TO_PARAM = {
        "VIDEO_ON": "11", "AUDIO_ON": "21", "ON": "31",
        "VIDEO_OFF": "10", "AUDIO_OFF": "20", "OFF": "30",
    }
 
    ERST_FIELDS = ["fan", "lamp", "temperature", "cover_open", "filter", "other"]
    ERST_LEVEL = {"0": "OK", "1": "WARNING", "2": "ERROR"}
 
    FREEZE_MAP = {"0": "OFF", "1": "ON"}
    FREEZE_NAME_TO_PARAM = {"ON": "1", "OFF": "0"}
 
    ERROR_CODES = {
        "ERR1": "undefined command",
        "ERR2": "out of parameter",
        "ERR3": "unavailable at this time (e.g. projector busy/warming up)",
        "ERR4": "projector/display failure",
        "ERRA": "authentication error (wrong password)",
    }
 
    DEBUG = False
 
    # â”€â”€ Low-level connection handling â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
 
    def _md5_digest(self, seed, password):
        return hashlib.md5((seed + password).encode("utf-8")).hexdigest()
 
    def _read_line(self, sock, timeout, terminator=b"\r"):
        buf = b""
        deadline = time.time() + timeout
        while time.time() < deadline:
            remaining = max(deadline - time.time(), 0.1)
            sock.settimeout(remaining)
            try:
                chunk = sock.recv(1)
            except socket.timeout:
                break
            if not chunk:
                break
            buf += chunk
            if buf.endswith(terminator):
                break
        return buf
 
    def _send_command(self, ip, port, class_num, command, param, password="", timeout=None):
        """
        Opens a fresh connection (PJLink requires a new auth handshake per
        connection - the seed changes every time), sends one command, and
        returns (ok, value_or_None, note).
        """
        timeout = timeout or self.TIMEOUT
        try:
            with socket.create_connection((ip, port), timeout=timeout) as sock:
                sock.settimeout(timeout)
                greeting = self._read_line(sock, timeout)
                if self.DEBUG:
                    print(f"    GREETING: {greeting!r}")
 
                if not greeting.startswith(b"PJLINK"):
                    return False, None, f"unexpected greeting (raw: {greeting!r}) - not a PJLink device?"
 
                greeting_text = greeting.decode("ascii", errors="replace").strip()
 
                # Some projectors reject the connection outright with a bare
                # "PJLINK ERRA\r" greeting instead of the normal handshake.
                if "ERRA" in greeting_text and not greeting_text.startswith(("PJLINK 0", "PJLINK 1")):
                    return False, None, (
                        "ERRA: authentication error at handshake - PJLink password "
                        "required/incorrect"
                    )
 
                prefix = ""
                if greeting.startswith(b"PJLINK 1"):
                    parts = greeting_text.split()
                    if len(parts) < 3:
                        return False, None, f"malformed auth greeting: {greeting!r}"
                    seed = parts[2]
                    prefix = self._md5_digest(seed, password)
                elif greeting.startswith(b"PJLINK 0"):
                    prefix = ""
                else:
                    return False, None, f"unrecognized greeting: {greeting!r}"
 
                wire_cmd = f"{prefix}%{class_num}{command} {param}\r"
                if self.DEBUG:
                    print(f"    -> {wire_cmd!r}")
                sock.sendall(wire_cmd.encode("ascii"))
 
                reply = self._read_line(sock, timeout)
                if self.DEBUG:
                    print(f"    <- {reply!r}")
 
                if not reply:
                    return False, None, "no reply (timeout)"
 
                text = reply.decode("ascii", errors="replace").strip()
 
                if "=" not in text:
                    if "ERRA" in text.upper():
                        return False, None, (
                            "ERRA: authentication error - PJLink password missing or incorrect"
                        )
                    return False, None, f"malformed reply: {text!r}"
 
                _, _, value = text.partition("=")
 
                if value in self.ERROR_CODES:
                    return False, None, f"{value}: {self.ERROR_CODES[value]}"
                return True, value, "ok"
 
        except (socket.timeout, ConnectionRefusedError, OSError) as e:
            return False, None, f"connection error: {e}"
 
    def _query(self, ip, port, class_num, command, password="", timeout=None):
        return self._send_command(ip, port, class_num, command, "?", password, timeout)
 
    # â”€â”€ Value formatting helpers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
 
    def _fmt_power(self, val):
        try:
            return self.POWER_MAP.get(int(val), val)
        except (TypeError, ValueError):
            return val
 
    def _fmt_input(self, val):
        if not val or len(val) < 2:
            return val
        try:
            t, n = int(val[0]), val[1]
            return f"{self.INPUT_TYPE_NAME.get(t, val[0])}{n}"
        except (TypeError, ValueError):
            return val
 
    def _fmt_avmt(self, val):
        return self.AVMT_MAP.get(val, val)
 
    def _fmt_erst(self, val):
        if not val or len(val) != 6:
            return val
        return {self.ERST_FIELDS[i]: self.ERST_LEVEL.get(val[i], val[i]) for i in range(6)}
 
    def _fmt_lamp(self, val):
        if not val:
            return val
        parts = val.split()
        lamps = []
        for i in range(0, len(parts) - 1, 2):
            hours, state = parts[i], parts[i + 1]
            lamps.append({"hours": hours, "on": state == "1"})
        return lamps if lamps else val
 
    def _fmt_freeze(self, val):
        return self.FREEZE_MAP.get(val, val)
 
    def _fmt_input_list(self, val):
        if not val:
            return val
        return [self._fmt_input(v) for v in val.split()]
 
    # â”€â”€ Set-value resolution â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
 
    def _resolve_set_param(self, field, raw_value):
        if field == "power":
            key = raw_value.strip().upper()
            if key in self.POWER_NAME_TO_CODE:
                return str(self.POWER_NAME_TO_CODE[key])
            raise ValueError(f"Unknown power value '{raw_value}'. Options: ON, OFF")
 
        if field == "input":
            key = raw_value.strip().upper()
            for type_name, type_digit in self.INPUT_SOURCE_TYPE.items():
                if key.startswith(type_name):
                    num = key[len(type_name):]
                    if num.isdigit() and 1 <= int(num) <= 9:
                        return f"{type_digit}{num}"
            raise ValueError(
                f"Unknown input '{raw_value}'. Format: <TYPE><NUMBER>, e.g. RGB1, "
                f"VIDEO2, DIGITAL1, STORAGE1, NETWORK1. Types: {', '.join(self.INPUT_SOURCE_TYPE)}"
            )
 
        if field == "av_mute":
            key = raw_value.strip().upper()
            if key in self.AVMT_NAME_TO_PARAM:
                return self.AVMT_NAME_TO_PARAM[key]
            raise ValueError(f"Unknown av_mute value '{raw_value}'. Options: {', '.join(self.AVMT_NAME_TO_PARAM)}")
 
        if field == "freeze":
            key = raw_value.strip().upper()
            if key in self.FREEZE_NAME_TO_PARAM:
                return self.FREEZE_NAME_TO_PARAM[key]
            raise ValueError(f"Unknown freeze value '{raw_value}'. Options: ON, OFF")
 
        if field in ("speaker_volume", "mic_volume"):
            key = raw_value.strip().upper()
            if key == "UP":
                return "1"
            if key == "DOWN":
                return "0"
            raise ValueError(f"Unknown {field} value '{raw_value}'. Options: UP, DOWN")
 
        raise ValueError(f"Unhandled settable field: {field}")
 
    def _resolve_input_cycle(self, ip, port, password, direction):
        ok, cur, note = self._query(ip, port, 1, self.CLASS1_QUERY["input"], password)
        if not ok:
            return False, None, f"could not read current input: {note}"
 
        ok, inst, note = self._query(ip, port, 1, self.CLASS1_QUERY["input_list"], password)
        if not ok:
            return False, None, f"could not read input list: {note}"
 
        codes = inst.split()
        if not codes:
            return False, None, "projector reported an empty input list"
 
        idx = codes.index(cur) if cur in codes else 0
        step = 1 if direction == "NEXT" else -1
        new_idx = (idx + step) % len(codes)
        return True, codes[new_idx], "ok"
 
    # â”€â”€ Public API (matches the shape of the other manual platform plugins) â”€
 
    def get_device_info(self, ip, port=4352, password=""):
        # PJLink authentication uses a password only. Keep username in the
        # shared config for UI compatibility, but it is not part of PJLink.
        if password in (None, "", "00"):
            password = self.config.get("password") or self.default_password
        port = port or self.default_port
 
        ok, name, _ = self._query(ip, port, 1, self.CLASS1_QUERY["manufacturer"], password)
        manufacturer = name if ok else None
        ok, product, _ = self._query(ip, port, 1, self.CLASS1_QUERY["product_name"], password)
        product_name = product if ok else None
        ok, dname, _ = self._query(ip, port, 1, self.CLASS1_QUERY["name"], password)
        device_name = dname if ok else None
 
        serial = None
        ok, cls_val, _ = self._query(ip, port, 1, self.CLASS1_QUERY["class"], password)
        if ok and cls_val and cls_val.strip() == "2":
            ok, serial_val, _ = self._query(ip, port, 2, self.CLASS2_QUERY["serial_number"], password)
            serial = serial_val if ok else None
 
        status = "Online" if (manufacturer or product_name or device_name) else "Offline"
 
        return {
            "ip_address": ip,
            "port": port,
            "make": manufacturer or "PJLink",
            "device_name": device_name or product_name or "PJLink Projector",
            "model": product_name,
            "serial_number": serial,
            "device_type": "PJLink Projector",
            "current_status": status,
        }
 
    def send_command(
        self, ip, port, password="", command=None, value=None,
        display_id=None, params=None, **kwargs
    ):
        """
        Discrete commands: power_on / power_off / mute_on / mute_off /
        freeze_on / freeze_off / speaker_volume_up / speaker_volume_down /
        mic_volume_up / mic_volume_down, plus "input" (requires `value`,
        e.g. "RGB1" / "DIGITAL2" / "next" / "prev") and "av_mute" (requires
        `value`, e.g. "video_on" / "off").
        """
        # The common dispatcher uses display_id as the third credential slot.
        # For PJLink, a non-default display_id is treated as the password.
        if display_id not in (None, "", "00"):
            password = display_id
        if password in (None, "", "00"):
            password = self.config.get("password") or self.default_password
        port = port or self.default_port
 
        if value is None and isinstance(params, dict):
            value = params.get("value")
 
        simple_map = {
            "power_on": ("power", "ON"),
            "power_off": ("power", "OFF"),
            "av_mute_on": ("av_mute", "ON"),
            "av_mute_off": ("av_mute", "OFF"),
            "mute_on": ("av_mute", "ON"),
            "mute_off": ("av_mute", "OFF"),
            "freeze_on": ("freeze", "ON"),
            "freeze_off": ("freeze", "OFF"),
            "speaker_volume_up": ("speaker_volume", "UP"),
            "speaker_volume_down": ("speaker_volume", "DOWN"),
            "mic_volume_up": ("mic_volume", "UP"),
            "mic_volume_down": ("mic_volume", "DOWN"),
        }
 
        unsupported_commands = {
            "speaker_mute_on", "speaker_mute_off",
            "mic_mute_on", "mic_mute_off",
        }
 
        if command in unsupported_commands:
            return False, (
                f"Command '{command}' is not available through PJLink. "
                "PJLink only defines AV mute (av_mute_on/off); this Epson "
                "does not support PJLink audio-only mute."
            )
 
        if command in simple_map:
            field, val = simple_map[command]
        elif command in ("input", "av_mute", "freeze", "speaker_volume", "mic_volume"):
            if value is None:
                return False, f"Command '{command}' requires a value"
            field, val = command, value
        else:
            return False, (
                f"Unknown command: {command}. Options: {', '.join(simple_map)}, "
                f"or 'input'/'av_mute'/'freeze'/'speaker_volume'/'mic_volume' with a value"
            )
 
        if field not in self.SET_COMMANDS:
            return False, f"Unknown settable field: {field}"
        class_num, cmd_word = self.SET_COMMANDS[field]
 
        if class_num == 2:
            ok, pj_class, note = self._query(
                ip, port, 1, self.CLASS1_QUERY["class"], password
            )
            if not ok or (pj_class or "").strip() != "2":
                detail = note if not ok else f"projector reports PJLink Class {pj_class}"
                return False, f"Command '{command}' requires PJLink Class 2: {detail}"
 
        if field == "input" and val.strip().upper() in ("NEXT", "PREV", "PREVIOUS"):
            direction = "NEXT" if val.strip().upper() == "NEXT" else "PREV"
            ok, param, note = self._resolve_input_cycle(ip, port, password, direction)
            if not ok:
                return False, f"Could not determine {direction.lower()} input: {note}"
            ok, _, note = self._send_command(ip, port, class_num, cmd_word, param, password)
            return ok, self._control_result("input", self._fmt_input(param), note)
 
        try:
            param = self._resolve_set_param(field, val)
        except ValueError as e:
            return False, str(e)
 
        if field == "input":
            ok, available, note = self._query(
                ip, port, 1, self.CLASS1_QUERY["input_list"], password
            )
            if not ok:
                return False, f"Could not verify the requested input: {note}"
            input_codes = (available or "").split()
            if param not in input_codes:
                return False, (
                    f"Input {self._fmt_input(param)} is not available on this "
                    f"projector. Available inputs: {', '.join(self._fmt_input(v) for v in input_codes) or 'none'}"
                )
 
        ok, _, note = self._send_command(ip, port, class_num, cmd_word, param, password)
        return ok, self._control_result(command, param, note)
 
    @staticmethod
    def _control_result(command, param, note):
        if note.startswith("ERR3"):
            return (
                f"{command} ({param}): {note}. The projector is busy or the "
                "function is unavailable for the current input/power state; "
                "wait until it is fully powered on and try again."
            )
        return f"{command} ({param}): {note}"
 
    def query_status(self, ip, port=4352, password="", display_id=None, **kwargs):
        if display_id not in (None, "", "00"):
            password = display_id
        if password in (None, "", "00"):
            password = self.config.get("password") or self.default_password
        port = port or self.default_port
        result = {}
 
        ok, val, note = self._query(ip, port, 1, self.CLASS1_QUERY["class"], password)
        pj_class = val.strip() if ok and val else "1"
        result["pjlink_class"] = pj_class if ok else note
 
        ok, val, note = self._query(ip, port, 1, self.CLASS1_QUERY["power"], password)
        result["power"] = self._fmt_power(val) if ok else note
 
        ok, val, note = self._query(ip, port, 1, self.CLASS1_QUERY["input"], password)
        result["input"] = self._fmt_input(val) if ok else note
 
        ok, val, note = self._query(ip, port, 1, self.CLASS1_QUERY["input_list"], password)
        result["available_inputs"] = self._fmt_input_list(val) if ok else note
 
        ok, val, note = self._query(ip, port, 1, self.CLASS1_QUERY["av_mute"], password)
        result["av_mute"] = self._fmt_avmt(val) if ok else note
 
        ok, val, note = self._query(ip, port, 1, self.CLASS1_QUERY["error_status"], password)
        result["error_status"] = self._fmt_erst(val) if ok else note
 
        ok, val, note = self._query(ip, port, 1, self.CLASS1_QUERY["lamp"], password)
        result["lamps"] = self._fmt_lamp(val) if ok else note
 
        ok, val, note = self._query(ip, port, 1, self.CLASS1_QUERY["name"], password)
        result["name"] = val if ok else note
 
        ok, val, note = self._query(ip, port, 1, self.CLASS1_QUERY["manufacturer"], password)
        result["manufacturer"] = val if ok else note
 
        ok, val, note = self._query(ip, port, 1, self.CLASS1_QUERY["product_name"], password)
        result["product_name"] = val if ok else note
 
        ok, val, note = self._query(ip, port, 1, self.CLASS1_QUERY["other_info"], password)
        result["other_info"] = val if ok else note
 
        if pj_class == "2":
            ok, val, note = self._query(ip, port, 2, self.CLASS2_QUERY["serial_number"], password)
            result["serial_number"] = val if ok else note
 
            ok, val, note = self._query(ip, port, 2, self.CLASS2_QUERY["software_version"], password)
            result["software_version"] = val if ok else note
 
            ok, val, note = self._query(ip, port, 2, self.CLASS2_QUERY["input_resolution"], password)
            result["input_resolution"] = val if ok else note
 
            ok, val, note = self._query(ip, port, 2, self.CLASS2_QUERY["recommended_resolution"], password)
            result["recommended_resolution"] = val if ok else note
 
            ok, val, note = self._query(ip, port, 2, self.CLASS2_QUERY["filter_usage"], password)
            result["filter_usage_hours"] = val if ok else note
 
            ok, val, note = self._query(ip, port, 2, self.CLASS2_QUERY["lamp_replacement_model"], password)
            result["lamp_replacement_model"] = val if ok else note
 
            ok, val, note = self._query(ip, port, 2, self.CLASS2_QUERY["filter_replacement_model"], password)
            result["filter_replacement_model"] = val if ok else note
 
            ok, val, note = self._query(ip, port, 2, self.CLASS2_QUERY["freeze"], password)
            result["freeze"] = self._fmt_freeze(val) if ok else note
 
            ok, val, note = self._query(ip, port, 2, self.CLASS2_QUERY["speaker_volume"], password)
            result["speaker_volume_level"] = val if ok else note
 
            ok, val, note = self._query(ip, port, 2, self.CLASS2_QUERY["mic_volume"], password)
            result["mic_volume_level"] = val if ok else note
 
            ok, raw_inst, note = self._query(ip, port, 1, self.CLASS1_QUERY["input_list"], password)
            if ok and raw_inst:
                input_names = {}
                for code in raw_inst.split():
                    ok2, name_val, _ = self._send_command(
                        ip, port, 2, self.CLASS2_QUERY["input_name"], f"?{code}", password
                    )
                    if ok2 and name_val:
                        input_names[self._fmt_input(code)] = name_val
                if input_names:
                    result["input_names"] = input_names
        else:
            result["_class2_note"] = "projector reports Class 1 only - class 2 fields skipped"
 
        result["reachable"] = bool(result.get("manufacturer") or result.get("product_name") or result.get("name"))
        return result
 
 