"""방금 받아쓴 글을 고치는 작은 창. app.py가 Ctrl+Win+X를 받으면 띄운다."""
import ctypes
import difflib
import sys
import time
import tkinter as tk
from pathlib import Path

import history
from replace_terms import JOSA, load_rules

RULES_FILE = Path(__file__).parent / "replacements.txt"
FONT = ("맑은 고딕", 12)


def strip_josa(old, new):
    """둘 다 같은 조사로 끝나면 뗀다: 엘람한테 → LLM한테 는 엘람 → LLM"""
    for josa in sorted(JOSA.split("|"), key=len, reverse=True):
        if old.endswith(josa) and new.endswith(josa) and old != josa and new != josa:
            return old[:-len(josa)], new[:-len(josa)]
    return old, new


def pair_words(old, new):
    """단어 수가 다르면, 같은 조사로 끝나는 앞뒤 단어부터 짝지어 떼어낸다."""
    pairs = []
    for end in (0, -1):
        while len(old) > 1 and len(new) > 1 and strip_josa(old[end], new[end]) != (old[end], new[end]):
            pairs.append((old.pop(end), new.pop(end)))
    if len(old) == len(new):
        return pairs + list(zip(old, new))
    return pairs + [(" ".join(old), " ".join(new))]


def suggest_rules(before, after):
    """고친 부분에서 치환 규칙 후보를 뽑는다."""
    a, b = before.split(), after.split()
    found = []
    for tag, i, j, k, l in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        # 단어가 빠지거나 문장이 통째로 바뀐 것은 규칙으로 만들 수 없다.
        if tag != "replace" or j - i > 3 or l - k > 3:
            continue
        for old, new in pair_words(a[i:j], b[k:l]):
            old, new = strip_josa(old.strip(".,?!"), new.strip(".,?!"))
            # 한 글자짜리 규칙은 엉뚱한 곳을 너무 많이 바꾼다.
            if len(old) > 1 and new and old != new and "=" not in old + new and (old, new) not in found:
                found.append((old, new))
    return found


def copy(text):
    """창이 닫혀도 남도록 tkinter 대신 윈도우 클립보드에 직접 넣는다."""
    user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    kernel32.GlobalAlloc.restype = kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalLock.argtypes = kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p

    for _ in range(20):  # 다른 프로그램이 클립보드를 쓰는 중이면 잠깐 기다린다.
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return False
    try:
        data = text.encode("utf-16-le") + b"\0\0"
        memory = kernel32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
        ctypes.memmove(kernel32.GlobalLock(memory), data, len(data))
        kernel32.GlobalUnlock(memory)
        user32.EmptyClipboard()
        return bool(user32.SetClipboardData(13, memory))  # 13 = 유니코드 글자
    finally:
        user32.CloseClipboard()


def known_words(text):
    """이미 치환 사전에 있는 단어들"""
    return {line.split("=")[0].strip() for line in text.splitlines()
            if "=" in line and not line.strip().startswith("#")}


def add_rules(pairs, path=RULES_FILE):
    text = path.read_text(encoding="utf-8")
    if text and not text.endswith("\n"):
        text += "\n"
    known = known_words(text)
    text += "".join(f"{old} = {new}\n" for old, new in pairs if old not in known)
    path.write_text(text, encoding="utf-8")
    load_rules(path)  # 잘못된 규칙이면 여기서 바로 드러난다.


class FixWindow:
    def __init__(self, note):
        self.note = note
        self.before = note.read_text(encoding="utf-8").partition("나온 것: ")[2].partition("\n정답:")[0]
        self.root = tk.Tk()
        self.root.title("받아쓴 글 고치기")
        self.root.attributes("-topmost", True)
        self.root.bind("<Escape>", lambda _: self.root.destroy())

        self.help = tk.Label(self.root, font=FONT, justify="left",
                             text="틀린 곳만 고치고 Enter를 누르세요. (Esc: 닫기)")
        self.help.pack(anchor="w", padx=12, pady=(12, 6))
        self.box = tk.Text(self.root, font=FONT, width=60, height=8, wrap="word", undo=True)
        self.box.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.box.insert("1.0", self.before)
        self.box.edit_reset()  # Ctrl+Z로 원래 글까지 지워지지 않게 한다.
        self.box.bind("<Return>", self.save)

    def save(self, _event=None):
        after = " ".join(self.box.get("1.0", "end").split())
        if not after:
            return "break"
        self.note.write_text(f"나온 것: {self.before}\n정답: {after}\n", encoding="utf-8")
        history.add_fix(self.note.stem, after)
        copied = copy(after)

        known = known_words(RULES_FILE.read_text(encoding="utf-8"))
        rules = [pair for pair in suggest_rules(self.before, after) if pair[0] not in known]
        if rules:
            self.ask(rules, copied)
        else:
            self.root.destroy()
        return "break"  # Enter가 줄바꿈으로 들어가지 않게 한다.

    def ask(self, rules, copied):
        self.box.destroy()
        done = "고친 글을 복사했어요. Ctrl+V로 붙여넣으세요." if copied else "고친 글을 저장했어요. (복사는 실패)"
        self.help.config(text=f"{done}\n\n"
                              "다음부터 자동으로 고칠 단어가 있으면 체크하세요.\n"
                              "이번만 고치는 거라면 체크하지 말고 완료를 누르세요.")
        self.choices = []
        for old, new in rules:
            checked = tk.BooleanVar(self.root, False)
            button = tk.Checkbutton(self.root, text=f"'{old}'(으)로 나오면 항상 '{new}'(으)로 바꾸기", font=FONT, variable=checked)
            button.pack(anchor="w", padx=12)
            self.choices.append((checked, (old, new)))
            if len(self.choices) == 1:
                button.focus_set()  # 스페이스로 바로 체크할 수 있다.
        tk.Button(self.root, text="완료", font=FONT, command=self.finish).pack(pady=12)
        self.root.geometry("")  # 내용에 맞게 창 크기를 다시 잡는다.
        self.root.bind("<Return>", self.finish)

    def finish(self, _event=None):
        chosen = [pair for checked, pair in self.choices if checked.get()]
        if chosen:
            add_rules(chosen)
        self.root.destroy()


if __name__ == "__main__":
    window = FixWindow(Path(sys.argv[1]))
    window.root.after(50, lambda: (window.root.lift(), window.box.focus_force()))
    window.root.mainloop()
