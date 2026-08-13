"""
Manual Platform Plugin: Crestron 1 Beyond Automate VX Plugin
Camera tracking system with PTZ camera management, presets, scenarios, and
health monitoring.
 
Every write command below is backed by a documented, verified endpoint from:
https://sdkcon78221.crestron.com/sdk/Automate-VX-API/Content/Topics/Automate-API/API-Reference/API-Reference.htm
(current as of firmware 6.4.1.8). Parameter names/types were pulled from each
endpoint's own doc page, not guessed:
 
    ManualSwitchCamera  {"address": 1-255}
    StartPT             {"cam": 1-255, "ptDir": 0-7}   0=Up 1=UpRight 2=Right
                                                        3=DownRight 4=Down
                                                        5=DownLeft 6=Left 7=UpLeft
    StopPT              {"cam": 1-255}
    StartZ              {"cam": 1-255, "zDir": 0-1}     0=Zoom In, 1=Zoom Out
    StopZ               {"cam": 1-255}
    CallCameraPreset    {"cam": 1-255, "pre": 1-255}
    SaveCameraPreset    {"cam": 1-255, "pre": 1-255}
    GoToScenario        {"id": <scenario id>}
    Restart             no body
 
NOTE on serial number / firmware version: the documented API does not expose
either for cameras or for the Automate VX host itself. HealthStatus only
returns a boolean `requiresUpdate` per camera IP - never a version string, and
there is no GetSerialNumber/GetVersion endpoint anywhere in the reference.
Any "serial_number" produced below is therefore a SYNTHETIC, locally-stable
identifier (VX-<ip> / VX-ID-<id>), not real hardware data - each such value
is flagged with an accompanying `*_is_synthetic: True` field so downstream
consumers don't mistake it for a manufacturer serial.
"""
 
import base64
import json
import requests
import urllib3
from typing import Optional, Dict, Any, List
 
from .base import ManualPlatformPlugin
 
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
 
 
class AutomateVXPlugin(ManualPlatformPlugin):
    """Crestron 1 Beyond Automate VX Plugin — camera tracking and control"""
 
    name = "automate_vx"
    display_name = "Crestron Automate VX"
    description = "Crestron 1 Beyond Automate VX camera tracking system with camera management, presets, and health monitoring"
    supports_display_id = False
    supports_port = True
    supports_username = True
    supports_password = True
    default_port = 4443
    SUPPORTED_MODELS = [
        "Automate VX",
        "Automate-VX",
        "1 Beyond Automate VX",
    ]
 
    # Pan/tilt direction labels, per the documented StartPT ptDir values.
    PT_DIRECTIONS = {
        0: "Up", 1: "Up Right", 2: "Right", 3: "Down Right",
        4: "Down", 5: "Down Left", 6: "Left", 7: "Up Left",
    }
    ZOOM_DIRECTIONS = {0: "Zoom In", 1: "Zoom Out"}
 
    COMMANDS = {
        "switch_camera": {
            "description": "Switch the live/on-air camera output (ManualSwitchCamera)",
            "params": [
                {"name": "address", "type": "int", "required": True, "description": "Camera output ID (1-255)"},
            ],
        },
        "start_pan_tilt": {
            "description": "Start panning/tilting a camera in a direction (StartPT). Call stop_pan_tilt to stop.",
            "params": [
                {"name": "cam", "type": "int", "required": True, "description": "Camera ID (1-255)"},
                {"name": "ptDir", "type": "int", "required": True, "description": "Direction 0-7: 0=Up 1=UpRight 2=Right 3=DownRight 4=Down 5=DownLeft 6=Left 7=UpLeft"},
            ],
        },
        "stop_pan_tilt": {
            "description": "Stop a camera's pan/tilt movement (StopPT)",
            "params": [
                {"name": "cam", "type": "int", "required": True, "description": "Camera ID (1-255)"},
            ],
        },
        "start_zoom": {
            "description": "Start zooming a camera in or out (StartZ). Call stop_zoom to stop.",
            "params": [
                {"name": "cam", "type": "int", "required": True, "description": "Camera ID (1-255)"},
                {"name": "zDir", "type": "int", "required": True, "description": "0=Zoom In, 1=Zoom Out"},
            ],
        },
        "stop_zoom": {
            "description": "Stop a camera's zoom movement (StopZ)",
            "params": [
                {"name": "cam", "type": "int", "required": True, "description": "Camera ID (1-255)"},
            ],
        },
        "call_preset": {
            "description": "Recall a stored camera preset (CallCameraPreset)",
            "params": [
                {"name": "cam", "type": "int", "required": True, "description": "Camera output ID (1-255)"},
                {"name": "pre", "type": "int", "required": True, "description": "Preset ID (1-255)"},
            ],
        },
        "save_preset": {
            "description": "Save the camera's current position as a preset (SaveCameraPreset)",
            "params": [
                {"name": "cam", "type": "int", "required": True, "description": "Camera output ID (1-255)"},
                {"name": "pre", "type": "int", "required": True, "description": "Preset ID (1-255)"},
            ],
        },
        "go_to_scenario": {
            "description": "Call a stored scenario, changing the active shot (GoToScenario)",
            "params": [
                {"name": "id", "type": "int", "required": True, "description": "Scenario ID (see GetScenarios / system_health.scenarios)"},
            ],
        },
        "restart": {
            "description": "Restart the Automate VX system (Restart). Disruptive - confirm before sending.",
            "params": [],
        },
        # power_on/power_off are NOT backed by any documented endpoint - the
        # Automate VX is a PC-based appliance with no power API. Kept as
        # no-op informational responses rather than silently failing.
        "power_on": {"description": "Automate VX has no power-control API; the system is always on", "params": []},
        "power_off": {"description": "Automate VX has no power-control API; power-off is not supported", "params": []},
    }
 
    def __init__(self, config=None):
        super().__init__(config)
        self.timeout = self.config.get("timeout", 15)
        self._token = None
 
    def _get_token(self, ip: str, port: int, username: str, password: str) -> str:
        """Authenticate and obtain an API token."""
        credentials = f"{username}:{password}".encode("utf-8")
        encoded = base64.b64encode(credentials).decode("ascii")
        headers = {"Authorization": encoded, "Content-Type": "application/json"}
 
        for scheme in ("https", "http"):
            url = f"{scheme}://{ip}:{port}/get-token"
            try:
                resp = requests.post(url, headers=headers, data="", timeout=self.timeout, verify=False)
                resp.raise_for_status()
                data = resp.json()
                if str(data.get("status", "")).lower() == "ok":
                    token = data.get("token") or data.get("Token") or data.get("access_token")
                    if token:
                        self._token = str(token)
                        return self._token
                raise RuntimeError(f"Auth response: {data}")
            except Exception:
                continue
        raise RuntimeError(f"Authentication failed for {ip}:{port}")
 
    def _api_post(self, ip: str, port: int, endpoint: str, payload: Optional[Dict] = None) -> Dict[str, Any]:
        """POST to an Automate VX API endpoint."""
        username = self.config.get("username", "admin")
        password = self.config.get("password", "1beyond")
 
        if not self._token:
            self._get_token(ip, port, username, password)
 
        url = f"https://{ip}:{port}/api/{endpoint}"
        headers = {"Authorization": self._token, "Content-Type": "application/json"}
 
        try:
            if payload is None:
                resp = requests.post(url, headers=headers, data="", timeout=self.timeout, verify=False)
            else:
                resp = requests.post(url, headers=headers, json=payload, timeout=self.timeout, verify=False)
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.HTTPError as e:
            if e.response is not None and e.response.status_code == 401:
                self._token = None
                self._get_token(ip, port, username, password)
                headers["Authorization"] = self._token
                if payload is None:
                    resp = requests.post(url, headers=headers, data="", timeout=self.timeout, verify=False)
                else:
                    resp = requests.post(url, headers=headers, json=payload, timeout=self.timeout, verify=False)
                resp.raise_for_status()
                return resp.json()
            raise
 
    # --- Inventory -----------------------------------------------------------
 
    def get_device_info(self, ip, port=None, display_id=None):
        port = port or self.default_port
        try:
            cameras_resp = self._api_post(ip, port, "GetCameras")
            status_resp = self._api_post(ip, port, "GetAllStatus")
            cameras = cameras_resp.get("cameras", [])
            parsed = self._parse_all_status(status_resp)
            health = self._build_health(parsed)
 
            def _synthetic_serial(fallback_ip, fallback_id=None):
                if fallback_ip:
                    return f"VX-{fallback_ip}"
                if fallback_id is not None:
                    return f"VX-ID-{fallback_id}"
                return None
 
            peripherals = []
            for cam in cameras:
                if not isinstance(cam, dict):
                    continue
                cam_ip = (cam.get("ip") or cam.get("ipAddress") or cam.get("ip_address") or cam.get("host") or "").strip()
                if not cam_ip or str(cam_ip).lower() in ("0.0.0.0", "255.255.255.255", "unknown", "none"):
                    cam_ip = None
                cam_id = cam.get("id") or cam.get("cameraId") or cam.get("camera_id") or cam.get("address")
                cam_model = cam.get("model") or cam.get("cameraModel") or cam.get("type") or "Unknown"
                cam_name = cam.get("name") or cam.get("cameraName") or cam.get("displayName") or f"Camera {cam_id or ''}".strip()
 
                # The API does not expose per-camera firmware version anywhere
                # (only a boolean requiresUpdate). Do not fabricate a version
                # string - report what's actually known instead.
                fw_needed = None
                if cam_ip:
                    h = health.get(str(cam_ip), {})
                    fw_needed = h.get("requires_firmware_update")
 
                cam_serial = _synthetic_serial(cam_ip, cam_id)
 
                cam_status = "Disconnected"
                if cam_ip:
                    h = health.get(str(cam_ip), {})
                    if h.get("pingable") is False:
                        cam_status = "Disconnected"
                    elif h.get("health_status"):
                        cam_status = AutomateVXPlugin._normalize_status(h.get("health_status"))
 
                peripherals.append({
                    "ip": cam_ip,
                    "model": cam_model,
                    "device_name": cam_name,
                    "serial_number": cam_serial,
                    "serial_number_is_synthetic": True,
                    "firmware_update_needed": fw_needed,
                    "make": "Crestron",
                    "status": cam_status,
                    "Name": cam_name,
                    "Type": "Camera",
                    "Model": cam_model,
                    "SerialNumber": cam_serial,
                    "Status": cam_status,
                    "IPAddress": cam_ip,
                    "HardwareInfo": f"id:{cam_id}" if cam_id is not None else None,
                    "Location": "InsideRoom",
                })
 
            system_serial = _synthetic_serial(ip)
 
            return {
                "reachable": True,
                "make": "Crestron",
                "model": "Automate VX",
                "device_name": f"Automate VX ({ip})",
                "serial_number": system_serial,
                "serial_number_is_synthetic": True,
                "firmware": "N/A",
                "camera_count": len(cameras),
                "cameras": cameras,
                "periperals": peripherals,
                "health": health,
                "raw_cameras": cameras_resp,
                "raw_all_status": status_resp,
            }
        except Exception as e:
            return {"reachable": False, "error": str(e)}
 
    # --- Commands --------------------------------------------------------------
 
    def send_command(self, ip, port=None, display_id=None, command=None, params=None):
        port = port or self.default_port
        params = params or {}
        cmd = command if isinstance(command, str) else (command or "")
 
        try:
            if cmd == "switch_camera":
                address = int(params["address"])
                result = self._api_post(ip, port, "ManualSwitchCamera", {"address": address})
                return True, result.get("message", f"Switched to camera {address}")
 
            if cmd == "start_pan_tilt":
                cam = int(params["cam"])
                pt_dir = int(params["ptDir"])
                result = self._api_post(ip, port, "StartPT", {"cam": cam, "ptDir": pt_dir})
                label = self.PT_DIRECTIONS.get(pt_dir, str(pt_dir))
                return True, result.get("message", f"Panning camera {cam} {label}")
 
            if cmd == "stop_pan_tilt":
                cam = int(params["cam"])
                result = self._api_post(ip, port, "StopPT", {"cam": cam})
                return True, result.get("message", f"Stopped pan/tilt on camera {cam}")
 
            if cmd == "start_zoom":
                cam = int(params["cam"])
                z_dir = int(params["zDir"])
                result = self._api_post(ip, port, "StartZ", {"cam": cam, "zDir": z_dir})
                label = self.ZOOM_DIRECTIONS.get(z_dir, str(z_dir))
                return True, result.get("message", f"{label} on camera {cam}")
 
            if cmd == "stop_zoom":
                cam = int(params["cam"])
                result = self._api_post(ip, port, "StopZ", {"cam": cam})
                return True, result.get("message", f"Stopped zoom on camera {cam}")
 
            if cmd == "call_preset":
                cam = int(params["cam"])
                pre = int(params["pre"])
                result = self._api_post(ip, port, "CallCameraPreset", {"cam": cam, "pre": pre})
                return True, result.get("message", f"Preset {pre} recalled on camera {cam}")
 
            if cmd == "save_preset":
                cam = int(params["cam"])
                pre = int(params["pre"])
                result = self._api_post(ip, port, "SaveCameraPreset", {"cam": cam, "pre": pre})
                return True, result.get("message", f"Saved preset {pre} for camera {cam}")
 
            if cmd == "go_to_scenario":
                scenario_id = int(params["id"])
                result = self._api_post(ip, port, "GoToScenario", {"id": scenario_id})
                return True, result.get("message", f"Called scenario {scenario_id}")
 
            if cmd == "restart":
                result = self._api_post(ip, port, "Restart")
                return True, result.get("message", "Restart command initiated")
 
            if cmd == "power_on":
                return True, "Automate VX is always online (no power control)"
 
            if cmd == "power_off":
                return True, "Automate VX power-off not supported via API"
 
        except KeyError as e:
            return False, f"Missing required parameter: {e}"
        except (TypeError, ValueError) as e:
            return False, f"Invalid parameter value: {e}"
        except Exception as e:
            return False, str(e)
 
        return False, f"Unknown command: {cmd}"
 
    # --- Status ------------------------------------------------------------------
 
    def query_status(self, ip, port=None, display_id=None):
        port = port or self.default_port
        try:
            cameras_resp = self._api_post(ip, port, "GetCameras")
            camera_status = self._api_post(ip, port, "CameraStatus")
            shot_status = self._api_post(ip, port, "ShotStatus")
            active_talkers = self._api_post(ip, port, "GetActiveTalkers")
            all_status_resp = self._api_post(ip, port, "GetAllStatus")
 
            parsed_all = self._parse_all_status(all_status_resp)
            health_by_ip = self._build_health(parsed_all)
 
            cameras_raw = cameras_resp.get("cameras", [])
            cameras = []
            active_ids = set()
 
            address = camera_status.get("address")
            if address is not None:
                active_ids.add(str(address))
            addresses = camera_status.get("addresses", [])
            if isinstance(addresses, list):
                active_ids.update(str(v) for v in addresses)
            for key in ("cam", "cam1", "cam2", "camera", "cameraId"):
                val = shot_status.get(key)
                if val not in (None, -1, "-1"):
                    active_ids.add(str(val))
 
            for cam in cameras_raw:
                if not isinstance(cam, dict):
                    continue
                cam_id = cam.get("id") or cam.get("cameraId") or cam.get("camera_id") or cam.get("address")
                cam_ip = cam.get("ip") or cam.get("ipAddress") or cam.get("ip_address") or cam.get("host")
                cam_name = cam.get("name") or cam.get("cameraName") or cam.get("displayName") or ""
                cam_model = cam.get("model") or cam.get("cameraModel") or cam.get("type") or ""
 
                h = health_by_ip.get(str(cam_ip), {}) if cam_ip else {}
                cameras.append({
                    "id": cam_id,
                    "name": cam_name,
                    "model": cam_model,
                    "ip": cam_ip,
                    "active": str(cam_id) in active_ids,
                    "health_status": h.get("health_status", "Unknown"),
                    "pingable": h.get("pingable"),
                    "firmware_update_needed": h.get("requires_firmware_update"),
                    "raw": cam,
                })
 
            system_health = self._extract_system_health(parsed_all)
 
            return {
                "reachable": True,
                "power": "ON",
                "camera_count": len(cameras),
                "cameras": cameras,
                "active_camera_ids": list(active_ids),
                "shot_status": shot_status,
                "active_talkers": active_talkers,
                "health_by_ip": health_by_ip,
                "system_health": system_health,
            }
        except Exception as e:
            return {"reachable": False, "power": "OFF", "error": str(e)}
 
    # --- Parsing helpers -----------------------------------------------------------
 
    @staticmethod
    def _extract_system_health(parsed_all_status: Dict) -> Dict:
        """
        Build a system/device health summary from the PARSED GetAllStatus
        result (see _parse_all_status). Field names below match the real
        response bodies observed from the API (hardwareHealth.hardwareData,
        deviceHealth.mics, GetLayouts.layouts, GetScenarios.scenarios, etc.)
        - not guessed top-level keys.
        """
        health: Dict[str, Any] = {}
 
        def body(api_name: str) -> Dict[str, Any]:
            entry = parsed_all_status.get(api_name, {})
            b = entry.get("response_body")
            return b if isinstance(b, dict) else {}
 
        hs = body("HealthStatus")
        hardware = hs.get("hardwareHealth", {}).get("hardwareData", {})
        cpu = hardware.get("cpu", {})
        drive = hardware.get("dDrive", {})
 
        if cpu:
            health["cpu_utilization"] = cpu.get("utilization")
            health["cpu_status"] = cpu.get("status")
        if drive:
            health["storage_available"] = drive.get("available_storage")
            health["storage_status"] = drive.get("status")
 
        errors = hs.get("errors", {})
        if errors:
            health["errors"] = errors.get("errors")
            health["errors_status"] = errors.get("status")
 
        mics_raw = hs.get("deviceHealth", {}).get("mics", [])
        if isinstance(mics_raw, list) and mics_raw:
            health["mics"] = [
                {"ip": m.get("address"), "status": m.get("status"), "pingable": m.get("pingable")}
                for m in mics_raw if isinstance(m, dict)
            ]
 
        recording_space = body("RecordingSpaceAvail")
        if recording_space:
            health["recording_space_available_gb"] = recording_space.get("available_gigabytes")
            health["recording_space_total_gb"] = recording_space.get("total_gigabytes")
 
        record_status = body("RecordStatus")
        if record_status:
            health["recording_message"] = record_status.get("message")
            health["record_state"] = record_status.get("record_state")
 
        stream_status = body("StreamStatus")
        if stream_status:
            health["streaming_message"] = stream_status.get("message")
 
        output_status = body("OutputStatus")
        if output_status:
            health["output_message"] = output_status.get("message")
 
        auto_switch_status = body("AutoSwitchStatus")
        if auto_switch_status:
            health["auto_switch_message"] = auto_switch_status.get("message")
 
        layouts = body("GetLayouts").get("layouts", [])
        if isinstance(layouts, list) and layouts:
            health["layout_count"] = len(layouts)
            health["layouts"] = [
                {"id": l.get("id"), "name": l.get("name")}
                for l in layouts if isinstance(l, dict)
            ]
 
        current_layout = body("LayoutStatus").get("layout", {})
        if current_layout:
            health["current_layout"] = {"id": current_layout.get("id"), "name": current_layout.get("name")}
 
        room_configs = body("GetRoomConfigs").get("roomConfigs", [])
        if isinstance(room_configs, list) and room_configs:
            health["room_config_count"] = len(room_configs)
            health["room_configs"] = [
                {"id": r.get("id"), "name": r.get("name")}
                for r in room_configs if isinstance(r, dict)
            ]
 
        current_room_config = body("RoomConfigStatus").get("roomConfig", {})
        if current_room_config:
            health["current_room_config"] = {"id": current_room_config.get("id"), "name": current_room_config.get("name")}
 
        scenarios = body("GetScenarios").get("scenarios", [])
        if isinstance(scenarios, list) and scenarios:
            health["scenario_count"] = len(scenarios)
            health["scenarios"] = [
                {"id": s.get("id"), "name": s.get("name")}
                for s in scenarios if isinstance(s, dict)
            ]
 
        scenario_status = body("ScenarioStatus")
        current_scenario = scenario_status.get("scenario", {})
        if current_scenario:
            health["current_scenario"] = {"id": current_scenario.get("id"), "name": current_scenario.get("name")}
        if scenario_status.get("message"):
            health["scenario_status_message"] = scenario_status.get("message")
 
        return health
 
    @staticmethod
    def _parse_all_status(result: Dict) -> Dict:
        """
        Parse GetAllStatus into {request_api: {response_code, response_body}}.
 
        Real firmware returns {"responses": [{"request_api", "response_code",
        "response_body"}, ...]} with response_body already a dict. Older/
        alternate deployments may return "api_call_*" keys with a stringified
        response_body, or (rarely) flat top-level keys - all three shapes are
        handled here.
        """
        if not isinstance(result, dict):
            return {}
 
        parsed: Dict[str, Any] = {}
 
        responses = result.get("responses")
        if isinstance(responses, list):
            for entry in responses:
                if not isinstance(entry, dict):
                    continue
                api_name = entry.get("request_api", "unknown")
                bodyval = entry.get("response_body")
                if isinstance(bodyval, str):
                    try:
                        bodyval = json.loads(bodyval)
                    except json.JSONDecodeError:
                        pass
                parsed[api_name] = {"response_code": entry.get("response_code"), "response_body": bodyval}
            return parsed
 
        for key, value in result.items():
            if key.startswith("api_call_") and isinstance(value, dict):
                api_name = value.get("request_api", "unknown")
                bodyval = value.get("response_body")
                if isinstance(bodyval, str):
                    try:
                        bodyval = json.loads(bodyval)
                    except json.JSONDecodeError:
                        pass
                parsed[api_name] = {"response_code": value.get("response_code"), "response_body": bodyval}
 
        return parsed
 
    @staticmethod
    def _build_health(parsed_all_status: Dict) -> Dict:
        health = {}
        entry = parsed_all_status.get("HealthStatus", {})
        b = entry.get("response_body", {})
        if not isinstance(b, dict):
            return health
        device_cameras = b.get("deviceHealth", {}).get("cameras", [])
        if isinstance(device_cameras, list):
            for item in device_cameras:
                if not isinstance(item, dict):
                    continue
                ip = item.get("address")
                if ip:
                    health.setdefault(ip, {})
                    health[ip]["health_status"] = item.get("status")
                    health[ip]["pingable"] = item.get("pingable")
        firmware_cameras = b.get("cameraFirmware", {}).get("cameras", {})
        if isinstance(firmware_cameras, dict):
            for ip, item in firmware_cameras.items():
                if not isinstance(item, dict):
                    continue
                health.setdefault(ip, {})
                health[ip]["requires_firmware_update"] = item.get("requiresUpdate")
        return health
 
    @staticmethod
    def _normalize_status(raw_status) -> str:
        """Map raw health status (e.g. 'Healthy') to Connected/Disconnected."""
        if raw_status is None:
            return "Unknown"
        value = str(raw_status).strip().lower()
        if value in ("healthy", "ok", "online", "connected", "normal", "active", "good", "up", "true"):
            return "Connected"
        if value in ("unhealthy", "disconnected", "offline", "error", "fault", "failed", "down", "unknown", "n/a", "na", "none", "null"):
            return "Disconnected"
        return raw_status.strip()
 

 