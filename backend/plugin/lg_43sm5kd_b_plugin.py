# """LG 43SM5KD-B commercial display control plugin."""
 
# import socket
# import time
 
# from .base import ManualPlatformPlugin
 
 
# class LG43SM5KDBPlugin(ManualPlatformPlugin):
#     """Control an LG 43SM5KD-B/BH display over its LG TCP control port."""
 
#     name = "lg_43sm5kd_b"
#     display_name = "LG 43SM5KD-B Display"
#     description = "LG 43SM5KD-B/BH commercial display (IP + Set ID) control"
#     supports_display_id = True
#     supports_port = False
#     default_port = 9761
#     SUPPORTED_MODELS = ["43SM5KD-B", "43SM5KD-BH", "43SM5KD"]
 
#     COMMANDS = {
#         "power_on": ("ka", "01"),
#         "power_off": ("ka", "00"),
#         "hdmi1": ("xb", "90"),
#         "hdmi2": ("xb", "91"),
#         "hdmi3": ("xb", "92"),
#         "hdmi4": ("xb", "93"),
#         "mute_on": ("ke", "01"),
#         "mute_off": ("ke", "00"),
#     }
 
#     QUERY_COMMANDS = {
#         "serial": "fy",
#         "sw_version": "fz",
#         "temperature": "dn",
#         "power": "ka",
#         "input": "xb",
#         "volume": "kf",
#         "mute": "ke",
#     }
 
#     def _parse_set_id(self, display_id):
#         try:
#             if display_id in (None, "", "00"):
#                 return 1
#             value = str(display_id).strip()
#             return int(value, 16) if value.lower().startswith("0x") else int(value)
#         except (TypeError, ValueError):
#             return 1
 
#     @staticmethod
#     def _build_cmd(command, set_id, value):
#         return f"{command} {set_id:02d} {value}\r".encode("ascii")
 
#     def _send_raw(self, ip, port, payload):
#         try:
#             with socket.create_connection((ip, int(port)), timeout=self.timeout) as sock:
#                 sock.sendall(payload)
#                 time.sleep(0.12)
#                 return sock.recv(256).decode("ascii", errors="ignore").strip()
#         except OSError:
#             return None
 
#     def _query(self, ip, port, set_id, command):
#         raw = self._send_raw(ip, port, self._build_cmd(command, set_id, "FF"))
#         if raw and "OK" in raw:
#             return raw.split("OK", 1)[1].replace("x", "").strip()
#         return None
 
#     def get_device_info(self, ip, port=9761, display_id=None):
#         set_id = self._parse_set_id(display_id)
#         serial = self._query(ip, port, set_id, self.QUERY_COMMANDS["serial"])
#         firmware = self._query(ip, port, set_id, self.QUERY_COMMANDS["sw_version"])
#         return {
#             "ip_address": ip,
#             "port": int(port or self.default_port),
#             "display_id": str(set_id),
#             "make": "LG",
#             "device_name": self.display_name,
#             "model": "43SM5KD-B",
#             "serial_number": serial,
#             "firmware": firmware,
#             "device_type": "Commercial Display",
#             "current_status": "Online" if serial or firmware else "Offline",
#         }
 
#     def send_command(self, ip, port=None, display_id=None, command=None):
#         if command not in self.COMMANDS:
#             return False, f"Unknown command: {command}"
#         set_id = self._parse_set_id(display_id)
#         cmd, value = self.COMMANDS[command]
#         raw = self._send_raw(ip, port or self.default_port, self._build_cmd(cmd, set_id, value))
#         if raw is None:
#             return False, "No response from display"
#         if "NG" in raw.upper():
#             return False, f"Display rejected command: {raw}"
#         return True, f"Command sent ({command})"
 
#     def query_status(self, ip, port=9761, display_id=None):
#         set_id = self._parse_set_id(display_id)
#         values = {key: self._query(ip, port, set_id, cmd) for key, cmd in self.QUERY_COMMANDS.items()}
#         input_names = {"90": "HDMI 1", "91": "HDMI 2", "92": "HDMI 3", "93": "HDMI 4"}
#         try:
#             volume = int(values["volume"], 16) if values["volume"] else None
#         except ValueError:
#             volume = None
#         try:
#             temperature = int(values["temperature"], 16) if values["temperature"] else None
#         except ValueError:
#             temperature = None
#         return {
#             "serial_number": values["serial"],
#             "firmware": values["sw_version"],
#             "power": "ON" if values["power"] and values["power"].endswith("1") else "OFF" if values["power"] else None,
#             "input": input_names.get(values["input"], values["input"]),
#             "volume": volume,
#             "mute": "ON" if values["mute"] and values["mute"].endswith("1") else "OFF" if values["mute"] else None,
#             "temperature_c": temperature,
#             "reachable": bool(values["serial"] or values["sw_version"] or values["power"]),
#         }
 
 
 
 
 
 
"""LG 43SM5KD-B commercial display control plugin."""
 
import json
import os
import socket
import re
import subprocess
import sys
import time
 
from .base import ManualPlatformPlugin
 
 
class LG43SM5KDBPlugin(ManualPlatformPlugin):
    """Control an LG 43SM5KD-B/BH display over its LG TCP control port."""
 
    name = "lg_43sm5kd_b"
    display_name = "LG 43SM5KD-B Display"
    description = "LG 43SM5KD-B/BH commercial display (IP + Set ID) control"
    supports_display_id = True
    supports_port = False
    default_port = 9761
    SUPPORTED_MODELS = ["43SM5KD-B", "43SM5KD-BH", "43SM5KD"]
    WOL_CACHE_PATH = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "config", "lg_wol_cache.json")
    )
 
    COMMANDS = {
        # Match LGstandalone.py: Power Off is a real power-off (ka 00),
        # while Screen Off uses screen mute (kd 01) and keeps Ethernet alive.
        "power_on": ("kd", "00"),
        "power_off": ("ka", "00"),
        "full_power_on": ("ka", "01"),
        "full_power_off": ("ka", "00"),
        # Screen Mute: picture/backlight off/on while the LG system and
        # Ethernet control service remain online.
        "screen_off": ("kd", "01"),
        "screen_on": ("kd", "00"),
        "hdmi1": ("xb", "90"),
        "hdmi2": ("xb", "91"),
        "hdmi3": ("xb", "92"),
        "hdmi4": ("xb", "93"),
        "component": ("xb", "40"),
        "rgb_pc": ("xb", "60"),
        "displayport": ("xb", "c0"),
        "mute_on": ("ke", "01"),
        "mute_off": ("ke", "00"),
        "aspect_4_3": ("kc", "01"), "aspect_16_9": ("kc", "02"),
        "aspect_zoom": ("kc", "04"), "aspect_just_scan": ("kc", "09"),
        "picture_vivid": ("dx", "00"), "picture_standard": ("dx", "01"),
        "picture_cinema": ("dx", "02"), "picture_sports": ("dx", "03"),
        "picture_game": ("dx", "04"), "picture_expert1": ("dx", "05"),
        "picture_expert2": ("dx", "06"), "picture_aps": ("dx", "08"),
        "picture_photos": ("dx", "09"),
        "sound_standard": ("dy", "01"), "sound_music": ("dy", "02"),
        "sound_cinema": ("dy", "03"), "sound_sports": ("dy", "04"),
        "sound_game": ("dy", "05"), "sound_news": ("dy", "07"),
        "energy_saving_off": ("jq", "00"), "energy_saving_minimum": ("jq", "01"),
        "energy_saving_medium": ("jq", "02"), "energy_saving_maximum": ("jq", "03"),
        "energy_saving_auto": ("jq", "04"),
        "energy_saving_screen_off": ("jq", "05"),
        "speaker_on": ("dv", "01"), "speaker_off": ("dv", "00"),
        "key_lock_on": ("km", "01"), "key_lock_off": ("km", "00"),
        "ir_unlock": ("tp", "00"), "ir_lock_except_power": ("tp", "01"),
        "ir_lock": ("tp", "02"),
        "local_key_unlock": ("to", "00"),
        "local_key_lock_except_power": ("to", "01"), "local_key_lock": ("to", "02"),
        "dpm_off": ("fj", "00"), "dpm_5s": ("fj", "01"),
        "dpm_10s": ("fj", "02"), "dpm_15s": ("fj", "03"),
        "dpm_1min": ("fj", "04"), "dpm_3min": ("fj", "05"),
        "dpm_5min": ("fj", "06"), "dpm_10min": ("fj", "07"),
        "wake_on_lan_on": ("fw", "01"), "wake_on_lan_off": ("fw", "00"),
        "no_signal_power_off_on": ("fg", "01"), "no_signal_power_off_off": ("fg", "00"),
        "auto_power_off_on": ("mn", "01"), "auto_power_off_off": ("mn", "00"),
        "power_on_status_last": ("tr", "00"),
        "power_on_status_standby": ("tr", "01"),
        "power_on_status_on": ("tr", "02"),
    }
 
    COMMAND_ALIASES = {
        "on": "power_on",
        "off": "power_off",
        "wake": "wake_on_lan",
        "wol": "wake_on_lan",
        "screen-off": "screen_off",
        "screen-on": "screen_on",
    }
 
    QUERY_COMMANDS = {
        "serial": "fy",
        "sw_version": "fz",
        "temperature": "dn",
        "power": "ka",
        "input": "xb",
        "volume": "kf",
        "mute": "ke",
        "screen": "kd",
        "contrast": "kg", "brightness": "kh", "sharpness": "kk",
        "color": "ki", "tint": "kj", "backlight": "mg",
        "aspect_ratio": "kc", "picture_mode": "dx", "sound_mode": "dy",
        "energy_saving": "jq", "speaker": "dv", "key_lock": "km",
        "ir_lock": "tp", "local_key_lock": "to", "dpm": "fj",
        "wake_on_lan": "fw", "no_signal_power_off": "fg",
        "auto_power_off": "mn", "power_on_status": "tr",
    }
 
    # Fields used by RMM sliders. Values are 0-100 decimal and are transmitted
    # as two-digit hexadecimal values required by LG's external-control API.
    RANGE_FIELDS = {
        "volume": "kf", "contrast": "kg", "brightness": "kh",
        "sharpness": "kk", "color": "ki", "tint": "kj",
        "backlight": "mg",
    }
 
    def _parse_set_id(self, display_id):
        try:
            if display_id in (None, "", "00"):
                return 1
            value = str(display_id).strip()
            return int(value, 16) if value.lower().startswith("0x") else int(value)
        except (TypeError, ValueError):
            return 1
 
    @staticmethod
    def _build_cmd(command, set_id, value):
        return f"{command} {set_id:02d} {value}\r".encode("ascii")
 
    def _send_raw(self, ip, port, payload):
        try:
            with socket.create_connection((ip, int(port)), timeout=self.timeout) as sock:
                sock.sendall(payload)
                time.sleep(0.12)
                return sock.recv(256).decode("ascii", errors="ignore").strip()
        except OSError:
            return None
 
    def _query(self, ip, port, set_id, command):
        raw = self._send_raw(ip, port, self._build_cmd(command, set_id, "FF"))
        if raw and "OK" in raw:
            return raw.split("OK", 1)[1].replace("x", "").strip()
        return None
 
    @staticmethod
    def _normalize_mac_address(value):
        """Return a colon-delimited MAC address, or ``None`` if invalid."""
        if not value:
            return None
        mac = "".join(char for char in str(value) if char.isalnum()).upper()
        if len(mac) != 12:
            return None
        try:
            bytes.fromhex(mac)
        except ValueError:
            return None
        return mac
 
    def _mac_address_from_arp(self, ip):
        """Look up the display's MAC from the Edge Collector's local ARP table."""
        command = ["arp", "-a", str(ip)] if sys.platform.startswith("win") else ["arp", "-n", str(ip)]
        try:
            output = subprocess.run(command, capture_output=True, text=True, timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        match = re.search(r"([0-9a-fA-F]{2}(?:[:-][0-9a-fA-F]{2}){5})", output)
        return self._normalize_mac_address(match.group(1)) if match else None
 
    def _cached_mac_address(self, ip):
        try:
            with open(self.WOL_CACHE_PATH, "r", encoding="utf-8") as cache_file:
                cache = json.load(cache_file)
            return self._normalize_mac_address((cache or {}).get(str(ip)))
        except (OSError, ValueError, TypeError):
            return None
 
    def _cache_mac_address(self, ip, mac):
        mac = self._normalize_mac_address(mac)
        if not mac:
            return
        try:
            os.makedirs(os.path.dirname(self.WOL_CACHE_PATH), exist_ok=True)
            cache = {}
            if os.path.exists(self.WOL_CACHE_PATH):
                with open(self.WOL_CACHE_PATH, "r", encoding="utf-8") as cache_file:
                    cache = json.load(cache_file) or {}
            cache[str(ip)] = mac
            with open(self.WOL_CACHE_PATH, "w", encoding="utf-8") as cache_file:
                json.dump(cache, cache_file, indent=2)
        except (OSError, ValueError, TypeError):
            pass
 
    def _wol_mac_address(self, ip):
        """Use a configured MAC first, then the local ARP table."""
        mac = (
            self.config.get("wol_mac_address")
            or self.config.get("mac_address")
            or self.config.get("mac")
        )
        resolved_mac = (
            self._normalize_mac_address(mac)
            or self._cached_mac_address(ip)
            or self._mac_address_from_arp(ip)
        )
        self._cache_mac_address(ip, resolved_mac)
        return resolved_mac
 
    @staticmethod
    def _default_broadcast_address(ip):
        """Use the local /24 broadcast address unless one is configured."""
        parts = str(ip).split(".")
        if len(parts) == 4 and all(part.isdigit() and 0 <= int(part) <= 255 for part in parts):
            return ".".join(parts[:3] + ["255"])
        return "255.255.255.255"
 
    def _wake_on_lan(self, ip):
        mac = self._wol_mac_address(ip)
        if not mac:
            return False, "Wake-on-LAN requires plugin_config.mac_address (or wol_mac_address)"
 
        packet = b"\xff" * 6 + bytes.fromhex(mac) * 16
        broadcast = self.config.get("wol_broadcast") or self._default_broadcast_address(ip)
        wol_port = int(self.config.get("wol_port") or 9)
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                sock.sendto(packet, (broadcast, wol_port))
                # Match the tested standalone tool: send both the subnet
                # broadcast and the limited broadcast for switches/VLANs that
                # handle one form but not the other.
                if broadcast != "255.255.255.255":
                    sock.sendto(packet, ("255.255.255.255", wol_port))
            return True, f"Wake-on-LAN packet sent to {mac} via {broadcast}:{wol_port}"
        except OSError as exc:
            return False, f"Wake-on-LAN failed: {exc}"
 
    def get_device_info(self, ip, port=9761, display_id=None):
        set_id = self._parse_set_id(display_id)
        serial = self._query(ip, port, set_id, self.QUERY_COMMANDS["serial"])
        firmware = self._query(ip, port, set_id, self.QUERY_COMMANDS["sw_version"])
        mac_address = self._mac_address_from_arp(ip)
        self._cache_mac_address(ip, mac_address)
        return {
            "ip_address": ip,
            "port": int(port or self.default_port),
            "display_id": str(set_id),
            "make": "LG",
            "device_name": self.display_name,
            "model": "43SM5KD-B",
            "serial_number": serial,
            "firmware": firmware,
            "mac_address": mac_address,
            "device_type": "Commercial Display",
            "current_status": "Online" if serial or firmware else "Offline",
        }
 
    def send_command(self, ip, port=None, display_id=None, command=None, params=None):
        command = self.COMMAND_ALIASES.get(str(command or "").lower(), command)
        # WOL is only for a display that has been fully powered off. The
        # ordinary panel power_on command is screen_on and uses TCP instead.
        if command == "wake_on_lan":
            return self._wake_on_lan(ip)
        if command not in self.COMMANDS:
            return False, f"Unknown command: {command}"
        set_id = self._parse_set_id(display_id)
        cmd, value = self.COMMANDS[command]
        raw = self._send_raw(ip, port or self.default_port, self._build_cmd(cmd, set_id, value))
        if raw is None:
            return False, "No response from display"
        if "NG" in raw.upper():
            return False, f"Display rejected command: {raw}"
        return True, f"Command sent ({command})"
 
    def set_value(self, ip, port=None, display_id=None, field=None, value=None):
        """Set an RMM slider field (0-100) on the display."""
        if field not in self.RANGE_FIELDS:
            return False, f"Unknown LG slider field: {field}"
        try:
            value = int(value)
        except (TypeError, ValueError):
            return False, f"Invalid {field} value: {value}"
        if not 0 <= value <= 100:
            return False, f"{field} must be between 0 and 100"
        set_id = self._parse_set_id(display_id)
        raw = self._send_raw(ip, port or self.default_port, self._build_cmd(self.RANGE_FIELDS[field], set_id, f"{value:02X}"))
        if raw is None:
            return False, "No response from display"
        if "NG" in raw.upper():
            return False, f"Display rejected {field}: {raw}"
        return True, f"Set {field} to {value}"
 
    def query_status(self, ip, port=9761, display_id=None):
        set_id = self._parse_set_id(display_id)
        values = {key: self._query(ip, port, set_id, cmd) for key, cmd in self.QUERY_COMMANDS.items()}
        input_names = {"90": "HDMI 1", "91": "HDMI 2", "92": "HDMI 3", "93": "HDMI 4"}
        try:
            volume = int(values["volume"], 16) if values["volume"] else None
        except ValueError:
            volume = None
        try:
            temperature = int(values["temperature"], 16) if values["temperature"] else None
        except ValueError:
            temperature = None
        def _int_value(name):
            try:
                return int(values[name], 16) if values[name] else None
            except ValueError:
                return None
        def _bool_value(name):
            return "ON" if values[name] and values[name].endswith("1") else "OFF" if values[name] else None
        return {
            "serial_number": values["serial"],
            "firmware": values["sw_version"],
            "power": "ON" if values["power"] and values["power"].endswith("1") else "OFF" if values["power"] else None,
            "input": input_names.get(values["input"], values["input"]),
            "volume": volume,
            "mute": "ON" if values["mute"] and values["mute"].endswith("1") else "OFF" if values["mute"] else None,
            "screen": "OFF" if values["screen"] and values["screen"].endswith("1") else "ON" if values["screen"] else None,
            "temperature_c": temperature,
            "brightness": _int_value("brightness"),
            "contrast": _int_value("contrast"),
            "sharpness": _int_value("sharpness"),
            "color": _int_value("color"),
            "tint": _int_value("tint"),
            "backlight": _int_value("backlight"),
            "picture_mode": values["picture_mode"],
            "sound_mode": values["sound_mode"],
            "aspect_ratio": values["aspect_ratio"],
            "energy_saving": values["energy_saving"],
            "speaker": _bool_value("speaker"),
            "wake_on_lan": _bool_value("wake_on_lan"),
            "screen_off": _bool_value("screen"),
            "dpm": values["dpm"],
            "power_on_status": values["power_on_status"],
            "auto_power_off": _bool_value("auto_power_off"),
            "no_signal_power_off": _bool_value("no_signal_power_off"),
            "reachable": bool(values["serial"] or values["sw_version"] or values["power"]),
        }
 
 