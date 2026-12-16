"""Leitor nativo de bateria para controles DualShock 4 (originais e genéricos) no Windows.

Usa apenas a biblioteca padrão do Python (ctypes + setupapi.dll + hid.dll + kernel32.dll),
sem dependências externas e sem bloquear o uso do controle em jogos.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass, field
import json
from pathlib import Path
import struct
import time
from typing import Optional
import zlib

# --- Win32 / HID / SetupAPI bindings ---

setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
hid = ctypes.WinDLL("hid", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

DIGCF_PRESENT = 0x00000002
DIGCF_DEVICEINTERFACE = 0x00000010
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
OPEN_EXISTING = 3
FILE_FLAG_OVERLAPPED = 0x40000000
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
ERROR_IO_PENDING = 997
WAIT_OBJECT_0 = 0

SONY_VID = 0x054C
DS4_PIDS = {0x05C4, 0x09CC, 0x0BA0}
DUALSENSE_PIDS = {0x0CE6, 0x0DF2}
KNOWN_PIDS = DS4_PIDS | DUALSENSE_PIDS


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("InterfaceClassGuid", GUID),
        ("Flags", wintypes.DWORD),
        ("Reserved", ctypes.c_void_p),
    ]


class HIDD_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("Size", wintypes.DWORD),
        ("VendorID", wintypes.USHORT),
        ("ProductID", wintypes.USHORT),
        ("VersionNumber", wintypes.USHORT),
    ]


class HIDP_CAPS(ctypes.Structure):
    _fields_ = [
        ("Usage", wintypes.USHORT),
        ("UsagePage", wintypes.USHORT),
        ("InputReportByteLength", wintypes.USHORT),
        ("OutputReportByteLength", wintypes.USHORT),
        ("FeatureReportByteLength", wintypes.USHORT),
        ("Reserved", wintypes.USHORT * 17),
        ("NumberLinkCollectionNodes", wintypes.USHORT),
        ("NumberInputButtonCaps", wintypes.USHORT),
        ("NumberInputValueCaps", wintypes.USHORT),
        ("NumberInputDataIndices", wintypes.USHORT),
        ("NumberOutputButtonCaps", wintypes.USHORT),
        ("NumberOutputValueCaps", wintypes.USHORT),
        ("NumberOutputDataIndices", wintypes.USHORT),
        ("NumberFeatureButtonCaps", wintypes.USHORT),
        ("NumberFeatureValueCaps", wintypes.USHORT),
        ("NumberFeatureDataIndices", wintypes.USHORT),
    ]


class OVERLAPPED(ctypes.Structure):
    _fields_ = [
        ("Internal", ctypes.c_void_p),
        ("InternalHigh", ctypes.c_void_p),
        ("Offset", wintypes.DWORD),
        ("OffsetHigh", wintypes.DWORD),
        ("hEvent", wintypes.HANDLE),
    ]


hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(GUID)]
hid.HidD_GetHidGuid.restype = None

setupapi.SetupDiGetClassDevsW.argtypes = [
    ctypes.POINTER(GUID),
    wintypes.LPCWSTR,
    wintypes.HWND,
    wintypes.DWORD,
]
setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p

setupapi.SetupDiEnumDeviceInterfaces.argtypes = [
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.POINTER(GUID),
    wintypes.DWORD,
    ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
]
setupapi.SetupDiEnumDeviceInterfaces.restype = wintypes.BOOL

setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.c_void_p,
]
setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wintypes.BOOL

setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
setupapi.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL

kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_void_p,
]
kernel32.CreateFileW.restype = ctypes.c_void_p
kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.ReadFile.argtypes = [
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.POINTER(OVERLAPPED),
]
kernel32.ReadFile.restype = wintypes.BOOL
kernel32.WriteFile.argtypes = [
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.POINTER(OVERLAPPED),
]
kernel32.WriteFile.restype = wintypes.BOOL
kernel32.CreateEventW.argtypes = [
    ctypes.c_void_p,
    wintypes.BOOL,
    wintypes.BOOL,
    wintypes.LPCWSTR,
]
kernel32.CreateEventW.restype = wintypes.HANDLE
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD
kernel32.GetOverlappedResult.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(OVERLAPPED),
    ctypes.POINTER(wintypes.DWORD),
    wintypes.BOOL,
]
kernel32.GetOverlappedResult.restype = wintypes.BOOL
kernel32.CancelIoEx.argtypes = [ctypes.c_void_p, ctypes.POINTER(OVERLAPPED)]
kernel32.CancelIoEx.restype = wintypes.BOOL

hid.HidD_GetAttributes.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDD_ATTRIBUTES)]
hid.HidD_GetAttributes.restype = wintypes.BOOLEAN
hid.HidD_GetProductString.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.ULONG]
hid.HidD_GetProductString.restype = wintypes.BOOLEAN
hid.HidD_GetSerialNumberString.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.ULONG]
hid.HidD_GetSerialNumberString.restype = wintypes.BOOLEAN
hid.HidD_GetPreparsedData.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
hid.HidD_GetPreparsedData.restype = wintypes.BOOLEAN
hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
hid.HidD_FreePreparsedData.restype = wintypes.BOOLEAN
hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDP_CAPS)]
hid.HidP_GetCaps.restype = wintypes.LONG
hid.HidD_GetFeature.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.ULONG]
hid.HidD_GetFeature.restype = wintypes.BOOLEAN
hid.HidD_SetOutputReport.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.ULONG]
hid.HidD_SetOutputReport.restype = wintypes.BOOLEAN
hid.HidD_FlushQueue.argtypes = [ctypes.c_void_p]
hid.HidD_FlushQueue.restype = wintypes.BOOLEAN

IOCTL_BTH_DISCONNECT_DEVICE = 0x41000C


class BLUETOOTH_FIND_RADIO_PARAMS(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD)]


kernel32.DeviceIoControl.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.c_void_p,
]
kernel32.DeviceIoControl.restype = wintypes.BOOL

try:
    bthprops = ctypes.WinDLL("BluetoothAPIs.dll", use_last_error=True)
    bthprops.BluetoothFindFirstRadio.argtypes = [
        ctypes.POINTER(BLUETOOTH_FIND_RADIO_PARAMS),
        ctypes.POINTER(wintypes.HANDLE),
    ]
    bthprops.BluetoothFindFirstRadio.restype = ctypes.c_void_p
    bthprops.BluetoothFindNextRadio.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    bthprops.BluetoothFindNextRadio.restype = wintypes.BOOL
    bthprops.BluetoothFindRadioClose.argtypes = [ctypes.c_void_p]
    bthprops.BluetoothFindRadioClose.restype = wintypes.BOOL
except OSError:
    bthprops = None


@dataclass
class ControllerStatus:
    slot: int
    name: str
    connected: bool
    serial: str = ""
    product_name: str = "Wireless Controller"
    connection: str = ""  # "Bluetooth" | "USB" | ""
    battery_percent: Optional[int] = None
    last_battery_percent: Optional[int] = None
    battery_raw: Optional[int] = None
    charging: bool = False
    fully_charged: bool = False
    charge_error: bool = False
    status_text: str = "Desconectado"
    vid: int = 0
    pid: int = 0
    path: str = ""
    accent: str = "#3B82F6"
    last_seen: float = field(default_factory=time.time)


CONFIG_PATH = Path(__file__).resolve().parent / "controllers_config.json"

DEFAULT_ACCENTS = [
    "#0044FF",  # Azul intenso (Controle 1)
    "#9D00FF",  # Roxo intenso (Controle 2)
    "#00FFFF",  # Ciano intenso (Controle 3)
    "#FF007F",  # Rosa intenso (Controle 4)
]

LIGHTBAR_PRESETS: list[tuple[str, str]] = [
    ("Azul", "#0000FF"),
    ("Roxo", "#9D00FF"),
    ("Ciano", "#00FFFF"),
    ("Verde", "#00FF00"),
    ("Rosa", "#FF007F"),
    ("Vermelho", "#FF0000"),
    ("Laranja", "#FF4000"),
    ("Amarelo", "#FFD500"),
    ("Branco", "#FFFFFF"),
]


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.strip().lstrip("#")
    if len(h) != 6:
        return (59, 130, 246)
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return (59, 130, 246)


def load_config() -> dict:
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("controllers"), list):
                return data
        except Exception:
            pass
    return {"controllers": []}


def save_config(cfg: dict) -> None:
    try:
        CONFIG_PATH.write_text(
            json.dumps(cfg, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:
        pass


def rename_controller_slot(slot: int, new_name: str) -> None:
    new_name = new_name.strip()
    if not new_name:
        return
    cfg = load_config()
    entries = cfg.setdefault("controllers", [])
    while len(entries) < slot:
        idx = len(entries) + 1
        entries.append(
            {
                "slot": idx,
                "serial": "",
                "name": f"Controle {idx}",
                "accent": DEFAULT_ACCENTS[(idx - 1) % len(DEFAULT_ACCENTS)],
            }
        )
    entries[slot - 1]["name"] = new_name[:28]
    save_config(cfg)


def set_slot_color(slot: int, hex_color: str) -> None:
    hex_color = hex_color.strip().upper()
    if not hex_color.startswith("#"):
        hex_color = "#" + hex_color
    if len(hex_color) != 7:
        return
    cfg = load_config()
    entries = cfg.setdefault("controllers", [])
    while len(entries) < slot:
        idx = len(entries) + 1
        entries.append(
            {
                "slot": idx,
                "serial": "",
                "name": f"Controle {idx}",
                "accent": DEFAULT_ACCENTS[(idx - 1) % len(DEFAULT_ACCENTS)],
            }
        )
    entries[slot - 1]["accent"] = hex_color
    save_config(cfg)


def _read_report(handle: int, length: int, timeout_ms: int = 500) -> Optional[bytes]:
    if length <= 0:
        return None
    buf = ctypes.create_string_buffer(length)
    ov = OVERLAPPED()
    ov.hEvent = kernel32.CreateEventW(None, True, False, None)
    if not ov.hEvent:
        return None
    try:
        read_bytes = wintypes.DWORD(0)
        ok = kernel32.ReadFile(
            handle, buf, length, ctypes.byref(read_bytes), ctypes.byref(ov)
        )
        err = ctypes.get_last_error()
        if ok:
            return buf.raw[: read_bytes.value]
        if err == ERROR_IO_PENDING:
            wait = kernel32.WaitForSingleObject(ov.hEvent, timeout_ms)
            if wait == WAIT_OBJECT_0:
                if kernel32.GetOverlappedResult(
                    handle, ctypes.byref(ov), ctypes.byref(read_bytes), False
                ):
                    return buf.raw[: read_bytes.value]
            else:
                kernel32.CancelIoEx(handle, ctypes.byref(ov))
        return None
    finally:
        kernel32.CloseHandle(ov.hEvent)


def _write_report(handle: int, payload: bytes, timeout_ms: int = 500) -> bool:
    buf = ctypes.create_string_buffer(payload, len(payload))
    ov = OVERLAPPED()
    ov.hEvent = kernel32.CreateEventW(None, True, False, None)
    if not ov.hEvent:
        return False
    try:
        written = wintypes.DWORD(0)
        ok = kernel32.WriteFile(
            handle, buf, len(payload), ctypes.byref(written), ctypes.byref(ov)
        )
        err = ctypes.get_last_error()
        if ok:
            return True
        if err == ERROR_IO_PENDING:
            wait = kernel32.WaitForSingleObject(ov.hEvent, timeout_ms)
            if wait == WAIT_OBJECT_0:
                if kernel32.GetOverlappedResult(
                    handle, ctypes.byref(ov), ctypes.byref(written), False
                ):
                    return True
            else:
                kernel32.CancelIoEx(handle, ctypes.byref(ov))
    finally:
        kernel32.CloseHandle(ov.hEvent)

    # Fallback via control transfer (HidD_SetOutputReport)
    try:
        cbuf = ctypes.create_string_buffer(payload, len(payload))
        return bool(hid.HidD_SetOutputReport(handle, cbuf, len(payload)))
    except Exception:
        return False


def set_controller_lightbar(
    path: str,
    connection: str,
    hex_color: str,
    vid: int = SONY_VID,
    pid: int = 0x09CC,
) -> bool:
    """Define a cor RGB da lightbar de um DualShock 4 (Bluetooth ou USB)."""
    if not path:
        return False

    r, g, b = hex_to_rgb(hex_color)
    handle = kernel32.CreateFileW(
        path,
        GENERIC_READ | GENERIC_WRITE,
        FILE_SHARE_READ | FILE_SHARE_WRITE,
        None,
        OPEN_EXISTING,
        FILE_FLAG_OVERLAPPED,
        None,
    )
    if handle == INVALID_HANDLE_VALUE:
        return False

    try:
        ppd = ctypes.c_void_p()
        caps = HIDP_CAPS()
        out_len = 0
        if hid.HidD_GetPreparsedData(handle, ctypes.byref(ppd)):
            try:
                if hid.HidP_GetCaps(ppd, ctypes.byref(caps)) >= 0:
                    out_len = caps.OutputReportByteLength
            finally:
                hid.HidD_FreePreparsedData(ppd)

        is_bt = (connection == "Bluetooth") or ("{00001124-" in path.lower()) or (out_len > 64)
        is_dualsense = vid == SONY_VID and pid in DUALSENSE_PIDS

        if is_dualsense:
            if is_bt:
                pkt_len = max(out_len, 78)
                pkt = bytearray(pkt_len)
                pkt[0] = 0x31
                pkt[1] = 0x02
                pkt[2] = 0x04  # valid_flag1: lightbar
                pkt[45] = r
                pkt[46] = g
                pkt[47] = b
                crc = zlib.crc32(b"\xA2" + bytes(pkt[:74])) & 0xFFFFFFFF
                struct.pack_into("<I", pkt, 74, crc)
                return _write_report(handle, bytes(pkt))
            pkt_len = max(out_len, 48)
            pkt = bytearray(pkt_len)
            pkt[0] = 0x02
            pkt[2] = 0x04
            pkt[45] = r
            pkt[46] = g
            pkt[47] = b
            return _write_report(handle, bytes(pkt))

        # DualShock 4 (original e genéricos)
        if is_bt:
            pkt_len = max(out_len, 78)
            pkt = bytearray(pkt_len)
            pkt[0] = 0x11
            pkt[1] = 0xC0  # HID + CRC32
            pkt[2] = 0x20
            pkt[3] = 0x07  # habilita rumble + lightbar + flash
            pkt[8] = r
            pkt[9] = g
            pkt[10] = b
            crc = zlib.crc32(b"\xA2" + bytes(pkt[:74])) & 0xFFFFFFFF
            struct.pack_into("<I", pkt, 74, crc)
            return _write_report(handle, bytes(pkt))

        pkt_len = max(out_len, 32)
        pkt = bytearray(pkt_len)
        pkt[0] = 0x05
        pkt[1] = 0x07  # habilita rumble + lightbar + flash
        pkt[2] = 0x04
        pkt[6] = r
        pkt[7] = g
        pkt[8] = b
        return _write_report(handle, bytes(pkt))
    finally:
        kernel32.CloseHandle(handle)


def disconnect_bluetooth_controller(serial_or_mac: str) -> tuple[bool, str]:
    """Desconecta o controle do adaptador Bluetooth do Windows, fazendo-o desligar."""
    if bthprops is None:
        return False, "API Bluetooth do Windows indisponível"

    clean = serial_or_mac.strip().replace(":", "").replace("-", "").replace(" ", "")
    if len(clean) != 12:
        return False, "Endereço Bluetooth inválido"
    try:
        bt_addr = int(clean, 16)
    except ValueError:
        return False, "Endereço Bluetooth inválido"

    params = BLUETOOTH_FIND_RADIO_PARAMS(ctypes.sizeof(BLUETOOTH_FIND_RADIO_PARAMS))
    h_radio = wintypes.HANDLE()
    h_find = bthprops.BluetoothFindFirstRadio(ctypes.byref(params), ctypes.byref(h_radio))
    if not h_find:
        return False, "Nenhum adaptador Bluetooth encontrado"

    in_buf = ctypes.create_string_buffer(struct.pack("<Q", bt_addr), 8)
    last_err = 0
    try:
        while True:
            try:
                bytes_ret = wintypes.DWORD(0)
                ok = kernel32.DeviceIoControl(
                    h_radio,
                    IOCTL_BTH_DISCONNECT_DEVICE,
                    in_buf,
                    8,
                    None,
                    0,
                    ctypes.byref(bytes_ret),
                    None,
                )
                if ok:
                    return True, "Desconectado (o controle desligará em ~2s)"
                last_err = ctypes.get_last_error()
            finally:
                if h_radio.value:
                    kernel32.CloseHandle(h_radio)
                    h_radio = wintypes.HANDLE()

            if not bthprops.BluetoothFindNextRadio(h_find, ctypes.byref(h_radio)):
                break
    finally:
        bthprops.BluetoothFindRadioClose(h_find)

    if last_err == 1167:
        return False, "Controle já desconectado"
    return False, f"Falha ao desconectar (código {last_err})"


def _parse_ds4_battery(status0: int) -> tuple[Optional[int], bool, bool, bool, str, int]:
    """Decodifica o byte de status do DualShock 4 (hid-playstation.c)."""
    raw = status0 & 0x0F
    cable = bool(status0 & 0x10)

    if cable:
        if raw == 11:
            return 100, False, True, False, "Carga completa", raw
        if raw == 10:
            return 100, True, False, False, "Carregando", raw
        if raw < 10:
            pct = min(raw * 10 + 5, 100)
            return pct, True, False, False, "Carregando", raw
        if raw in (14, 15):
            return None, False, False, True, "Erro de carga", raw
        return 100, True, False, False, "Carregando", raw

    # Desconectado do cabo (na bateria)
    if raw >= 10:
        return 100, False, False, False, "Na bateria", raw
    pct = min(raw * 10 + 5, 100)
    return pct, False, False, False, "Na bateria", raw


def _parse_dualsense_battery(status0: int) -> tuple[Optional[int], bool, bool, bool, str, int]:
    raw = status0 & 0x0F
    charge_state = (status0 >> 4) & 0x0F
    if charge_state == 0x02:
        return 100, False, True, False, "Carga completa", raw
    if charge_state == 0x01:
        pct = min(raw * 10 + 5, 100) if raw < 10 else 100
        return pct, True, False, False, "Carregando", raw
    if charge_state == 0x00:
        pct = min(raw * 10 + 5, 100) if raw < 10 else 100
        return pct, False, False, False, "Na bateria", raw
    return None, False, False, True, "Erro de carga", raw


def _is_playstation_controller(vid: int, pid: int, product: str, caps: HIDP_CAPS, path: str) -> bool:
    if caps.UsagePage != 0x01 or caps.Usage not in (0x04, 0x05):
        return False
    if vid == SONY_VID and pid in KNOWN_PIDS:
        return True
    pl = product.lower()
    if any(k in pl for k in ("wireless controller", "dualshock", "dualsense", "ps4")):
        return True
    if "vid&0002054c" in path.lower() or "vid_054c" in path.lower():
        return True
    return False


def _read_controller_handle(
    handle: int,
    vid: int,
    pid: int,
    product: str,
    serial: str,
    caps: HIDP_CAPS,
    path: str,
) -> dict:
    is_bt = ("{00001124-" in path.lower()) or (caps.InputReportByteLength > 64)
    connection = "Bluetooth" if is_bt else "USB"
    is_dualsense = vid == SONY_VID and pid in DUALSENSE_PIDS

    in_len = caps.InputReportByteLength or (547 if is_bt else 64)
    feat_len = max(caps.FeatureReportByteLength, 64)

    # Em Bluetooth, DS4 inicia enviando Report 0x01 (básico, sem bateria).
    # Solicitar Feature Report 0x02 ou 0x05 ativa o Report 0x11 completo com bateria.
    if is_bt:
        for fid in (0x02, 0x05):
            fbuf = ctypes.create_string_buffer(feat_len)
            fbuf[0] = bytes([fid])
            if hid.HidD_GetFeature(handle, fbuf, feat_len):
                break

    hid.HidD_FlushQueue(handle)

    battery_info = (None, False, False, False, "Lendo bateria...", None)

    for _ in range(5):
        data = _read_report(handle, in_len, timeout_ms=450)
        if not data:
            continue
        rep_id = data[0]

        if is_dualsense:
            if rep_id == 0x31 and len(data) > 54:
                battery_info = _parse_dualsense_battery(data[54])
                break
            if rep_id == 0x01 and not is_bt and len(data) > 53:
                battery_info = _parse_dualsense_battery(data[53])
                break
        else:
            if rep_id == 0x11 and len(data) > 32:
                battery_info = _parse_ds4_battery(data[32])
                break
            if rep_id == 0x01 and not is_bt and len(data) > 30:
                battery_info = _parse_ds4_battery(data[30])
                break
            if rep_id == 0x01 and is_bt:
                # Re-tenta ativar modo estendido 0x11
                for fid in (0x05, 0x02):
                    fbuf = ctypes.create_string_buffer(feat_len)
                    fbuf[0] = bytes([fid])
                    hid.HidD_GetFeature(handle, fbuf, feat_len)
                hid.HidD_FlushQueue(handle)

    pct, charging, full, err, status_text, raw = battery_info
    return {
        "serial": serial.strip().upper(),
        "product": product.strip() or "Wireless Controller",
        "connection": connection,
        "battery_percent": pct,
        "battery_raw": raw,
        "charging": charging,
        "fully_charged": full,
        "charge_error": err,
        "status_text": status_text,
        "vid": vid,
        "pid": pid,
        "path": path,
    }


def scan_raw_controllers() -> list[dict]:
    """Escaneia todos os controles DualShock/DualSense conectados via HID no Windows."""
    guid = GUID()
    hid.HidD_GetHidGuid(ctypes.byref(guid))

    hdev = setupapi.SetupDiGetClassDevsW(
        ctypes.byref(guid), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE
    )
    if not hdev or hdev == INVALID_HANDLE_VALUE:
        return []

    found: list[dict] = []
    seen_paths: set[str] = set()

    try:
        idx = 0
        while True:
            did = SP_DEVICE_INTERFACE_DATA()
            did.cbSize = ctypes.sizeof(SP_DEVICE_INTERFACE_DATA)
            if not setupapi.SetupDiEnumDeviceInterfaces(
                hdev, None, ctypes.byref(guid), idx, ctypes.byref(did)
            ):
                break
            idx += 1

            req = wintypes.DWORD(0)
            setupapi.SetupDiGetDeviceInterfaceDetailW(
                hdev, ctypes.byref(did), None, 0, ctypes.byref(req), None
            )
            if req.value == 0:
                continue

            buf = ctypes.create_string_buffer(req.value)
            cb = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
            struct.pack_into("<I", buf, 0, cb)
            if not setupapi.SetupDiGetDeviceInterfaceDetailW(
                hdev, ctypes.byref(did), buf, req.value, None, None
            ):
                continue

            path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
            norm_path = path.lower()
            if norm_path in seen_paths:
                continue

            handle = kernel32.CreateFileW(
                path,
                GENERIC_READ | GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                None,
                OPEN_EXISTING,
                FILE_FLAG_OVERLAPPED,
                None,
            )
            if handle == INVALID_HANDLE_VALUE:
                handle = kernel32.CreateFileW(
                    path,
                    GENERIC_READ,
                    FILE_SHARE_READ | FILE_SHARE_WRITE,
                    None,
                    OPEN_EXISTING,
                    FILE_FLAG_OVERLAPPED,
                    None,
                )
            if handle == INVALID_HANDLE_VALUE:
                continue

            try:
                attrs = HIDD_ATTRIBUTES()
                attrs.Size = ctypes.sizeof(HIDD_ATTRIBUTES)
                if not hid.HidD_GetAttributes(handle, ctypes.byref(attrs)):
                    continue

                ppd = ctypes.c_void_p()
                caps = HIDP_CAPS()
                if not hid.HidD_GetPreparsedData(handle, ctypes.byref(ppd)):
                    continue
                try:
                    hid.HidP_GetCaps(ppd, ctypes.byref(caps))
                finally:
                    hid.HidD_FreePreparsedData(ppd)

                pbuf = ctypes.create_unicode_buffer(256)
                prod = (
                    pbuf.value
                    if hid.HidD_GetProductString(handle, pbuf, ctypes.sizeof(pbuf))
                    else ""
                )

                if not _is_playstation_controller(
                    attrs.VendorID, attrs.ProductID, prod, caps, path
                ):
                    continue

                seen_paths.add(norm_path)

                sbuf = ctypes.create_unicode_buffer(256)
                ser = (
                    sbuf.value
                    if hid.HidD_GetSerialNumberString(handle, sbuf, ctypes.sizeof(sbuf))
                    else ""
                )

                info = _read_controller_handle(
                    handle,
                    attrs.VendorID,
                    attrs.ProductID,
                    prod,
                    ser,
                    caps,
                    path,
                )
                found.append(info)
            finally:
                kernel32.CloseHandle(handle)
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(hdev)

    return found


def get_controller_slots(min_slots: int = 2) -> list[ControllerStatus]:
    """Mapeia controles detectados em slots persistentes (Controle 1, Controle 2, ...)."""
    cfg = load_config()
    entries: list[dict] = cfg.setdefault("controllers", [])

    # Garante pelo menos `min_slots` slots configurados
    while len(entries) < min_slots:
        slot_num = len(entries) + 1
        entries.append(
            {
                "slot": slot_num,
                "serial": "",
                "name": f"Controle {slot_num}",
                "accent": DEFAULT_ACCENTS[(slot_num - 1) % len(DEFAULT_ACCENTS)],
            }
        )

    raw_list = scan_raw_controllers()
    config_dirty = False
    assigned_by_slot: dict[int, dict] = {}
    unassigned_raw: list[dict] = []

    # 1ª passada: casa pelo número de série / endereço Bluetooth salvo
    for raw in raw_list:
        ser = raw["serial"]
        matched = False
        if ser:
            for entry in entries:
                if entry.get("serial") == ser and entry["slot"] not in assigned_by_slot:
                    assigned_by_slot[entry["slot"]] = raw
                    matched = True
                    break
        if not matched:
            unassigned_raw.append(raw)

    # 2ª passada: aloca controles novos em slots sem serial ainda
    still_unassigned: list[dict] = []
    for raw in unassigned_raw:
        allocated = False
        for entry in entries:
            if not entry.get("serial") and entry["slot"] not in assigned_by_slot:
                if raw["serial"]:
                    entry["serial"] = raw["serial"]
                    config_dirty = True
                assigned_by_slot[entry["slot"]] = raw
                allocated = True
                break
        if not allocated:
            still_unassigned.append(raw)

    # 3ª passada: se houver mais controles simultâneos que slots vazios, cria novo slot ou usa slot desconectado se sem serial
    for raw in still_unassigned:
        if raw["serial"]:
            slot_num = len(entries) + 1
            entry = {
                "slot": slot_num,
                "serial": raw["serial"],
                "name": f"Controle {slot_num}",
                "accent": DEFAULT_ACCENTS[(slot_num - 1) % len(DEFAULT_ACCENTS)],
            }
            entries.append(entry)
            assigned_by_slot[slot_num] = raw
            config_dirty = True
        else:
            # Controle genérico sem serial: coloca no primeiro slot desconectado
            placed = False
            for entry in entries:
                if entry["slot"] not in assigned_by_slot:
                    assigned_by_slot[entry["slot"]] = raw
                    placed = True
                    break
            if not placed:
                slot_num = len(entries) + 1
                entry = {
                    "slot": slot_num,
                    "serial": "",
                    "name": f"Controle {slot_num}",
                    "accent": DEFAULT_ACCENTS[(slot_num - 1) % len(DEFAULT_ACCENTS)],
                }
                entries.append(entry)
                assigned_by_slot[slot_num] = raw
                config_dirty = True

    results: list[ControllerStatus] = []
    for entry in entries:
        slot_num = entry["slot"]
        accent = entry.get("accent") or DEFAULT_ACCENTS[(slot_num - 1) % len(DEFAULT_ACCENTS)]
        name = entry.get("name") or f"Controle {slot_num}"
        saved_serial = entry.get("serial", "")
        raw = assigned_by_slot.get(slot_num)

        if raw:
            if raw["battery_percent"] is not None and entry.get("last_battery_percent") != raw["battery_percent"]:
                entry["last_battery_percent"] = raw["battery_percent"]
                config_dirty = True
            results.append(
                ControllerStatus(
                    slot=slot_num,
                    name=name,
                    connected=True,
                    serial=raw["serial"] or saved_serial,
                    product_name=raw["product"],
                    connection=raw["connection"],
                    battery_percent=raw["battery_percent"],
                    last_battery_percent=entry.get("last_battery_percent"),
                    battery_raw=raw["battery_raw"],
                    charging=raw["charging"],
                    fully_charged=raw["fully_charged"],
                    charge_error=raw["charge_error"],
                    status_text=raw["status_text"],
                    vid=raw["vid"],
                    pid=raw["pid"],
                    path=raw["path"],
                    accent=accent,
                )
            )
        else:
            results.append(
                ControllerStatus(
                    slot=slot_num,
                    name=name,
                    connected=False,
                    serial=saved_serial,
                    last_battery_percent=entry.get("last_battery_percent"),
                    accent=accent,
                    status_text="Desconectado",
                )
            )

    if config_dirty:
        save_config(cfg)

    return results


def is_touchpad_clicked(data: bytes, vid: int = SONY_VID, pid: int = 0x09CC) -> bool:
    """Retorna True se o botão do Touchpad estiver pressionado no pacote HID."""
    if not data:
        return False
    rep_id = data[0]
    is_dualsense = vid == SONY_VID and pid in DUALSENSE_PIDS
    if is_dualsense:
        if rep_id == 0x31 and len(data) > 11:
            return bool(data[11] & 0x02)
        if rep_id == 0x01 and len(data) > 10:
            return bool(data[10] & 0x02)
        return False
    # DualShock 4 (original e genéricos)
    if rep_id == 0x11 and len(data) > 9:
        return bool(data[9] & 0x02)
    if rep_id == 0x01 and len(data) > 7:
        return bool(data[7] & 0x02)
    return False


def watch_touchpad_clicks(
    path: str,
    stop_event,
    on_click,
    vid: int = SONY_VID,
    pid: int = 0x09CC,
) -> None:
    """Escuta cliques no botão do Touchpad em background sem bloquear jogos."""
    handle = kernel32.CreateFileW(
        path,
        GENERIC_READ,
        FILE_SHARE_READ | FILE_SHARE_WRITE,
        None,
        OPEN_EXISTING,
        FILE_FLAG_OVERLAPPED,
        None,
    )
    if handle == INVALID_HANDLE_VALUE:
        return

    try:
        ppd = ctypes.c_void_p()
        caps = HIDP_CAPS()
        in_len = 547 if "{00001124-" in path.lower() else 64
        if hid.HidD_GetPreparsedData(handle, ctypes.byref(ppd)):
            try:
                if hid.HidP_GetCaps(ppd, ctypes.byref(caps)) >= 0 and caps.InputReportByteLength > 0:
                    in_len = caps.InputReportByteLength
            finally:
                hid.HidD_FreePreparsedData(ppd)

        hid.HidD_FlushQueue(handle)
        prev_pressed = False
        last_click_ts = 0.0

        while not stop_event.is_set():
            data = _read_report(handle, in_len, timeout_ms=200)
            if not data:
                continue
            pressed = is_touchpad_clicked(data, vid=vid, pid=pid)
            now = time.monotonic()
            if pressed and not prev_pressed and (now - last_click_ts) >= 0.18:
                last_click_ts = now
                try:
                    on_click()
                except Exception:
                    pass
            prev_pressed = pressed
    finally:
        kernel32.CloseHandle(handle)


if __name__ == "__main__":
    for ctrl in get_controller_slots():
        if ctrl.connected:
            pct = f"{ctrl.battery_percent}%" if ctrl.battery_percent is not None else "??%"
            print(
                f"[{ctrl.slot}] {ctrl.name} ({ctrl.connection}) — {pct} ({ctrl.status_text}) | ID: {ctrl.serial or 'N/A'}"
            )
        else:
            print(f"[{ctrl.slot}] {ctrl.name} — Desconectado")
