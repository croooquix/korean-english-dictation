"""인식 결과에서 정해둔 단어의 표기만 바꾼다."""
import re

# 단어 뒤에 이런 말이 붙어도 같은 단어로 본다: 리만의, 파인튜닝을, 파인튜닝하고
JOSA = ("에서|에게|한테|으로|까지|부터|처럼|보다|이나|이랑|하고|이라는|라는|"
        "은|는|이|가|을|를|의|에|로|와|과|도|만|랑|나")
VERB = "하|해|한|할|함|합|했|되|돼|된|될|됩|됐"
AFTER = rf"(?=(?:{JOSA})?(?:은|는|도|만|의)?(?![가-힣])|(?:{VERB}))"


def load_rules(path):
    rules = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("#") or "=" not in line:
            continue
        source, target = (part.strip() for part in line.split("=", 1))
        if not source or not target:
            continue
        # 띄어쓰기는 인식할 때마다 달라지므로 무시한다: 파인튜닝, 파인 튜닝
        letters = r"\s?".join(map(re.escape, source.replace(" ", "")))
        # 앞에 한글이 붙어 있으면 다른 단어의 일부다: 버스리만큼
        rules.append((re.compile(rf"(?<![가-힣]){letters}{AFTER}"), target))
    return rules


def apply_rules(text, rules):
    for pattern, target in rules:
        text = pattern.sub(lambda _: target, text)
    return text
