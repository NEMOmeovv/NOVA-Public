"""Classify whether a request belongs in durable task execution."""
from __future__ import annotations

import re


TASK_CUES = (
    "전체 점검",
    "계속 작업",
    "끝까지",
    "완성해",
    "완성해줘",
    "전부 수정",
    "다 찾아",
    "조사해서",
    "비교해서",
    "분석해서",
    "정리해서",
    "여러 파일",
    "프로젝트 전체",
    "자동화",
    "브라우저로",
    "사이트 들어가",
)


def classify_task_request(text: str) -> dict:
    raw = str(text or "").strip()
    lowered = raw.lower()
    reasons = []

    if any(cue in lowered for cue in TASK_CUES):
        reasons.append("multi_step_cue")

    if len(re.findall(r"(그리고|그 다음|이후|한 다음|마지막으로)", raw)) >= 2:
        reasons.append("sequenced_request")

    if (
        any(word in lowered for word in ("조사", "검색", "찾"))
        and any(word in lowered for word in ("정리", "비교", "저장", "작성", "만들"))
    ):
        reasons.append("research_then_output")

    if (
        any(word in lowered for word in ("파일", "폴더", "프로젝트"))
        and any(word in lowered for word in ("여러", "전체", "전부", "싹"))
    ):
        reasons.append("multi_file")

    durable = bool(reasons)
    return {
        "mode": "task" if durable else "chat",
        "durable": durable,
        "reasons": reasons,
        "confidence": 0.9 if len(reasons) >= 2 else (0.75 if reasons else 0.9),
    }
