"""Gera ícones anti-aliased (PNG e ICO) do controle DualShock 4 usando apenas stdlib do Python."""

from __future__ import annotations

import math
from pathlib import Path
import struct
import zlib

ASSETS_DIR = Path(__file__).resolve().parent / "assets"


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if v < lo else hi if v > hi else v


def _smoothstep(edge0: float, edge1: float, x: float) -> float:
    t = _clamp((x - edge0) / (edge1 - edge0))
    return t * t * (3.0 - 2.0 * t)


def _sd_circle(px: float, py: float, cx: float, cy: float, r: float) -> float:
    return math.hypot(px - cx, py - cy) - r


def _sd_capsule(
    px: float, py: float, ax: float, ay: float, bx: float, by: float, r: float
) -> float:
    pax, pay = px - ax, py - ay
    bax, bay = bx - ax, by - ay
    denom = bax * bax + bay * bay
    h = _clamp((pax * bax + pay * bay) / denom) if denom > 1e-9 else 0.0
    return math.hypot(pax - bax * h, pay - bay * h) - r


def _sd_rounded_box(
    px: float, py: float, cx: float, cy: float, hx: float, hy: float, r: float
) -> float:
    qx = abs(px - cx) - hx + r
    qy = abs(py - cy) - hy + r
    outside = math.hypot(max(qx, 0.0), max(qy, 0.0))
    inside = min(max(qx, qy), 0.0)
    return outside + inside - r


def _smin(a: float, b: float, k: float) -> float:
    h = max(k - abs(a - b), 0.0) / k
    return min(a, b) - h * h * k * 0.25


def _blend(dst: list[float], r: float, g: float, b: float, a: float) -> None:
    if a <= 0.0:
        return
    a = _clamp(a)
    da = dst[3]
    out_a = a + da * (1.0 - a)
    if out_a <= 1e-6:
        return
    dst[0] = (r * a + dst[0] * da * (1.0 - a)) / out_a
    dst[1] = (g * a + dst[1] * da * (1.0 - a)) / out_a
    dst[2] = (b * a + dst[2] * da * (1.0 - a)) / out_a
    dst[3] = out_a


def _hex_to_rgb(hex_color: str) -> tuple[float, float, float]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)


def _encode_png(width: int, height: int, rgba_bytes: bytes) -> bytes:
    def chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)  # Filter type 0 (None)
        raw.extend(rgba_bytes[y * stride : (y + 1) * stride])

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def _ds4_body_sdf(nx: float, ny: float) -> float:
    """SDF normalizada do corpo do DualShock 4 em coordenadas [-1..1] x [-0.72..0.72]."""
    ax = abs(nx)
    # Pontes centrais (touchpad + área entre analógicos)
    center = _sd_rounded_box(ax, ny, 0.0, -0.05, 0.42, 0.25, 0.10)
    # Bumps L1/R1 superiores
    shoulder = _sd_rounded_box(ax, ny, 0.47, -0.34, 0.13, 0.07, 0.05)
    # Lóbulo esquerdo/direito (onde ficam D-pad e botões)
    pad_lobe = _sd_circle(ax, ny, 0.48, -0.10, 0.24)
    # Pegador (grip) inclinado para baixo e para fora
    grip = _sd_capsule(ax, ny, 0.50, -0.04, 0.68, 0.40, 0.165)
    # Lóbulo dos analógicos
    stick_lobe = _sd_circle(ax, ny, 0.23, 0.13, 0.18)

    d = _smin(center, pad_lobe, 0.12)
    d = _smin(d, stick_lobe, 0.10)
    d = _smin(d, grip, 0.11)
    d = min(d, shoulder)
    return d


def render_ds4_png(
    width: int,
    height: int,
    lightbar_hex: str | None,
    dimmed: bool = False,
    badge_bg_hex: str | None = None,
) -> bytes:
    """Renderiza o ícone do DualShock 4 com 2x supersampling anti-aliased."""
    ss = 2
    sw, sh = width * ss, height * ss
    scale = min(sw / 2.15, sh / 1.55)
    cx, cy = sw * 0.5, sh * 0.52

    lb_rgb = _hex_to_rgb(lightbar_hex) if lightbar_hex else (0.28, 0.30, 0.36)
    bg_rgb = _hex_to_rgb(badge_bg_hex) if badge_bg_hex else None

    hi = bytearray(sw * sh * 4)

    for py in range(sh):
        ny = (py - cy) / scale
        for px in range(sw):
            nx = (px - cx) / scale
            col = [0.0, 0.0, 0.0, 0.0]

            # Fundo circular/arredondado opcional (para o ícone .ico do Windows)
            if bg_rgb is not None:
                d_bg = _sd_rounded_box(nx, ny, 0.0, 0.0, 0.96, 0.96, 0.34)
                a_bg = 1.0 - _smoothstep(-0.02, 0.02, d_bg)
                if a_bg > 0:
                    grad = _clamp(0.55 - ny * 0.35, 0.15, 1.0)
                    _blend(
                        col,
                        bg_rgb[0] * (0.78 + 0.25 * grad),
                        bg_rgb[1] * (0.78 + 0.25 * grad),
                        bg_rgb[2] * (0.78 + 0.25 * grad),
                        a_bg,
                    )
                    # Borda sutil luminosa do ícone
                    rim_bg = _smoothstep(0.05, 0.0, abs(d_bg + 0.02))
                    if rim_bg > 0 and lightbar_hex:
                        _blend(col, lb_rgb[0], lb_rgb[1], lb_rgb[2], rim_bg * 0.45 * a_bg)

            # Halo suave da lightbar atrás do controle
            if lightbar_hex and not dimmed:
                d_halo = _sd_capsule(nx, ny, -0.22, -0.34, 0.22, -0.34, 0.04)
                halo = math.exp(-max(d_halo, 0.0) * 7.5) * 0.55
                if halo > 0.01:
                    _blend(col, lb_rgb[0], lb_rgb[1], lb_rgb[2], halo)

            # Sombra sutil sob o controle
            d_sh = _ds4_body_sdf(nx, ny - 0.05)
            if d_sh < 0.14:
                sh_a = (1.0 - _smoothstep(-0.04, 0.13, d_sh)) * (0.28 if dimmed else 0.45)
                _blend(col, 0.0, 0.0, 0.0, sh_a)

            # Corpo principal do controle
            d_body = _ds4_body_sdf(nx, ny)
            a_body = 1.0 - _smoothstep(-0.016, 0.016, d_body)

            if a_body > 0.001:
                # Gradiente matte-black do chassi
                shade = _clamp(0.55 - ny * 0.55 - abs(nx) * 0.12, 0.0, 1.0)
                if dimmed:
                    br = 0.16 + 0.07 * shade
                    bg_c = 0.17 + 0.07 * shade
                    bb = 0.20 + 0.08 * shade
                else:
                    br = 0.11 + 0.13 * shade
                    bg_c = 0.12 + 0.14 * shade
                    bb = 0.15 + 0.16 * shade
                _blend(col, br, bg_c, bb, a_body)

                # Highlight de borda superior (rim light)
                if ny < 0.15:
                    rim = (1.0 - _smoothstep(0.0, 0.045, abs(d_body + 0.015))) * _clamp(
                        (-ny + 0.15) * 1.4
                    )
                    if rim > 0.01:
                        _blend(col, 0.58, 0.62, 0.72, rim * (0.14 if dimmed else 0.30) * a_body)

                # Reflexo sutil da lightbar no topo do controle
                if lightbar_hex and not dimmed and ny < -0.10:
                    d_ref = _sd_capsule(nx, ny, -0.22, -0.30, 0.22, -0.30, 0.01)
                    ref = math.exp(-max(d_ref, 0.0) * 10.0) * 0.38
                    if ref > 0.01:
                        _blend(col, lb_rgb[0], lb_rgb[1], lb_rgb[2], ref * a_body)

                # Touchpad central
                d_tp = _sd_rounded_box(nx, ny, 0.0, -0.155, 0.21, 0.115, 0.025)
                a_tp = 1.0 - _smoothstep(-0.012, 0.012, d_tp)
                if a_tp > 0.001:
                    tp_v = 0.12 if dimmed else 0.085
                    _blend(col, tp_v, tp_v + 0.005, tp_v + 0.015, a_tp * a_body)
                    # Contorno sutil do touchpad
                    tp_edge = 1.0 - _smoothstep(0.0, 0.018, abs(d_tp))
                    _blend(col, 0.32, 0.35, 0.42, tp_edge * 0.45 * a_body)

                # Lightbar brilhante no topo do touchpad
                d_lb = _sd_capsule(nx, ny, -0.17, -0.275, 0.17, -0.275, 0.020)
                a_lb = 1.0 - _smoothstep(-0.010, 0.010, d_lb)
                if a_lb > 0.001:
                    if dimmed:
                        _blend(col, 0.25, 0.27, 0.32, a_lb * a_body)
                    else:
                        # Núcleo claro + cor vibrante
                        _blend(
                            col,
                            min(lb_rgb[0] * 1.25 + 0.18, 1.0),
                            min(lb_rgb[1] * 1.25 + 0.18, 1.0),
                            min(lb_rgb[2] * 1.25 + 0.18, 1.0),
                            a_lb * a_body,
                        )

                # Botão PS central (pequeno círculo)
                d_ps = _sd_circle(nx, ny, 0.0, 0.09, 0.045)
                a_ps = 1.0 - _smoothstep(-0.010, 0.010, d_ps)
                if a_ps > 0.001:
                    _blend(col, 0.08, 0.09, 0.11, a_ps * a_body)
                    ps_ring = 1.0 - _smoothstep(0.0, 0.014, abs(d_ps))
                    _blend(col, 0.35, 0.38, 0.46, ps_ring * 0.5 * a_body)

                # Analógicos esquerdo e direito
                for sx in (-0.23, 0.23):
                    d_st_out = _sd_circle(nx, ny, sx, 0.125, 0.115)
                    a_st_out = 1.0 - _smoothstep(-0.012, 0.012, d_st_out)
                    if a_st_out > 0.001:
                        # Base do analógico
                        _blend(col, 0.07, 0.08, 0.10, a_st_out * a_body)
                        # Topo côncavo + anel
                        d_st_in = _sd_circle(nx, ny, sx, 0.120, 0.082)
                        a_st_in = 1.0 - _smoothstep(-0.010, 0.010, d_st_in)
                        if a_st_in > 0.001:
                            sv = 0.21 if dimmed else 0.18
                            _blend(col, sv, sv + 0.01, sv + 0.03, a_st_in * a_body)
                        st_ring = 1.0 - _smoothstep(0.0, 0.016, abs(d_st_in))
                        _blend(col, 0.42, 0.46, 0.54, st_ring * (0.28 if dimmed else 0.50) * a_body)

                # D-pad (lado esquerdo)
                d_dp_h = _sd_rounded_box(nx, ny, -0.49, -0.11, 0.125, 0.038, 0.014)
                d_dp_v = _sd_rounded_box(nx, ny, -0.49, -0.11, 0.038, 0.125, 0.014)
                d_dp = min(d_dp_h, d_dp_v)
                a_dp = 1.0 - _smoothstep(-0.010, 0.010, d_dp)
                if a_dp > 0.001:
                    dv = 0.24 if dimmed else 0.27
                    _blend(col, dv, dv + 0.01, dv + 0.03, a_dp * a_body)

                # 4 Botões PlayStation (lado direito: △ verde, ○ rosa/vermelho, × azul, □ lilás)
                face_buttons = [
                    (0.49, -0.21, (0.29, 0.87, 0.50)),  # Triângulo (cima)
                    (0.59, -0.11, (0.98, 0.44, 0.52)),  # Círculo (direita)
                    (0.49, -0.01, (0.38, 0.65, 0.98)),  # X (baixo)
                    (0.39, -0.11, (0.75, 0.52, 0.99)),  # Quadrado (esquerda)
                ]
                for bx, by, bcol in face_buttons:
                    d_btn = _sd_circle(nx, ny, bx, by, 0.046)
                    a_btn = 1.0 - _smoothstep(-0.010, 0.010, d_btn)
                    if a_btn > 0.001:
                        _blend(col, 0.09, 0.10, 0.13, a_btn * a_body)
                        # Símbolo colorido interno
                        d_sym = _sd_circle(nx, ny, bx, by, 0.022)
                        a_sym = 1.0 - _smoothstep(-0.008, 0.008, d_sym)
                        if a_sym > 0.001:
                            if dimmed:
                                _blend(col, 0.34, 0.36, 0.42, a_sym * 0.65 * a_body)
                            else:
                                _blend(col, bcol[0], bcol[1], bcol[2], a_sym * 0.92 * a_body)

            idx = (py * sw + px) * 4
            hi[idx] = int(_clamp(col[0]) * 255 + 0.5)
            hi[idx + 1] = int(_clamp(col[1]) * 255 + 0.5)
            hi[idx + 2] = int(_clamp(col[2]) * 255 + 0.5)
            hi[idx + 3] = int(_clamp(col[3]) * 255 + 0.5)

    # Downsample 2x2 com box filter (premultiplied alpha)
    out = bytearray(width * height * 4)
    for y in range(height):
        for x in range(width):
            r_sum = g_sum = b_sum = a_sum = 0.0
            for dy in range(ss):
                row_off = (y * ss + dy) * sw
                for dx in range(ss):
                    i = (row_off + (x * ss + dx)) * 4
                    a = hi[i + 3] / 255.0
                    r_sum += (hi[i] / 255.0) * a
                    g_sum += (hi[i + 1] / 255.0) * a
                    b_sum += (hi[i + 2] / 255.0) * a
                    a_sum += a
            n = ss * ss
            a_avg = a_sum / n
            o = (y * width + x) * 4
            if a_avg > 1e-6:
                out[o] = int(_clamp(r_sum / a_sum) * 255 + 0.5)
                out[o + 1] = int(_clamp(g_sum / a_sum) * 255 + 0.5)
                out[o + 2] = int(_clamp(b_sum / a_sum) * 255 + 0.5)
                out[o + 3] = int(_clamp(a_avg) * 255 + 0.5)

    return _encode_png(width, height, bytes(out))


def build_ico(png_blobs: list[tuple[int, bytes]]) -> bytes:
    """Empacota PNGs em um arquivo .ico multi-resolução compatível com Windows 11."""
    count = len(png_blobs)
    header = struct.pack("<HHH", 0, 1, count)
    offset = 6 + 16 * count
    entries = bytearray()
    payload = bytearray()
    for size, blob in png_blobs:
        dim = 0 if size >= 256 else size
        entries.extend(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset))
        payload.extend(blob)
        offset += len(blob)
    return header + bytes(entries) + bytes(payload)


def generate_all() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)

    specs = [
        ("ds4_blue.png", 92, 66, "#0044FF", False, None),
        ("ds4_purple.png", 92, 66, "#9D00FF", False, None),
        ("ds4_cyan.png", 92, 66, "#00FFFF", False, None),
        ("ds4_green.png", 92, 66, "#00FF00", False, None),
        ("ds4_pink.png", 92, 66, "#FF007F", False, None),
        ("ds4_red.png", 92, 66, "#FF0000", False, None),
        ("ds4_orange.png", 92, 66, "#FF4000", False, None),
        ("ds4_yellow.png", 92, 66, "#FFD500", False, None),
        ("ds4_white.png", 92, 66, "#FFFFFF", False, None),
        ("ds4_charging.png", 92, 66, "#10B981", False, None),
        ("ds4_offline.png", 92, 66, None, True, None),
    ]
    for filename, w, h, lb, dim, bg in specs:
        data = render_ds4_png(w, h, lb, dimmed=dim, badge_bg_hex=bg)
        (ASSETS_DIR / filename).write_bytes(data)

    # Ícone de aplicativo / atalho do Windows (.ico)
    ico_sizes = [64, 32, 16]
    ico_blobs = [
        (s, render_ds4_png(s, s, "#3B82F6", dimmed=False, badge_bg_hex="#181A22"))
        for s in ico_sizes
    ]
    (ASSETS_DIR / "app_icon.ico").write_bytes(build_ico(ico_blobs))
    # Também salva PNG 32x32 para o ícone da janela Tkinter
    (ASSETS_DIR / "app_icon.png").write_bytes(ico_blobs[1][1])


if __name__ == "__main__":
    generate_all()
    print(f"Assets gerados com sucesso em: {ASSETS_DIR}")
