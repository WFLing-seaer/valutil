"""汉字字形：``chinese.lower`` / ``chinese.direct`` / ``chinese.upper``。

渲染与解析都交给 ``cn2an``（``an2cn`` 有 low / direct / up 三种模式，正好对应三种形式），
本模块只补 cn2an 不管的那部分：形式判别（认领）、**零补位**、**小数补位**、**百分数**、
**正负号与空格**、繁体/异体的规整，以及"带补位的串"的往返。

============  ============  ==================  ==================
形式           cn2an 模式    值 65               值 123
============  ============  ==================  ==================
``lower``     ``low``       ``六十五``           ``一百二十三``
``direct``    ``direct``    ``六五``             ``一二三``
``upper``     ``up``        ``陆拾伍``           ``壹佰贰拾叁``
============  ============  ==================  ==================

规则
----

* **形式判别**（互斥，避免同一个串被两种形式同时认领）：
  * ``upper``：含大写数字/单位（壹贰叁肆伍陆柒捌玖拾佰仟）→ 只由它认领；
  * ``direct``：去掉 ``负``/``正``/全角空格/百分词/前导零后**全是数字字符**
    （零〇一二三四五六七八九两幺）→ 逐位形式；
  * ``lower``：不含大写、且不是"多字符纯数字串" → 常规形式。
* **符号**（对应 FormatSpec 的 ``sign``）：
  * 负数一律写 ``负``；非负数在 ``sign=PLUS`` 时写 ``正``、``sign=SPACE`` 时写全角空格
    （``U+3000``）；``sign=MINUS`` 与未固化同义（负数才有符号）。解析时这三种前缀都认得。
* **零补位**（``zero`` + ``width``）：补位用「零」，插在符号与百分词之后、主体之前 ——
  ``format(V("六五"), "03")`` → ``零六五``、``:04`` → ``零零六五``。
* **小数补位**（``precision``）：先把值 round 到 ``precision`` 位，再把小数点后的数字用「零」
  补足到 ``precision`` 位（没有小数点就补一个 ``点``）——
  ``format(V("三点五"), ".2")`` → ``三点五零``。
* **百分数**（``type=PERCENT``）：值 ×100 后用 ``百分之``（``upper`` 用 ``佰分之``）作前缀，
  乘 100 用 ``Decimal`` 精确缩放（避免 ``0.505*100 = 50.49999999999999``）。
  为配合中文语序，百分词放在**符号之后**：``负百分之五十``
  （古早实现放在最外层，会得到"百分之负五十"，这里改了）。
* **异体/繁体**：兩貳參陸負點 规整成通用字；``兆`` 展开成 ``万亿``（= 10¹²）。
  口语写法 ``两``/``廿``/``幺``/``〇`` 走 cn2an smart ✓；``卅``/``卌``/``皕`` cn2an 不认。
* **CJK 守卫**：不含汉字数字字符的串一律不认领 —— cn2an 的 smart 模式连 ``"123"`` 都能解析，
  没有这道守卫 chinese 会把所有阿拉伯数字抢走。
* **值域**：int 与 float（汉字装不下 complex）；上下限由 cn2an 决定（low/up 支持 |值| < 10¹⁶，
  direct 更大），构造期用"能否渲染回来"判定。
* **格式**：fill / align / width / zero / sign / precision 与类型码 ``%``；
  没有 grouping（汉字不用千分位）。
"""

from __future__ import annotations

import math
from dataclasses import replace
from decimal import Decimal

from ..core import (
    FormatSpec, FormatType, Glyph, Parsed, RepresentationError, Sign, Variant, pad_numeric,
    simplify,
)

__all__ = ["chinese"]

try:  # pragma: no cover - 取决于运行环境
    import cn2an as _cn2an
except ImportError:  # pragma: no cover
    _cn2an = None

_DEP_MISSING = "chinese 字形需要 cn2an 库（中文数字 ↔ 阿拉伯数字）。请先安装：pip install cn2an"

#: 数字字符（含异体 〇/两/幺）
DIGIT_CHARS = frozenset("零〇一二三四五六七八九两幺")
#: 大写数字与单位（"零""两"与大写共用，故不算判别依据）
UPPER_CHARS = frozenset("壹贰叁肆伍陆柒捌玖拾佰仟")
#: 小写单位
UNIT_CHARS = frozenset("十百千万亿")
#: 繁体/异体 → 通用字。``兆`` 展开成 ``万亿``（见模块说明）
NORMALIZE_MAP = {
    "萬": "万", "億": "亿", "兩": "两", "貳": "贰", "參": "叁", "叄": "叁",
    "陸": "陆", "負": "负", "點": "点", "兆": "万亿",
}
_MODE = {"lower": "low", "direct": "direct", "upper": "up"}
#: 百分词（小写/直转用「百分之」，大写用「佰分之」）
_PERCENT_WORDS = {"upper": "佰分之"}
_PERCENT_DEFAULT = "百分之"
#: 全角空格（sign=SPACE 用）
SPACE_SIGN = "\u3000"

#: 汉字数字串里可能出现的字符。阿拉伯数字串必须让给 decimal 字形——
#: cn2an 的 smart 模式连 "123" 这种都能解析，不加这道守卫 chinese 会抢走一切数字。
#: 注：``廿``(20) 是 cn2an 认得的唯一"合体"数字；``卅``/``卌``/``皕`` cn2an 不认，故不在内。
_CJK_MARKERS = DIGIT_CHARS | UPPER_CHARS | UNIT_CHARS | frozenset("点负正廿" + SPACE_SIGN)


def _has_cjk_marker(text: str) -> bool:
    return any(ch in _CJK_MARKERS for ch in text)


def _normalize(text: str) -> str:
    if not any(ch in NORMALIZE_MAP for ch in text):
        return text
    return "".join(NORMALIZE_MAP.get(ch, ch) for ch in text)


# ---------------------------------------------------------------- 渲染


def _cn_text(value: object, variant: type[Variant]) -> str:
    """正的数值 → 汉字串（不含符号、补位、百分词）。"""
    if _cn2an is None:
        raise NotImplementedError(_DEP_MISSING)
    try:
        return _cn2an.an2cn(value, _MODE.get(variant.name, "low"))
    except Exception as exc:  # noqa: BLE001 - cn2an 对越界/非有限值抛 ValueError
        raise RepresentationError(f"cn2an 无法把 {value!r} 写成汉字：{exc}") from None


def _scale_percent(value: object) -> int | float:
    """百分之 N 的取值换算：值 ×100。用 Decimal 精确缩放，避免浮点噪声。"""
    if isinstance(value, int):
        return value * 100
    return float(Decimal(repr(value)) * 100)


def _prepare(value: object, fmt: FormatSpec) -> tuple[int | float, bool]:
    """百分数换算 → 精度取整 → 能降则降（50.0 → 50）。"""
    percent = fmt.type is FormatType.PERCENT
    if percent:
        value = _scale_percent(value)
    if fmt.precision is not None:
        value = round(value, fmt.precision)
    if percent or fmt.precision is not None:
        value = simplify(value)
    return value, percent


def _pad_fraction(body: str, precision: int) -> str:
    """把小数点后的数字用「零」补到 precision 位（没有小数点就补一个「点」）。"""
    if "点" in body:
        head, frac = body.split("点", 1)
        filler = precision - len(frac)
        return f"{head}点{frac}{'零' * filler}" if filler > 0 else f"{head}点{frac}"
    return f"{body}点{'零' * precision}"


def _render(value: object, fmt: FormatSpec, variant: type[Variant]) -> str:
    value, percent = _prepare(value, fmt)
    negative = value < 0 or (isinstance(value, float) and math.copysign(1.0, value) < 0)
    magnitude = -value if negative else value
    body = _cn_text(magnitude, variant)
    if fmt.precision:                       # 小数补位
        body = _pad_fraction(body, fmt.precision)
    if negative:
        sign = "负"
    elif fmt.sign is Sign.PLUS:
        sign = "正"
    elif fmt.sign is Sign.SPACE:
        sign = SPACE_SIGN
    else:
        sign = ""
    word = _PERCENT_WORDS.get(variant.name, _PERCENT_DEFAULT) if percent else ""
    pad = replace(fmt, fill="零") if (fmt.zero and not fmt.fill) else fmt
    return pad_numeric(body, sign, pad, word)


# ---------------------------------------------------------------- 解析


def _split_padding(body: str) -> tuple[str, int]:
    """剥掉前导 ``零``（补位证据）；``零点五`` 里的 0 不算补位。"""
    i = 0
    while i < len(body) - 1 and body[i] in "零〇" and body[i + 1] != "点":
        i += 1
    return body[i:], i


def _strip(text: str) -> tuple[str, bool, Sign, int, bool]:
    """剥符号/百分词/补位零，返回 ``(主体, 是否百分数, 符号, 前导零个数, 是否负数)``。"""
    body = _normalize(text)
    negative = False
    sign = Sign.NONE
    if body.startswith("负"):
        negative, body = True, body[1:]
    elif body.startswith("正"):
        sign, body = Sign.PLUS, body[1:]
    elif body.startswith(SPACE_SIGN):
        sign, body = Sign.SPACE, body[1:]
    percent = False
    for word in ("佰分之", _PERCENT_DEFAULT):
        if body.startswith(word):
            percent, body = True, body[len(word):]
            break
    body, zeros = _split_padding(body)
    return body, percent, sign, zeros, negative


def _parse_number(text: str) -> int | float | None:
    if _cn2an is None:
        raise NotImplementedError(_DEP_MISSING)
    try:
        value = _cn2an.cn2an(text, "smart")
    except Exception:  # noqa: BLE001 - cn2an 用 ValueError/KeyError 报错
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _parse_details(text: str) -> tuple[int | float, FormatSpec] | None:
    """完整解析：值 + 推断出的格式（符号 / 百分 / 补位 / 小数位）。"""
    body, percent, sign, zeros, negative = _strip(text)
    if not body:
        if not zeros:
            return None
        value: int | float = 0
    else:
        parsed = _parse_number(body)
        if parsed is None:
            return None
        value = parsed
    if percent:
        value = value / 100
    if negative:
        value = -value
    precision = len(body.split("点", 1)[1]) if "点" in body else None
    fmt0 = FormatSpec(
        sign=sign,
        zero=zeros > 0,
        width=(len(text) if zeros > 0 else 0),
        precision=precision,
        type=FormatType.PERCENT if percent else FormatType.NONE,
    )
    return value, fmt0


def _parse_text(text: str) -> int | float | None:
    details = _parse_details(text)
    return None if details is None else details[0]


def _renderable(value: object, variant: type[Variant]) -> bool:
    """该值能否被这个形式精确渲染回来（越界时 cn2an 会抛 ValueError）。"""
    try:
        return _parse_text(_cn_text(value, variant)) == value
    except Exception:  # noqa: BLE001 - 依赖缺失/越界/解析失败都算"不可表示"
        return False


def _digit_run_length(text: str) -> int:
    """剥掉符号/百分词/补位零后"纯数字字符"的长度；含单位或非数字字符时为 0。"""
    body, _percent, _sign, _zeros, _neg = _strip(text)
    digits = body.replace("点", "")
    if not digits or not all(ch in DIGIT_CHARS for ch in digits):
        return 0
    return len(digits)


# ---------------------------------------------------------------- 形式


class _ChineseVariant(Variant):
    """三种形式共用的解析/渲染（差别只在认领规则与 cn2an 模式）。"""

    value_types = frozenset({int, float})
    format_fields = frozenset({"fill", "align", "width", "zero", "sign", "precision"})
    format_types = frozenset({FormatType.PERCENT})

    @classmethod
    def accepts(cls, value: object) -> bool:
        return super().accepts(value) and _renderable(value, cls)

    @classmethod
    def parse(cls, text: str, fmt: FormatSpec | None = None) -> list[Parsed]:
        details = _parse_details(text)
        if details is None:
            return []
        value, fmt0 = details
        return [Parsed(value, cls, cls.fit_fmt(value, text, fmt0))]

    @classmethod
    def render(cls, value: object, fmt: FormatSpec) -> str:
        return _render(value, fmt, cls)


class chinese(Glyph):
    """汉字字形：常规 / 直转（逐位） / 大写 三种形式。"""

    priority = 400
    summary = "汉字数字；渲染与解析交给 cn2an，补零用「零」，百分数用「百分之」"

    class lower(_ChineseVariant):
        """常规形式：六十五。"""

        priority = 10

        @classmethod
        def claim(cls, text: str) -> int:
            if not _has_cjk_marker(text):
                return 0                            # 纯阿拉伯数字交给 decimal
            if any(ch in UPPER_CHARS for ch in text):
                return 0                            # 大写串交给 upper
            if _digit_run_length(text) > 1:
                return 0                            # 多字符纯数字串交给 direct
            return 100 if _parse_text(text) is not None else 0

    class direct(_ChineseVariant):
        """直转形式（逐位）：六五。"""

        priority = 20

        @classmethod
        def claim(cls, text: str) -> int:
            if not _has_cjk_marker(text):
                return 0
            if any(ch in UPPER_CHARS for ch in text):
                return 0
            if _digit_run_length(text) == 0:
                return 0
            return 100 if _parse_text(text) is not None else 0

    class upper(_ChineseVariant):
        """大写形式：陆拾伍。"""

        priority = 30

        @classmethod
        def claim(cls, text: str) -> int:
            if not _has_cjk_marker(text):
                return 0
            if not any(ch in UPPER_CHARS for ch in text):
                return 0
            return 100 if _parse_text(text) is not None else 0
