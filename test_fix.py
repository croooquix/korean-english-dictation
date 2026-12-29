import json
import tempfile
import unittest
from pathlib import Path

import history
from fix_window import add_rules, suggest_rules
from replace_terms import apply_rules, load_rules


class FixTest(unittest.TestCase):
    def test_suggest(self):
        for before, after, expected in [
            ("엘람한테 시켜", "LLM한테 시켜", [("엘람", "LLM")]),
            ("클로우드 채팅창에", "클로드 채팅창에", [("클로우드", "클로드")]),
            ("이걸 파인 튜닝 해줘.", "이걸 fine-tuning 해줘.", [("파인 튜닝", "fine-tuning")]),
            ("리만 계약과 거리", "리만 기하학과 거리", [("계약", "기하학")]),
            ("엘람한테 거리기만으로 해줘", "LLM한테 거리 기반으로 해줘",
             [("엘람", "LLM"), ("거리기만", "거리 기반")]),
            ("그대로 맞음", "그대로 맞음", []),
            ("뭐 그래서 나는", "그래서 나는", []),          # 단어가 빠진 것
            ("다르더라고요.", "다르더라고요", []),           # 문장부호만 다른 것
        ]:
            with self.subTest(before):
                self.assertEqual(suggest_rules(before, after), expected)

    def test_rule_is_saved_once_and_used(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rules.txt"
            path.write_text("리만 = Riemann", encoding="utf-8")  # 끝에 줄바꿈이 없는 파일
            add_rules([("엘람", "LLM"), ("리만", "Lyman")], path)
            add_rules([("엘람", "LLM")], path)
            self.assertEqual(path.read_text(encoding="utf-8"), "리만 = Riemann\n엘람 = LLM\n")
            self.assertEqual(apply_rules("엘람한테 리만을", load_rules(path)), "LLM한테 Riemann을")

    def test_history(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder) / "history"
            history.add("20261229-101500", "Code.exe", "엘람한테", folder)
            history.add_fix("20261229-101500", "LLM한테", folder)
            history.add_fix("20261229-101600", "기록을 끈 동안 한 말", folder)
            lines = (folder / "2026-12-29.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual([json.loads(line) for line in lines], [
                {"id": "20261229-101500", "app": "Code.exe", "text": "엘람한테"},
                {"fixes": "20261229-101500", "text": "LLM한테"}])


if __name__ == "__main__":
    unittest.main()
