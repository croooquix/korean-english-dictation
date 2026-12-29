"""errors 폴더의 정답이 적힌 녹음으로 모델을 채점한다.

python evaluate.py                              지금 쓰는 모델
python evaluate.py large-v3-turbo large-v3      여러 모델 비교
"""
import difflib
import re
import sys
import time

import numpy as np
from faster_whisper.audio import decode_audio

from dictate import HERE, SAMPLE_RATE, load_model, load_rules, load_terms, transcribe

REPEATS = 5  # 소리가 조금만 달라도 결과가 흔들려서, 미세하게 바꿔 여러 번 잰다.


def normalize(text):
    """띄어쓰기, 문장부호, 대소문자는 채점하지 않는다."""
    return re.sub(r"[\W_]", "", text).lower()


def edit_distance(a, b):
    """a를 b로 만들 때 넣고 빼고 바꾸는 글자 수의 최솟값."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        previous, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (x != y))
    return row[-1]


def load_cases():
    cases = []
    for path in sorted((HERE / "errors").glob("*.txt")):
        answer = path.read_text(encoding="utf-8").partition("\n정답:")[2].strip()
        if answer:
            cases.append((path.stem, decode_audio(str(path.with_suffix(".wav"))), answer))
    return cases


def variants(audio):
    rng = np.random.default_rng(0)  # 모든 모델이 똑같은 소리를 듣게 한다.
    yield audio
    for _ in range(REPEATS - 1):
        cut = audio[rng.integers(0, SAMPLE_RATE // 5):]
        yield cut + rng.normal(0, 2e-5, len(cut)).astype("float32")


def differences(answer, text):
    a, b = answer.split(), text.split()
    for tag, i, j, k, l in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        old, new = " ".join(a[i:j]), " ".join(b[k:l])
        if tag != "equal" and normalize(old) != normalize(new):
            yield f"{old or '(없음)'} → {new or '(빠짐)'}"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    cases = load_cases()
    if not cases:
        sys.exit("정답이 적힌 녹음이 없습니다.")
    terms, rules = load_terms(), load_rules(HERE / "replacements.txt")

    for name in sys.argv[1:] or ["large-v3-turbo"]:
        model = load_model(name)
        transcribe(model, cases[0][1][:SAMPLE_RATE * 5], terms)  # 첫 실행은 느려서 미리 돌린다.
        print(f"\n=== {name}")
        for stem, audio, answer in cases:
            target, rates, seconds, wrong = normalize(answer), [], [], {}
            for sound in variants(audio):
                start = time.perf_counter()
                text = transcribe(model, sound, terms, rules)
                seconds.append(time.perf_counter() - start)
                rates.append(100 * edit_distance(target, normalize(text)) / len(target))
                for item in differences(answer, text):
                    wrong[item] = wrong.get(item, 0) + 1
            print(f"{stem}: 틀린 글자 {REPEATS}번 평균 {np.mean(rates):.1f}% "
                  f"(최소 {min(rates):.1f}, 최대 {max(rates):.1f}), {np.mean(seconds):.1f}초")
            for item, count in sorted(wrong.items(), key=lambda x: -x[1]):
                print(f"   {count}번  {item}")
        del model  # 다음 모델을 올리기 전에 GPU 메모리를 비운다.


if __name__ == "__main__":
    main()
