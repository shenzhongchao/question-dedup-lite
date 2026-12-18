"""Built-in subject presets for namespaces (stem / humanities / english)."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SubjectPreset:
    preset_type: str
    confirmed_threshold: float
    suspected_threshold: float
    recall_top_k: int
    representative_limit: int
    enable_numeric_guardrail: bool
    enable_antonym_guardrail: bool
    length_ratio_penalty_weight: float


SUBJECT_PRESETS: dict[str, SubjectPreset] = {
    "stem": SubjectPreset(
        preset_type="stem",
        confirmed_threshold=0.88,
        suspected_threshold=0.68,
        recall_top_k=20,
        representative_limit=10,
        enable_numeric_guardrail=True,
        enable_antonym_guardrail=True,
        length_ratio_penalty_weight=1.0,
    ),
    "humanities": SubjectPreset(
        preset_type="humanities",
        confirmed_threshold=0.85,
        suspected_threshold=0.65,
        recall_top_k=20,
        representative_limit=10,
        enable_numeric_guardrail=False,
        enable_antonym_guardrail=True,
        length_ratio_penalty_weight=0.7,
    ),
    "english": SubjectPreset(
        preset_type="english",
        confirmed_threshold=0.86,
        suspected_threshold=0.66,
        recall_top_k=20,
        representative_limit=10,
        enable_numeric_guardrail=True,
        enable_antonym_guardrail=True,
        length_ratio_penalty_weight=0.85,
    ),
}

DEFAULT_NAMESPACES: tuple[dict[str, str], ...] = (
    {
        "code": "math",
        "name": "数学",
        "preset_type": "stem",
        "description": "理科默认题库组：强开启数字常量与反义条件变式护栏，适合数学/物理/化学题库。",
    },
    {
        "code": "chinese",
        "name": "语文",
        "preset_type": "humanities",
        "description": (
            "文科默认题库组：关闭纯数字护栏、保留反义条件护栏并适度放宽长文本长度比惩罚。"
        ),
    },
    {
        "code": "english",
        "name": "英语",
        "preset_type": "english",
        "description": "英语默认题库组：使用英文单词与数字进行检索，阈值与护栏独立可调。",
    },
)
