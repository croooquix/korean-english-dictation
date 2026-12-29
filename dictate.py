"""v0.1: 마이크로 녹음하고 한영 혼용 텍스트로 출력한다.

python dictate.py              Enter로 녹음 시작/종료
python dictate.py sample.wav   파일을 인식
python dictate.py --no-terms   힌트와 치환 없이 인식 (비교용)
"""
import argparse
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent
SAMPLE_RATE = 16000  # Whisper 입력 규격

# pip으로 설치한 CUDA DLL을 ctranslate2가 찾을 수 있게 한다.
for dll_dir in (Path(sys.prefix) / "Lib/site-packages/nvidia").glob("*/bin"):
    os.environ["PATH"] = f"{dll_dir}{os.pathsep}{os.environ['PATH']}"

import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel

from replace_terms import apply_rules, load_rules


def load_terms():
    """용어를 원하는 표기로 적은 문장. Whisper에 힌트로 줘서 같은 표기를 유도한다."""
    lines = (HERE / "terms.txt").read_text(encoding="utf-8").splitlines()
    terms = [t.strip() for t in lines if t.strip()]
    return f"개발 용어는 영어로 적는다: {', '.join(terms)}." if terms else None


def load_model(name="large-v3-turbo"):
    options = {"device": "cuda", "compute_type": "float16"}
    try:  # 이미 받은 모델이 있으면 인터넷 없이 실행한다.
        return WhisperModel(name, local_files_only=True, **options)
    except FileNotFoundError:
        print("모델 다운로드 중... (1.6GB, 처음 한 번만)")
        return WhisperModel(name, **options)


def record():
    chunks = []
    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                        callback=lambda data, *_: chunks.append(data.copy())):
        input("녹음 중... 끝내려면 Enter ")
    return np.concatenate(chunks).flatten() if chunks else np.zeros(0, "float32")


def transcribe(model, audio, terms, rules=()):
    # Whisper는 긴 녹음을 약 30초씩 나눠 듣는다. 앞 구간의 결과를 다음 구간에 넘기면
    # 끝부분에서 없는 말을 지어내는 일이 있어 끈다. hotwords는 모든 구간에 힌트로 들어간다.
    segments, _ = model.transcribe(audio, language="ko", hotwords=terms,
                                   vad_filter=True, condition_on_previous_text=False)
    return apply_rules(" ".join(s.text.strip() for s in segments), rules)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="*")
    parser.add_argument("--no-terms", action="store_true")
    parser.add_argument("--model", default="large-v3-turbo")
    args = parser.parse_args()

    terms = None if args.no_terms else load_terms()
    rules = () if args.no_terms else load_rules(HERE / "replacements.txt")
    print("모델 불러오는 중...")
    model = load_model(args.model)

    def run(audio):
        start = time.perf_counter()
        text = transcribe(model, audio, terms, rules)
        print(f"> {text or '(인식된 말 없음)'}  [{time.perf_counter() - start:.1f}초]")

    if args.files:
        for f in args.files:
            run(f)
        return
    try:
        while True:
            input("\nEnter: 녹음 시작 / Ctrl+C: 종료 ")
            run(record())
    except (KeyboardInterrupt, EOFError):
        print("\n종료")


if __name__ == "__main__":
    main()
