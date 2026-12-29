"""말한 내용을 현재 입력창에 넣는 백그라운드 프로그램.

Ctrl+Win+H  녹음 시작/종료
Ctrl+Win+X  방금 결과 고치기
Ctrl+Win+J  기록 끄기/켜기

python app.py          실행
python app.py --stop   실행 중인 프로그램 종료
"""
import ctypes
import subprocess
import sys
import threading
import time
import wave
import winsound
from ctypes import wintypes

import numpy as np
import sounddevice as sd

import history
from dictate import HERE, SAMPLE_RATE, load_model, load_terms, transcribe
from overlay import Overlay
from replace_terms import load_rules

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateEventW.restype = kernel32.OpenProcess.restype = wintypes.HANDLE
user32.GetForegroundWindow.restype = wintypes.HWND

TOGGLE, FIX, PAUSE = 1, 2, 3  # 단축키 번호
HOTKEYS = {TOGGLE: "H", FIX: "X", PAUSE: "J"}  # 모두 Ctrl+Win과 함께 누른다
ERROR_DIR = HERE / "errors"
PREVIEW_SECONDS = 20  # 미리보기는 최근 이만큼만 인식해서 긴 녹음에서도 빠르게 한다.
STOP_EVENT = "Local\\001-voice-input-stop"  # --stop이 종료 신호를 보내는 통로
MOD_CONTROL, MOD_WIN, MOD_NOREPEAT = 0x0002, 0x0008, 0x4000
WM_HOTKEY = 0x0312
MODIFIER_VKS = (0x10, 0x11, 0x12, 0x5B, 0x5C)  # Shift, Ctrl, Alt, 왼쪽/오른쪽 Win
KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0002, 0x0004


# --- 글자 입력: Windows SendInput API가 요구하는 구조체 ---
class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):  # 쓰지 않지만 INPUT의 크기를 맞추는 데 필요
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", INPUTUNION)]


user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]


def type_text(text):
    """한/영 상태나 클립보드를 건드리지 않고 유니코드 글자를 직접 보낸다."""
    # 단축키의 Ctrl/Win이 아직 눌려 있으면 글자가 단축키로 해석되므로 기다린다.
    while any(user32.GetAsyncKeyState(vk) & 0x8000
              for vk in MODIFIER_VKS):
        time.sleep(0.01)

    data = text.encode("utf-16-le")
    events = []
    for i in range(0, len(data), 2):
        code = int.from_bytes(data[i:i + 2], "little")
        for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
            key = KEYBDINPUT(wScan=code, dwFlags=flags)
            events.append(INPUT(type=1, u=INPUTUNION(ki=key)))
    array = (INPUT * len(events))(*events)
    return user32.SendInput(len(events), array, ctypes.sizeof(INPUT)) == len(events)


class Recorder:
    def __init__(self):
        self.stream = None
        self.chunks = []

    def start(self):
        self.chunks = []
        self.stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32",
            callback=lambda data, *_: self.chunks.append(data.copy()))
        self.stream.start()

    def recent(self, seconds):
        """지금까지 녹음된 것 중 마지막 몇 초"""
        chunks = self.chunks[:]  # 녹음 스레드가 계속 덧붙이므로 복사해서 쓴다.
        audio = np.concatenate(chunks).flatten() if chunks else np.zeros(0, "float32")
        return audio[-int(seconds * SAMPLE_RATE):]

    def level(self):
        """지금 소리 크기. 녹음 중이 아니면 0"""
        chunks = self.chunks[-8:] if self.stream else []
        return float(np.sqrt(np.mean(np.concatenate(chunks) ** 2))) if chunks else 0.0

    def stop(self):
        self.stream.stop()
        self.stream.close()
        self.stream = None
        return np.concatenate(self.chunks).flatten() if self.chunks else np.zeros(0, "float32")


def current_app():
    """지금 쓰고 있는 프로그램의 파일 이름. 예: Code.exe"""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(wintypes.HWND(user32.GetForegroundWindow()), ctypes.byref(pid))
    process = kernel32.OpenProcess(0x1000, False, pid)  # 이름만 읽을 수 있는 권한
    if not process:
        return ""
    name, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
    kernel32.QueryFullProcessImageNameW(wintypes.HANDLE(process), 0, name, ctypes.byref(size))
    kernel32.CloseHandle(wintypes.HANDLE(process))
    return name.value.rpartition("\\")[2]


def save_error(record_id, audio, text, folder=ERROR_DIR):
    """틀린 녹음과 결과를 남긴다. 정답은 고치는 창에서 채운다."""
    folder.mkdir(exist_ok=True)
    path = folder / f"{record_id}.wav"
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SAMPLE_RATE)
        f.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
    note = path.with_suffix(".txt")
    note.write_text(f"나온 것: {text}\n정답: \n", encoding="utf-8")
    return note


def open_fix_window(note):
    user32.AllowSetForegroundWindow(-1)  # 새 창이 바로 앞으로 나올 수 있게 허락한다.
    subprocess.Popen([sys.executable, str(HERE / "fix_window.py"), str(note)])


class App:
    def __init__(self, model):
        self.model = model
        self.recorder = Recorder()
        self.last = None  # 마지막 (번호, 소리, 결과). 고치지 않으면 소리는 사라진다.
        self.logging = True
        self.overlay = Overlay(lambda: self.recorder.level())
        self.preview_stop = threading.Event()
        self.preview_thread = None

    def handle(self, hotkey):
        if hotkey == TOGGLE:
            self.start() if self.recorder.stream is None else self.finish()
        elif hotkey == FIX:
            self.fix()
        elif hotkey == PAUSE:
            self.logging = not self.logging
            for _ in range(2):  # 높은 소리 두 번: 기록 켬, 낮은 소리 두 번: 기록 끔
                winsound.Beep(880 if self.logging else 330, 80)
            message = "기록을 켰어요" if self.logging else "기록을 껐어요"
            print(message)
            if self.recorder.stream is None:  # 녹음 중이면 미리보기 제목에 표시된다.
                self.overlay.flash(message)

    def transcribe(self, audio):
        # 용어와 치환 사전은 매번 다시 읽어서, 고치면 바로 다음 말부터 적용된다.
        return transcribe(self.model, audio, load_terms(), load_rules(HERE / "replacements.txt"))

    def start(self):
        self.recorder.start()
        winsound.Beep(880, 80)  # 높은 소리: 녹음 시작
        print("녹음 중...")
        self.overlay.show(self.title(), "말씀하세요…")
        self.preview_stop.clear()
        self.preview_thread = threading.Thread(target=self.preview, daemon=True)
        self.preview_thread.start()

    def title(self):
        return "● 녹음 중" + ("" if self.logging else "  (기록 꺼짐)")

    def preview(self):
        """녹음하는 동안 지금까지 알아들은 말을 표시창에 보여준다."""
        while not self.preview_stop.wait(0.5):
            try:
                audio = self.recorder.recent(PREVIEW_SECONDS)
                if len(audio) > 2 * SAMPLE_RATE and np.abs(audio[-2 * SAMPLE_RATE:]).max() < 0.0003:
                    text = "마이크 소리가 들어오지 않아요. 음소거를 확인해 주세요."
                else:
                    text = self.transcribe(audio) or "듣고 있어요…"
                if not self.preview_stop.is_set():
                    # 긴 글은 끝부분만 보여준다.
                    self.overlay.show(self.title(), text if len(text) <= 110 else "…" + text[-110:])
            except Exception as error:  # 미리보기가 실패해도 녹음은 계속한다.
                print(f"미리보기 오류: {error}")

    def stop_preview(self):
        self.preview_stop.set()
        if self.preview_thread:
            self.preview_thread.join()
            self.preview_thread = None

    def finish(self):
        audio = self.recorder.stop()
        winsound.Beep(440, 80)  # 낮은 소리: 녹음 끝
        self.overlay.show("정리하는 중…")
        self.stop_preview()
        text = self.transcribe(audio)
        show(f"> {text or '(인식된 말 없음)'}")
        if not text:
            self.overlay.flash("알아들은 말이 없어요", seconds=2.5)
            return
        record_id = time.strftime("%Y%m%d-%H%M%S")
        self.last = record_id, audio, text
        app_name = current_app()
        if type_text(text):
            self.overlay.flash("✓ 입력했어요")
        else:
            print("입력창에 넣지 못했습니다.")
            self.overlay.flash("입력창에 넣지 못했어요", seconds=3)
        if self.logging:
            history.add(record_id, app_name, text)

    def fix(self):
        if self.last is None:
            winsound.Beep(330, 200)
            print("고칠 녹음이 없습니다.")
            self.overlay.flash("고칠 녹음이 없어요")
            return
        open_fix_window(save_error(*self.last))
        self.last = None  # 같은 녹음을 두 번 저장하지 않는다.


HAS_CONSOLE = sys.stdout is not None


def show(text):
    """말한 내용은 터미널에만 보여준다. app.log에는 남기지 않는다."""
    if HAS_CONSOLE:
        print(text)


def fail(message):
    if not HAS_CONSOLE:
        user32.MessageBoxW(None, message, "한영 혼용 입력기", 0x10)
    sys.exit(message)


def stop_running():
    kernel32.OpenEventW.restype = wintypes.HANDLE
    event = kernel32.OpenEventW(0x0002, False, STOP_EVENT)
    if event:
        kernel32.SetEvent(wintypes.HANDLE(event))
    print("종료 신호를 보냈습니다." if event else "실행 중이 아닙니다.")


def main():
    if HAS_CONSOLE:
        sys.stdout.reconfigure(encoding="utf-8")
    else:  # 터미널 없이 실행되면 상태와 오류를 파일에 남긴다.
        sys.stdout = sys.stderr = open(HERE / "app.log", "w", encoding="utf-8", buffering=1)
    if "--stop" in sys.argv:
        return stop_running()

    for number, key in HOTKEYS.items():
        if not user32.RegisterHotKey(None, number, MOD_CONTROL | MOD_WIN | MOD_NOREPEAT, ord(key)):
            fail(f"Ctrl+Win+{key}를 등록할 수 없습니다. 이미 실행 중이거나 다른 프로그램이 쓰고 있습니다.")
    stop_event = wintypes.HANDLE(kernel32.CreateEventW(None, True, False, STOP_EVENT))

    print("모델 불러오는 중...")
    try:
        app = App(load_model())
        # 첫 인식만 느린 것을 막기 위해 무음으로 한 번 미리 돌린다.
        list(app.model.transcribe(np.zeros(SAMPLE_RATE, "float32"), language="ko")[0])
    except Exception as error:
        fail(f"모델을 불러오지 못했습니다: {error}")
    winsound.Beep(660, 80)
    winsound.Beep(880, 120)  # 올라가는 소리: 준비 완료
    print("준비 완료. Ctrl+Win+H: 녹음, Ctrl+Win+X: 고치기, Ctrl+Win+J: 기록 끄기/켜기")

    # 종료 신호와 Ctrl+C를 확인할 수 있게 0.2초마다 깨운다.
    user32.SetTimer(None, 0, 200, None)
    msg = wintypes.MSG()
    try:
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if kernel32.WaitForSingleObject(stop_event, 0) == 0:
                break
            if msg.message == WM_HOTKEY:
                try:
                    app.handle(msg.wParam)
                except Exception as error:  # 한 번 실패해도 프로그램은 유지
                    app.recorder.stream = None
                    app.stop_preview()
                    app.overlay.flash("오류가 났어요. app.log를 확인해 주세요.", seconds=3)
                    winsound.Beep(330, 200)
                    print(f"오류: {error}")
    except KeyboardInterrupt:
        pass
    app.stop_preview()
    app.overlay.close()
    print("종료")


if __name__ == "__main__":
    main()
