import unittest
from pathlib import Path

from replace_terms import apply_rules, load_rules

RULES = load_rules(Path(__file__).parent / "replacements.txt")


class ReplaceTest(unittest.TestCase):
    def test_cases(self):
        for before, after in {
            "리만 다양체": "Riemann 다양체",
            "리만의 가설에서는": "Riemann의 가설에서는",
            "리만, 플라톤, 이데아": "Riemann, 플라톤, 이데아",
            "파인 튜닝 해줘.": "fine-tuning 해줘.",
            "파인튜닝하고 파인튜닝을": "fine-tuning하고 fine-tuning을",
            "파인튜닝에서는": "fine-tuning에서는",
            "웨이트매트릭스에 SVD": "weight matrix에 SVD",
            # 바뀌면 안 되는 것
            "머리만 감았어": "머리만 감았어",
            "우리만큼 버스리만큼": "우리만큼 버스리만큼",
            "리만큼": "리만큼",
        }.items():
            with self.subTest(before):
                self.assertEqual(apply_rules(before, RULES), after)


if __name__ == "__main__":
    unittest.main()
