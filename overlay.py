"""녹음 중에 화면 아래쪽에 뜨는 표시창. 포커스를 뺏지 않고 클릭도 통과시킨다."""
import ctypes
import gc
import math
import queue
import threading
import tkinter as tk

WIDTH, BAR_WIDTH = 640, 120
BACK, FORE, DIM, ACCENT = "#1f1f1f", "#f2f2f2", "#9a9a9a", "#4cc38a"


class Overlay:
    """다른 스레드에서는 show, flash, close만 부른다. tkinter는 전용 스레드에서만 만진다."""

    def __init__(self, get_level):
        self.get_level = get_level  # 지금 마이크 소리 크기를 돌려주는 함수
        self.messages = queue.Queue()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def show(self, title, text=""):
        self.messages.put((title, text, None))

    def flash(self, title, text="", seconds=1.5):
        """잠깐 보여주고 사라진다."""
        self.messages.put((title, text, seconds))

    def close(self):
        self.messages.put(None)
        self.thread.join(2)

    def _run(self):
        self._window()
        gc.collect()  # tkinter 객체를 다른 스레드가 치우면 종료할 때 오류가 나서 여기서 치운다.

    def _window(self):
        user32 = ctypes.windll.user32
        before = user32.GetForegroundWindow()  # 창을 만들기 전에 쓰던 창
        root = tk.Tk()
        root.withdraw()
        root.overrideredirect(True)  # 제목 표시줄 없음
        root.configure(bg=BACK)
        root.attributes("-topmost", True, "-alpha", 0.0)
        top = tk.Frame(root, bg=BACK)
        top.pack(fill="x", padx=16, pady=(10, 4))
        title = tk.Label(top, bg=BACK, fg=DIM, font=("맑은 고딕", 10))
        title.pack(side="left")
        bar = tk.Canvas(top, width=BAR_WIDTH, height=8, bg="#3a3a3a", highlightthickness=0)
        bar.pack(side="right")
        fill = bar.create_rectangle(0, 0, 0, 8, fill=ACCENT, width=0)
        body = tk.Label(root, bg=BACK, fg=FORE, font=("맑은 고딕", 13), justify="left",
                        anchor="w", wraplength=WIDTH - 32)
        body.pack(fill="x", padx=16, pady=(0, 12))
        root.update_idletasks()  # 이때 창이 만들어지면서 포커스를 가져온다.
        root.deiconify()

        # 클릭 통과(0x20), 작업 표시줄에 안 나옴(0x80), 투명도(0x80000), 포커스 안 받음(0x8000000)
        handle = int(root.wm_frame(), 16)
        user32.SetWindowLongW(handle, -20, user32.GetWindowLongW(handle, -20) | 0x080800A0)
        if user32.GetForegroundWindow() == handle:
            user32.SetForegroundWindow(before)  # 쓰던 창에 바로 돌려준다.

        hide_timer = None

        def tick():
            nonlocal hide_timer
            while not self.messages.empty():
                message = self.messages.get()
                if message is None:
                    root.destroy()
                    return
                title["text"], body["text"], seconds = message
                root.update_idletasks()
                height = root.winfo_reqheight()
                x = (root.winfo_screenwidth() - WIDTH) // 2
                root.geometry(f"{WIDTH}x{height}+{x}+{root.winfo_screenheight() - height - 90}")
                # 창을 숨겼다 다시 띄우면 포커스를 뺏을 수 있어 투명도만 바꾼다.
                root.attributes("-alpha", 0.92)
                if hide_timer:
                    root.after_cancel(hide_timer)
                    hide_timer = None
                if seconds:
                    hide_timer = root.after(int(seconds * 1000), lambda: root.attributes("-alpha", 0.0))
            level = self.get_level()
            # 사람은 소리 크기를 로그로 느끼므로 -70~-25dB를 막대 길이로 바꾼다.
            ratio = (20 * math.log10(level + 1e-9) + 70) / 45
            bar.coords(fill, 0, 0, BAR_WIDTH * min(max(ratio, 0), 1), 8)
            root.after(50, tick)

        tick()
        root.mainloop()
