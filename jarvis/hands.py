from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from enum import Enum


class Gesture(str, Enum):
    NONE = "none"
    POINT = "point"          # 食指：移動滑鼠
    PINCH = "pinch"          # 拇指+食指捏合：點擊
    OPEN_PALM = "open_palm"  # 五指張開：暫停/恢復控制
    FIST = "fist"            # 握拳：按住拖曳
    VICTORY = "victory"      # 食指+中指：上下移動捲動


@dataclass(frozen=True)
class HandState:
    gesture: Gesture
    index_tip: tuple[float, float]
    pinch_distance: float


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def classify_hand(points: list[tuple[float, float]]) -> HandState:
    """points: MediaPipe 21 landmarks, normalized x/y. Pure logic, unit-testable."""
    if len(points) != 21:
        raise ValueError("需要 21 個手部關鍵點")

    # 四指：指尖比 PIP 關節更遠離手腕，視為伸直（不依賴畫面方向）。
    wrist = points[0]
    extended: dict[str, bool] = {}
    for name, tip, pip in (
        ("index", 8, 6),
        ("middle", 12, 10),
        ("ring", 16, 14),
        ("pinky", 20, 18),
    ):
        extended[name] = _dist(points[tip], wrist) > _dist(points[pip], wrist) * 1.12

    # 拇指：指尖離小指根部夠遠，視為張開。
    thumb_open = _dist(points[4], points[17]) > _dist(points[3], points[17]) * 1.08
    pinch = _dist(points[4], points[8])
    hand_scale = max(_dist(points[0], points[9]), 1e-6)
    pinch_ratio = pinch / hand_scale

    count = sum(extended.values())
    if pinch_ratio < 0.32 and extended["index"]:
        gesture = Gesture.PINCH
    elif count == 4 and thumb_open:
        gesture = Gesture.OPEN_PALM
    elif count == 0 and not thumb_open:
        gesture = Gesture.FIST
    elif extended["index"] and extended["middle"] and not extended["ring"] and not extended["pinky"]:
        gesture = Gesture.VICTORY
    elif extended["index"] and count == 1:
        gesture = Gesture.POINT
    else:
        gesture = Gesture.NONE
    return HandState(gesture, points[8], pinch_ratio)


class Hands(threading.Thread):
    """Webcam + MediaPipe Hands -> mouse control with an Iron-Man-style HUD."""

    def __init__(self, camera_index: int = 0, preview_controller=None) -> None:
        super().__init__(daemon=True, name="jarvis-hands")
        self.camera_index = camera_index
        # 手勢 3D 預覽控制器（可選）：預覽啟用時手勢只作用於預覽變換，
        # 不送滑鼠、不擴大桌面控制權限。
        self.preview_controller = preview_controller
        self.stop_event = threading.Event()
        self.enabled = True
        self.status = "初始化"

    def stop(self) -> None:
        self.stop_event.set()

    def run(self) -> None:  # noqa: C901 - camera loop is intentionally linear
        try:
            import cv2
            import mediapipe as mp
            import pyautogui
        except Exception as exc:
            self.status = f"手勢模組缺少套件：{exc}"
            print(f"[手勢停用] {exc}")
            return

        pyautogui.FAILSAFE = True  # 滑鼠甩到左上角可緊急停止 PyAutoGUI
        screen_w, screen_h = pyautogui.size()
        cap = cv2.VideoCapture(self.camera_index)
        if not cap.isOpened():
            self.status = "打不開攝影機"
            print("[手勢停用] 打不開攝影機，請檢查 camera_index 與權限。")
            return

        smooth_x, smooth_y = screen_w / 2, screen_h / 2
        last_gesture = Gesture.NONE
        gesture_since = time.time()
        last_click = 0.0
        dragging = False
        scroll_anchor_y: float | None = None
        fps_time, fps = time.time(), 0.0

        hands = mp.solutions.hands.Hands(
            static_image_mode=False,
            max_num_hands=1,
            model_complexity=1,
            min_detection_confidence=0.65,
            min_tracking_confidence=0.65,
        )
        draw = mp.solutions.drawing_utils
        style = mp.solutions.drawing_styles.get_default_hand_landmarks_style()

        while not self.stop_event.is_set():
            ok, frame = cap.read()
            if not ok:
                break
            frame = cv2.flip(frame, 1)  # 鏡像，符合直覺
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            result = hands.process(rgb)
            state = HandState(Gesture.NONE, (0.5, 0.5), 1.0)

            if result.multi_hand_landmarks:
                landmarks = result.multi_hand_landmarks[0]
                draw.draw_landmarks(frame, landmarks, mp.solutions.hands.HAND_CONNECTIONS, style)
                points = [(p.x, p.y) for p in landmarks.landmark]
                state = classify_hand(points)

            now = time.time()
            preview_active = bool(self.preview_controller
                                  and self.preview_controller.enabled)
            if preview_active:
                self.preview_controller.feed(state.gesture, state.index_tip,
                                             state.pinch_distance)
            if state.gesture != last_gesture:
                last_gesture = state.gesture
                gesture_since = now
                scroll_anchor_y = None
            held = now - gesture_since

            # 張開手掌維持 0.7 秒：切換控制開關，避免誤觸。
            if not preview_active and state.gesture == Gesture.OPEN_PALM and held > 0.7:
                self.enabled = not self.enabled
                gesture_since = now + 999  # 同一次張掌只切換一次
                print(f"[手勢] 控制{'啟用' if self.enabled else '暫停'}")

            if not preview_active and self.enabled and state.gesture in (Gesture.POINT, Gesture.PINCH, Gesture.FIST):
                # 中央 70% 區域映射全螢幕，手不用揮到畫面邊緣。
                nx = min(max((state.index_tip[0] - 0.15) / 0.70, 0.0), 1.0)
                ny = min(max((state.index_tip[1] - 0.15) / 0.70, 0.0), 1.0)
                smooth_x += (nx * screen_w - smooth_x) * 0.35
                smooth_y += (ny * screen_h - smooth_y) * 0.35
                pyautogui.moveTo(smooth_x, smooth_y, _pause=False)

            if not preview_active and self.enabled and state.gesture == Gesture.PINCH and now - last_click > 0.55:
                pyautogui.click(_pause=False)
                last_click = now
            if not preview_active and self.enabled and state.gesture == Gesture.FIST and not dragging and held > 0.15:
                pyautogui.mouseDown(_pause=False)
                dragging = True
            if dragging and state.gesture != Gesture.FIST:
                pyautogui.mouseUp(_pause=False)
                dragging = False
            if not preview_active and self.enabled and state.gesture == Gesture.VICTORY:
                if scroll_anchor_y is None:
                    scroll_anchor_y = state.index_tip[1]
                delta = scroll_anchor_y - state.index_tip[1]
                if abs(delta) > 0.035:
                    pyautogui.scroll(int(delta * 2400), _pause=False)
                    scroll_anchor_y = state.index_tip[1]

            # HUD
            h, w = frame.shape[:2]
            if preview_active:
                from jarvis.gesture_preview import project_points

                pts = project_points(self.preview_controller.vertices,
                                     self.preview_controller.transform, w, h)
                for a, b in self.preview_controller.edges:
                    cv2.line(frame, (int(pts[a][0]), int(pts[a][1])),
                             (int(pts[b][0]), int(pts[b][1])), (255, 210, 80), 2)
                cv2.putText(frame, "3D PREVIEW  FIST=ROTATE PINCH=SCALE V=PAN",
                            (24, 78), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 210, 80), 2)
            cx, cy = w // 2, h // 2
            color = (255, 210, 80) if self.enabled else (80, 80, 255)
            cv2.circle(frame, (cx, cy), 92, color, 2)
            cv2.circle(frame, (cx, cy), 68, color, 1)
            cv2.ellipse(frame, (cx, cy), (110, 110), int(now * 70) % 360, 0, 95, color, 3)
            fps = 0.9 * fps + 0.1 / max(now - fps_time, 1e-6)
            fps_time = now
            self.status = state.gesture.value
            cv2.putText(frame, "J.A.R.V.I.S.", (24, 42), cv2.FONT_HERSHEY_SIMPLEX, 1.0, color, 2)
            cv2.putText(
                frame,
                f"{'CONTROL ON' if self.enabled else 'PAUSED'}  {state.gesture.value.upper()}  {fps:.0f} FPS",
                (24, h - 28),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.72,
                color,
                2,
            )
            cv2.imshow("J.A.R.V.I.S. Vision - Q to close", frame)
            if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                break

        if dragging:
            try:
                import pyautogui

                pyautogui.mouseUp(_pause=False)
            except Exception:
                pass
        hands.close()
        cap.release()
        cv2.destroyAllWindows()
