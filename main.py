from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from jarvis.actions import execute_confirmed, route_command
from jarvis.brain import Brain
from jarvis.eyes import ScreenEyes, extract_screen_question, is_screen_question
from jarvis.audit import AuditLog
from jarvis.memory import MemoryStore
from jarvis.mouth import Mouth
from jarvis.permissions import classify as permission_level
from jarvis.tasks import TaskStore

ROOT = Path(__file__).resolve().parent


def load_config() -> dict:
    path = ROOT / "config.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


class Jarvis:
    def __init__(self, config: dict, speak: bool = True) -> None:
        self.config = config
        self.config = config
        self.brain = Brain(
            base_url=config.get("ollama_url", "http://127.0.0.1:11434"),
            model=config.get("ollama_model", "qwen3:14b"),
        )
        self.mouth = Mouth(
            rate=int(config.get("tts_rate", 185)),
            volume=float(config.get("tts_volume", 1.0)),
            enabled=speak,
            engine=str(config.get("tts_engine", "auto")),
            edge_voice=str(config.get("tts_voice", "zh-TW-YunJheNeural")),
            kokoro_voice=str(config.get("kokoro_voice", "zm_012")),
            kokoro_repo=str(
                config.get("kokoro_repo", "hexgrad/Kokoro-82M-v1.1-zh")
            ),
        )
        self.eyes = ScreenEyes(
            base_url=config.get("ollama_url", "http://127.0.0.1:11434"),
            model=config.get("vision_model", "qwen2.5vl:7b"),
        )
        self.memory = MemoryStore(ROOT / "data" / "memory.json")
        self.tasks = TaskStore(ROOT / "data" / "tasks.json")
        self.brain.memory_context = self.memory.context_block()
        self.audit = AuditLog(ROOT / "data" / "audit.jsonl")
        self.pending = ""
        self.pending_desktop = None
        from jarvis.desktop_control import DesktopControl

        self.desktop = DesktopControl(config, audit=self.audit)
        self.wake_words = [str(w).lower() for w in config.get("wake_words", ["賈維斯", "jarvis"])]
        self.require_wake_word = bool(config.get("require_wake_word", False))
        self.address = str(config.get("user_name", "你"))
        from jarvis.gesture_preview import GesturePreviewController
        from jarvis.holo_desk import HoloDesk

        self.holo = HoloDesk()
        self.preview = GesturePreviewController()
        self.state = "STANDBY 待命"

    def handle(self, raw_text: str) -> bool:
        before = len(self.mouth.history)
        keep_going = self._dispatch(raw_text)
        if raw_text.strip():
            reply = "\n".join(self.mouth.history[before:])
            self.audit.log(raw_text.strip(), reply, permission_level(raw_text))
        return keep_going

    def _dispatch(self, raw_text: str) -> bool:
        """Return False when the user asks Jarvis to exit."""
        text = raw_text.strip()
        if not text:
            return True
        print(f"你：{text}")
        lowered = text.lower()

        if self.pending_desktop:
            if any(word in text for word in ("確認", "是", "好", "執行")) and "取消" not in text:
                pending, self.pending_desktop = self.pending_desktop, None
                self.mouth.say(self.desktop.execute_confirmed(pending).reply)
                return True
            if any(word in text for word in ("取消", "不要", "算了")):
                self.pending_desktop = None
                self.mouth.say("已取消。")
                return True

        if self.pending:
            if any(word in text for word in ("確認", "是", "好", "執行")) and "取消" not in text:
                result = execute_confirmed(self.pending)
                self.pending = ""
                self.mouth.say(result.reply)
                return True
            if any(word in text for word in ("取消", "不要", "算了")):
                self.pending = ""
                self.mouth.say("已取消。")
                return True

        if any(word in text for word in ("結束程式", "關閉賈維斯", "你先休息", "退出")):
            self.mouth.say(f"好的，{self.address}。我先待命。")
            return False

        if self.require_wake_word:
            matched = next((w for w in self.wake_words if w in lowered), None)
            if not matched:
                print("[忽略] 未偵測到喚醒詞。")
                return True
            text = lowered.replace(matched, "", 1).strip(" ，,：:")
            if not text:
                self.mouth.say(f"我在，{self.address}。請下指令。")
                return True

        if self.handle_local(text):
            return True

        if is_screen_question(text):
            self.mouth.say("正在看你的螢幕，稍等。")
            self.mouth.say(self.eyes.ask(extract_screen_question(text)))
            return True

        if self.desktop.enabled:
            from jarvis.desktop_control import parse_desktop_command

            parsed = parse_desktop_command(text)
            if parsed:
                action, app, target, typed = parsed
                if action == "snapshot":
                    self.mouth.say(self.desktop.snapshot(app).reply)
                else:
                    req = self.desktop.request_action(action, app, target, typed)
                    if req.requires_confirmation:
                        self.pending_desktop = req.pending
                    self.mouth.say(req.reply)
                return True

        result = route_command(text)
        if result.handled:
            if result.requires_confirmation:
                self.pending = result.pending
            self.mouth.say(result.reply)
            return True

        self.mouth.say(self.brain.ask(text))
        return True

    def handle_local(self, text: str) -> bool:
        """Memory / tasks / daily-report commands from the merged spec."""
        compact = text.replace(" ", "")
        from jarvis.gesture_preview import parse_preview_command
        from jarvis.holo_desk import parse_holo_command, holo_reply

        holo_action = parse_holo_command(text)
        if holo_action:
            mode = self.holo.apply(holo_action)
            self.state = "HOLO DESK 全息桌面" if self.holo.is_holo else "STANDBY 待命"
            self.mouth.say(holo_reply(mode, self.address))
            return True
        preview_action = parse_preview_command(text)
        if preview_action:
            if preview_action == "on":
                self.preview.set_enabled(True)
                self.mouth.say("手勢 3D 預覽已開啟：握拳拖拉旋轉、捏合縮放、V 手勢平移。預覽只作用於介面，不控制桌面。")
            elif preview_action == "off":
                self.preview.set_enabled(False)
                self.mouth.say("手勢 3D 預覽已關閉。")
            else:
                self.preview.reset()
                self.mouth.say("預覽視角已重置。")
            return True
        if any(word in compact for word in ("防火牆檢查", "防火牆狀態", "網路暴露", "監聽埠")):
            from jarvis.firewall_guard import check as firewall_check, format_report

            report = firewall_check()
            reply = format_report(report, address=self.address)
            self.audit.log(text, reply, 1, source="firewall-guard")
            self.mouth.say(reply)
            return True
        if compact.startswith("記住"):
            content = text[text.find("記住") + 2 :].strip(" ，,：:")
            if content:
                self.memory.add(content)
                self.brain.memory_context = self.memory.context_block()
                self.mouth.say(f"記住了：{content}")
                return True
        if compact.startswith(("你記得", "查詢記憶", "搜尋記憶")):
            query = text
            for prefix in ("你記得", "查詢記憶", "搜尋記憶"):
                query = query.replace(prefix, "")
            hits = self.memory.search(query.strip(" ，,：:？?"))
            if hits:
                self.mouth.say("我記得：" + "；".join(h["content"] for h in hits))
            else:
                self.mouth.say("記憶裡沒有相關紀錄。")
            return True
        if compact.startswith(("新增待辦", "加入待辦", "提醒我")):
            title = text
            for prefix in ("新增待辦", "加入待辦", "提醒我"):
                if prefix in title:
                    title = title.split(prefix, 1)[1]
                    break
            title = title.strip(" ，,：:")
            if title:
                self.tasks.add(title)
                self.mouth.say(f"已加入待辦：{title}")
                return True
        if any(word in compact for word in ("待辦清單", "我的待辦", "有哪些待辦")):
            self.mouth.say(self.tasks.summary())
            return True
        if compact.startswith("完成待辦"):
            query = text.split("完成待辦", 1)[1].strip(" ，,：:")
            done = self.tasks.complete(query)
            self.mouth.say(f"完成：{done['title']}" if done else "找不到這項待辦。")
            return True
        if any(word in compact for word in ("迭代", "淘汰", "新產品")):
            from jarvis.evolve import evolve

            self.mouth.say(evolve(self.audit.recent(200)))
            return True
        if any(word in compact for word in ("今日報告", "開發報告", "進度報告")):
            self.mouth.say(self.daily_report())
            return True
        return False

    def daily_report(self) -> str:
        from datetime import datetime

        folder = ROOT / "reports"
        folder.mkdir(exist_ok=True)
        path = folder / f"{datetime.now():%Y-%m-%d}.md"
        open_tasks = self.tasks.open_tasks()
        memories = self.memory.search("", limit=20)
        lines = [
            f"# J.A.R.V.I.S. 每日報告 {datetime.now():%Y-%m-%d %H:%M}",
            "",
            f"## 待辦（{len(open_tasks)} 項未完成）",
            *[f"- {t['title']}" for t in open_tasks],
            "",
            f"## 長期記憶（最近 {len(memories)} 筆）",
            *[f"- [{m['category']}] {m['content']}（{m['updated_at']}）" for m in memories],
            "",
            "## 說明",
            "四角色（發想/製作/連結/驗收）目前由單一本地模型依序模擬，未宣稱獨立代理全天候運作。",
            "無排程自動執行紀錄時，本報告只彙整本地待辦與記憶，不捏造開發進度。",
        ]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return f"今日報告已產生：{path}。未完成待辦 {len(open_tasks)} 項。"

    def close(self) -> None:
        self.mouth.close()


def text_loop(jarvis: Jarvis) -> None:
    print("文字模式：輸入指令，輸入「退出」結束。")
    while True:
        try:
            text = input("\n你 > ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not jarvis.handle(text):
            break


def voice_loop(jarvis: Jarvis, config: dict, wake: bool = False) -> None:
    from jarvis.ears import Ears

    ears = Ears(
        model=config.get("whisper_model", "large-v3-turbo"),
        device=config.get("whisper_device", "cuda"),
        compute_type=config.get("whisper_compute_type", "float16"),
        language=config.get("language", "zh"),
        engine=config.get("ears_engine", "sensevoice"),
    )
    listener = None
    if wake:
        try:
            from jarvis.wake import WakeWordListener

            listener = WakeWordListener(
                model_name=str(config.get("wake_model", "hey_jarvis")),
                model_path=str(config.get("wake_model_path", "")),
                threshold=float(config.get("wake_threshold", 0.55)),
            )
            listener._load()  # 提早暴露缺套件/缺模型問題
        except Exception as exc:
            print(f"[喚醒詞不可用，退回按 Enter 模式] {exc}")
            listener = None

    gate = None
    if config.get("voiceprint_enabled"):
        from jarvis.voiceprint import VoiceprintGate

        gate = VoiceprintGate(threshold=float(config.get("voiceprint_threshold", 0.70)))
        if not gate.enrolled:
            # fail-closed：已啟用門禁卻沒錄入時直接停用語音指令，不退回無門禁。
            print("[聲紋] 尚未錄入，語音指令停用。請先執行 python main.py --enroll-voice。")
            return
        elif not gate.unlock():
            print("[聲紋] 未解鎖，語音指令停用。")
            return
        else:
            print("[聲紋] 門禁啟用：只接受你的聲音。")
    barge = None
    if config.get("barge_in_enabled"):
        from jarvis.barge_in import BargeInMonitor, VadGate

        barge = BargeInMonitor(
            jarvis.mouth,
            gate=VadGate(threshold_rms=float(config.get("barge_in_threshold_rms", 900))),
        )
        if not barge.start():
            barge = None  # 無麥克風/缺套件優雅降級
    jarvis.mouth.say(f"系統上線。{jarvis.address}，我在待命。")
    follow_up = float(config.get("follow_up_seconds", 6))
    while True:
        try:
            if listener is not None:
                listener.wait_for_wake()
                print("[喚醒] Hey Jarvis")
                jarvis.mouth.say(f"我在，{jarvis.address}。")
            else:
                input("\n按 Enter 開始說話（Ctrl+C 結束）……")
            # 喚醒後聽第一句；回答完在 follow_up 秒內可直接追問，不用再喚醒。
            first = True
            while True:
                text, wav = ears.listen_with_audio(
                    wait_for_voice_seconds=None if first else follow_up
                )
                first = False
                if gate is not None and text:
                    from jarvis.voiceprint import allows

                    ok, score = allows(gate, text, wav)
                    if score is not None:
                        print(f"[聲紋] 相似度 {score:.2f}（門檻 {gate.threshold:.2f}）")
                    if not ok:
                        jarvis.mouth.say("聲紋不符，這句指令我不執行。")
                        if wav is not None:
                            wav.unlink(missing_ok=True)
                        break
                if wav is not None:
                    wav.unlink(missing_ok=True)
                if not text:
                    break
                if not jarvis.handle(text):
                    return
                if barge is not None:
                    # 播放中可插話打斷；打斷後直接進下一輪聆聽（聲紋門禁照常）
                    if barge.wait_while_speaking():
                        print("[插話] 已打斷播放，請說。")
                    barge.clear_trigger()
                if listener is None:
                    break
        except KeyboardInterrupt:
            break
        except Exception as exc:
            print(f"[語音錯誤] {exc}")
            continue


def start_scheduler(jarvis: Jarvis) -> None:
    """Daily 20:00 report (merged spec), in-process; no external service."""
    import threading
    import time
    from datetime import datetime

    def run() -> None:
        done_for = ""
        done_routines: set[str] = set()
        while True:
            now = datetime.now()
            today = f"{now:%Y-%m-%d}"
            if now.hour == 20 and now.minute == 0 and done_for != today:
                done_for = today
                jarvis.mouth.say(jarvis.daily_report())
            time.sleep(20)

    threading.Thread(target=run, daemon=True, name="jarvis-scheduler").start()


def main() -> int:
    parser = argparse.ArgumentParser(description="本地 J.A.R.V.I.S.：語音 + 手勢 + Ollama")
    parser.add_argument("--text", action="store_true", help="只用文字輸入")
    parser.add_argument("--gesture", action="store_true", help="啟用攝影機手勢控制")
    parser.add_argument("--gesture-only", action="store_true", help="只跑手勢控制")
    parser.add_argument("--wake", action="store_true", help='常駐喚醒詞 "Hey Jarvis"')
    parser.add_argument("--hud", action="store_true", help="啟動電影風 HUD 介面（127.0.0.1:8765）")
    parser.add_argument("--schedule", action="store_true", help="每日 20:00 自動產生開發報告")
    parser.add_argument("--no-tts", action="store_true", help="不朗讀回覆")
    parser.add_argument("--movie", action="store_true", help="電影模式：HUD+喚醒+手勢+排程全開，開機問候")
    parser.add_argument("--bluetooth", action="store_true", help="本次啟用藍牙遙控（手機當遙控器，白名單+HMAC，預設關閉）")
    parser.add_argument("--desktop", action="store_true", help="本次啟用桌面控制（agent-desktop，白名單程式，預設關閉；須從桌面工作階段啟動）")
    parser.add_argument("--bluetooth-setup", action="store_true", help="產生藍牙遙控共享密鑰（本地 data/，不進 repo）")
    parser.add_argument("--bluetooth-allow", metavar="DEVICE_ID", help="把裝置識別碼加入藍牙遙控白名單")
    parser.add_argument("--enroll-voice", action="store_true", help="錄入聲紋（3 句，加密保存）")
    parser.add_argument("--reseal-voice", action="store_true", help="更換聲紋檔密碼")
    parser.add_argument("--evolve", action="store_true", help="自動迭代報告：新版監看、模組評分、淘汰建議")
    parser.add_argument("--evolve-apply", action="store_true", help="套用迭代：停用低分可選模組、更新登錄")
    parser.add_argument("--firewall-check", action="store_true", help="Firewall Guard 唯讀檢查：報告防火牆/監聽埠/暴露狀態，不改任何規則")
    parser.add_argument("--barge-in", action="store_true", help="本次啟用插話串流（播放中說話可打斷，預設關閉；無 AEC，建議戴耳機）")
    parser.add_argument("--clap-wake", action="store_true", help="本次啟用拍手喚醒＋迎賓（連拍兩下，預設關閉；只迎賓，不解鎖、不繞聲紋）")
    parser.add_argument("--holo", action="store_true", help="以 Holo desk 圓形全息工作台啟動 HUD（純介面切換）")
    parser.add_argument("--preview", action="store_true", help="啟動時開啟手勢 3D 預覽（範例幾何；手勢只作用於預覽）")
    parser.add_argument("--demo", action="store_true", help="不需麥克風/攝影機/模型，示範指令路由")
    args = parser.parse_args()

    if args.firewall_check:
        from jarvis.firewall_guard import check as firewall_check, format_report

        cfg = load_config()
        print(format_report(firewall_check(), address=str(cfg.get("user_name", ""))))
        return 0
    if args.evolve or args.evolve_apply:
        from jarvis.evolve import evolve

        print(evolve(apply=args.evolve_apply))
        return 0
    if args.bluetooth_setup or args.bluetooth_allow:
        from jarvis.bluetooth_remote import (
            BluetoothConfigError,
            allow_device,
            setup_local_file,
        )

        try:
            if args.bluetooth_setup:
                path, secret_hex = setup_local_file(ROOT)
                print(f"藍牙遙控密鑰已產生並存入 {path}（本地檔案，不進 repo）。")
                print("請把下面這串密鑰抄到手機端遙控頁面，抄完不要截圖外傳：")
                print(secret_hex)
                print("接著用手機連一次，從稽核日誌或手機 App 取得裝置識別碼後執行：")
                print("  python main.py --bluetooth-allow <裝置識別碼>")
            if args.bluetooth_allow:
                allowed = allow_device(ROOT, args.bluetooth_allow)
                print(f"白名單已更新（{len(allowed)} 台）。")
        except BluetoothConfigError as exc:
            print(f"[藍牙遙控] {exc}")
            return 1
        return 0
    if args.reseal_voice:
        from jarvis.voiceprint import reseal

        return reseal()
    if args.enroll_voice:
        from jarvis.voiceprint import enroll

        return enroll()
    if args.movie:
        args.hud = args.gesture = args.wake = args.schedule = True
    config = load_config()
    if args.bluetooth:
        config["bluetooth_remote_enabled"] = True
    if args.desktop:
        config["desktop_control_enabled"] = True
    if args.barge_in:
        config["barge_in_enabled"] = True
    if args.clap_wake:
        config["clap_wake_enabled"] = True
    if args.holo:
        args.hud = True
    jarvis = Jarvis(config, speak=not args.no_tts and not args.demo)
    hands = None
    try:
        if config.get("bluetooth_remote_enabled"):
            # 藍牙遙控：預設關閉；啟用時 fail-closed（設定不合法就不開
            # 藍牙通道，但不影響賈維斯本體）。指令只走白名單固定短語的
            # 確定性路由，不經 LLM；藍牙不解鎖、不繞過聲紋。
            import threading

            from jarvis.bluetooth_remote import (
                BluetoothConfigError,
                start_bluetooth_remote,
            )

            bt_lock = threading.Lock()

            def bt_executor(phrase: str) -> str:
                with bt_lock:
                    before = len(jarvis.mouth.history)
                    jarvis._dispatch(phrase)
                    return "\n".join(jarvis.mouth.history[before:])

            try:
                start_bluetooth_remote(config, ROOT, jarvis.audit, bt_executor)
            except BluetoothConfigError as exc:
                print(f"[藍牙遙控] 未啟動（fail-closed）：{exc}")
        if args.holo:
            jarvis.holo.apply("on")
            jarvis.state = "HOLO DESK 全息桌面"
        if args.preview:
            jarvis.preview.set_enabled(True)
        clap_monitor = None
        if config.get("clap_wake_enabled") and not args.demo:
            # 拍手喚醒：只迎賓＋稽核，不解鎖、不繞聲紋、不觸發工具。
            from jarvis.clap_wake import ClapDetector, ClapWakeMonitor, handle_clap_wake

            def on_clap() -> None:
                jarvis.state = "ONLINE 上線"
                handle_clap_wake(jarvis.address, jarvis.mouth.say, jarvis.audit)

            clap_monitor = ClapWakeMonitor(
                on_clap,
                detector=ClapDetector(
                    peak_threshold=float(config.get("clap_peak_threshold", 0.22)),
                    cooldown_seconds=float(config.get("clap_cooldown_seconds", 8.0)),
                ),
            )
            if clap_monitor.start():
                print("[拍手喚醒] 連拍兩下迎賓（只迎賓，不解鎖）。")
            else:
                clap_monitor = None
        if args.hud:
            import webbrowser

            from jarvis.hud import serve_hud

            port = int(config.get("hud_port", 8765))
            serve_hud(jarvis, port=port)
            print(f"[HUD] http://127.0.0.1:{port}")
            webbrowser.open(f"http://127.0.0.1:{port}")
        if args.schedule:
            start_scheduler(jarvis)
        if args.movie:
            from datetime import datetime
            h = datetime.now().hour
            greet = "早安" if h < 12 else "午安" if h < 18 else "晚安"
            jarvis.state = "ONLINE 上線"
            jarvis.mouth.say(f"{greet}，{jarvis.address}。所有系統上線，隨時待命。說 Hey Jarvis 就能叫我。")
        if args.gesture or args.gesture_only:
            from jarvis.hands import Hands

            hands = Hands(camera_index=int(config.get("camera_index", 0)),
                          preview_controller=jarvis.preview)
            hands.start()

        if args.demo:
            for command in ("賈維斯，現在幾點", "電腦狀態", "關閉視窗", "取消"):
                if not jarvis.handle(command):
                    break
        elif args.gesture_only:
            print("手勢模式運行中。在視窗按 Q，或在這裡按 Ctrl+C 結束。")
            assert hands is not None
            while hands.is_alive():
                hands.join(timeout=0.5)
        elif args.text:
            text_loop(jarvis)
        else:
            voice_loop(jarvis, config, wake=args.wake)
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        if hands:
            hands.stop()
        if 'clap_monitor' in locals() and clap_monitor:
            clap_monitor.stop()
        jarvis.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
