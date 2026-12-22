from __future__ import annotations

"""手勢 3D 預覽：拖拉旋轉 / 捏合縮放 / 平移本地模型線框（原創實作）。

- 沿用既有手勢模組（jarvis/hands.py 的 classify_hand / HandState）：
  預覽啟用時手勢只作用於預覽變換，不送滑鼠、不擴大桌面控制權限；
  預覽關閉時手勢行為與既有一致（滑鼠控制）。
- 模型來源：內建範例幾何（立方體＋反應爐環線框），或本地 .obj 檔
  （只解析 v/f 幾何、頂點數有上限，不執行檔案內容）。
  不接 3D 列印機、不做送印啟動。
- 變換數學純邏輯可測：yaw/pitch 旋轉、scale 縮放、pan 平移，
  全部有邊界夾制，避免轉到背面奇異點或縮放失控。
- 渲染：HUD canvas 與手勢攝影機畫面共用 project_points 投影，
  輕量線框、無新依賴，筆電等級硬體可負擔。
"""

import math
import threading
from dataclasses import dataclass, replace
from pathlib import Path

PITCH_LIMIT_DEG = 80.0
SCALE_MIN, SCALE_MAX = 0.4, 3.0
PAN_LIMIT = 0.6
MAX_OBJ_VERTICES = 20000


def _clamp(value: float, low: float, high: float) -> float:
    return min(max(value, low), high)


@dataclass(frozen=True)
class PreviewTransform:
    yaw_deg: float = -24.0
    pitch_deg: float = 18.0
    scale: float = 1.0
    pan_x: float = 0.0   # -PAN_LIMIT..PAN_LIMIT（相對畫面寬比例）
    pan_y: float = 0.0

    def rotated(self, dyaw_deg: float, dpitch_deg: float) -> "PreviewTransform":
        return replace(
            self,
            yaw_deg=(self.yaw_deg + dyaw_deg) % 360.0,
            pitch_deg=_clamp(self.pitch_deg + dpitch_deg,
                             -PITCH_LIMIT_DEG, PITCH_LIMIT_DEG),
        )

    def scaled(self, factor: float) -> "PreviewTransform":
        if factor <= 0:
            return self
        return replace(self, scale=_clamp(self.scale * factor, SCALE_MIN, SCALE_MAX))

    def panned(self, dx: float, dy: float) -> "PreviewTransform":
        return replace(
            self,
            pan_x=_clamp(self.pan_x + dx, -PAN_LIMIT, PAN_LIMIT),
            pan_y=_clamp(self.pan_y + dy, -PAN_LIMIT, PAN_LIMIT),
        )

    def as_dict(self) -> dict:
        return {"yaw_deg": round(self.yaw_deg, 2),
                "pitch_deg": round(self.pitch_deg, 2),
                "scale": round(self.scale, 3),
                "pan_x": round(self.pan_x, 3),
                "pan_y": round(self.pan_y, 3)}


# 內建範例幾何：立方體 8 頂點 12 邊
CUBE_VERTICES = [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
CUBE_EDGES = [(0, 1), (0, 2), (0, 4), (1, 3), (1, 5), (2, 3),
              (2, 6), (3, 7), (4, 5), (4, 6), (5, 7), (6, 7)]


def sample_geometry() -> tuple[list, list]:
    """範例模型：立方體＋外圈反應爐環（16 段圓），無外部檔案即可預覽。"""
    vertices = list(CUBE_VERTICES)
    edges = list(CUBE_EDGES)
    ring_start = len(vertices)
    segments = 16
    for i in range(segments):
        a = i / segments * 2 * math.pi
        vertices.append((1.7 * math.cos(a), 1.7 * math.sin(a), 0.0))
        edges.append((ring_start + i, ring_start + (i + 1) % segments))
    return vertices, edges


def load_obj(path: str | Path) -> tuple[list, list]:
    """解析本地 .obj 的 v/f 幾何成線框邊。只讀幾何、不執行內容。

    頂點超過上限或格式不符拋 ValueError；面索引支援 v/vt/vn 寫法。
    """
    vertices: list[tuple[float, float, float]] = []
    edges: set[tuple[int, int]] = set()
    for line in Path(path).read_text(encoding="utf-8", errors="ignore").splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "v" and len(parts) >= 4:
            vertices.append((float(parts[1]), float(parts[2]), float(parts[3])))
            if len(vertices) > MAX_OBJ_VERTICES:
                raise ValueError(f"模型頂點超過上限 {MAX_OBJ_VERTICES}")
        elif parts[0] == "f" and len(parts) >= 4:
            idx = []
            for token in parts[1:]:
                raw = int(token.split("/")[0])
                idx.append(raw - 1 if raw > 0 else len(vertices) + raw)
            for a, b in zip(idx, idx[1:] + idx[:1]):
                if 0 <= a < len(vertices) and 0 <= b < len(vertices) and a != b:
                    edges.add((min(a, b), max(a, b)))
    if not vertices:
        raise ValueError("模型檔沒有頂點資料")
    # 正規化到約 [-1,1]，讓不同尺寸模型都能進預覽框
    extent = max(max(abs(c) for c in v) for v in vertices) or 1.0
    vertices = [(x / extent, y / extent, z / extent) for x, y, z in vertices]
    return vertices, sorted(edges)


def project_points(vertices, transform: PreviewTransform,
                   width: float, height: float) -> list[tuple[float, float]]:
    """透視投影：yaw(Y 軸)→pitch(X 軸)旋轉後投影到畫面座標。"""
    yaw = math.radians(transform.yaw_deg)
    pitch = math.radians(transform.pitch_deg)
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    base = min(width, height) * 0.26 * transform.scale
    cx = width / 2 + transform.pan_x * width
    cy_screen = height / 2 + transform.pan_y * height
    points = []
    for x, y, z in vertices:
        x1 = x * cy + z * sy
        z1 = -x * sy + z * cy
        y2 = y * cp - z1 * sp
        z2 = y * sp + z1 * cp
        depth = 4.0 / max(4.0 - z2, 0.5)  # 簡單透視，夾制避免除以近零
        points.append((cx + x1 * base * depth, cy_screen - y2 * base * depth))
    return points


class GesturePreviewController:
    """把手勢狀態轉成預覽變換。只改預覽，不碰滑鼠/桌面。

    對應（預覽啟用時）：
    - 握拳 FIST 移動：拖拉旋轉（yaw/pitch）
    - 捏合 PINCH 改變捏合距離：縮放
    - V 手勢 VICTORY 移動：平移
    - 其他/無手：放開錨點，下次重新抓取不跳動
    """

    ROTATE_DEG_PER_UNIT = 220.0   # 指尖移動 1.0（全畫面）對應角度
    PAN_PER_UNIT = 0.9

    def __init__(self) -> None:
        self.enabled = False
        self.transform = PreviewTransform()
        self.model_name = "範例幾何（立方體＋反應爐環）"
        self.vertices, self.edges = sample_geometry()
        self._lock = threading.Lock()
        self._anchor: tuple[float, float] | None = None
        self._anchor_gesture = None
        self._anchor_pinch: float | None = None

    def set_enabled(self, enabled: bool) -> bool:
        with self._lock:
            self.enabled = enabled
            self._anchor = None
            self._anchor_gesture = None
            self._anchor_pinch = None
            return self.enabled

    def reset(self) -> PreviewTransform:
        with self._lock:
            self.transform = PreviewTransform()
            return self.transform

    def load_model(self, path: str | Path) -> str:
        vertices, edges = load_obj(path)
        with self._lock:
            self.vertices, self.edges = vertices, edges
            self.model_name = Path(path).name
            self.transform = PreviewTransform()
            return self.model_name

    def apply_drag(self, dx: float, dy: float) -> PreviewTransform:
        """滑鼠拖拉等非手勢輸入共用入口（HUD 預覽畫布）。"""
        with self._lock:
            self.transform = self.transform.rotated(
                dx * self.ROTATE_DEG_PER_UNIT, dy * self.ROTATE_DEG_PER_UNIT)
            return self.transform

    def apply_scale(self, factor: float) -> PreviewTransform:
        with self._lock:
            self.transform = self.transform.scaled(factor)
            return self.transform

    def feed(self, gesture, index_tip: tuple[float, float],
             pinch_distance: float) -> PreviewTransform:
        """餵一幀手勢（hands.HandState 欄位）；停用時零行為改變。"""
        with self._lock:
            if not self.enabled:
                return self.transform
            name = getattr(gesture, "value", str(gesture))
            if name not in ("fist", "pinch", "victory"):
                self._anchor = None
                self._anchor_gesture = None
                self._anchor_pinch = None
                return self.transform
            if self._anchor is None or self._anchor_gesture != name:
                self._anchor = index_tip
                self._anchor_gesture = name
                self._anchor_pinch = pinch_distance
                return self.transform
            dx = index_tip[0] - self._anchor[0]
            dy = index_tip[1] - self._anchor[1]
            if name == "fist":
                self.transform = self.transform.rotated(
                    dx * self.ROTATE_DEG_PER_UNIT, dy * self.ROTATE_DEG_PER_UNIT)
                self._anchor = index_tip
            elif name == "victory":
                self.transform = self.transform.panned(
                    dx * self.PAN_PER_UNIT, dy * self.PAN_PER_UNIT)
                self._anchor = index_tip
            elif name == "pinch":
                if self._anchor_pinch and pinch_distance > 0:
                    self.transform = self.transform.scaled(
                        pinch_distance / self._anchor_pinch)
                self._anchor_pinch = pinch_distance
                self._anchor = index_tip
            return self.transform

    def status(self) -> dict:
        with self._lock:
            return {"preview_enabled": self.enabled,
                    "preview_model": self.model_name,
                    "preview_transform": self.transform.as_dict(),
                    "preview_vertices": [list(v) for v in self.vertices],
                    "preview_edges": [list(e) for e in self.edges]}


_PREVIEW_ON = ("開啟手勢預覽", "啟動手勢預覽", "開啟3d預覽", "開啟三d預覽",
               "手勢預覽", "3d預覽", "三維預覽")
_PREVIEW_OFF = ("關閉手勢預覽", "關閉3d預覽", "結束預覽", "關閉預覽")


def parse_preview_command(text: str) -> str | None:
    """回傳 'on' / 'off' / 'reset' / None。"""
    compact = text.replace(" ", "").lower()
    if "重置預覽" in compact or "預覽重置" in compact:
        return "reset"
    if any(w in compact for w in _PREVIEW_OFF):
        return "off"
    if any(w in compact for w in _PREVIEW_ON):
        return "on"
    return None
