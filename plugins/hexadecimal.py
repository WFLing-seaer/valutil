"""十六进制字形：``hexadecimal.upper`` / ``hexadecimal.lower``。

大小写模型（已裁定）
--------------------

* **形式决定整串大小写**：``upper`` → ``0X`` + 大写数字位；``lower`` → ``0x`` + 小写数字位。
* **解析**：全小写才算小写；只要出现一个大写字母（**前缀的 X、浮点的 P 也算**）就整串算大写。
* **默认**：没有大小写证据时用大写形式（十六进制习惯大写）—— 所以 ``upper.priority`` 更小。
* 格式里的 ``type``（``x``/``X``）不是大小写来源；它只在用户显式 ``format(v, spec)`` 时
  作为整串大小写的覆盖。``pound`` 决定前缀是否存在。

值域
----

* 整数：任意 int（负数 → ``-0X1F``）。
* 浮点：**C99 十六进制浮点**（``0x1.23p4``）；值域是有限浮点（inf/nan 不可表示）。
  渲染是"最短精确形式"（去掉尾随零、指数写 ``p4`` / ``p-3``）；解析用 ``float.fromhex``。
"""

from __future__ import annotations

import math
import re

from ..core import (
    FormatNotSupportedError, FormatSpec, FormatType, Glyph, GroupingOption, Parsed,
    RepresentationError, Sign, Variant, infer_width, pad_numeric,
)

__all__ = ["hexadecimal"]

_INT_RE = re.compile(
    r"^(?P<sign>[+-]?)(?P<prefix>0[xX])?(?P<digits>[0-9a-fA-F](?:[0-9a-fA-F_]*[0-9a-fA-F])?)$"
)
# 十六进制浮点：必须有小数点或 p 指数（否则 "0x123" 会被误当成浮点）；必须带 0x 前缀
_FLOAT_RE = re.compile(
    r"^(?P<sign>[+-]?)(?P<prefix>0[xX])"
    r"(?:"
    r"(?:[0-9a-fA-F]+\.[0-9a-fA-F]*|\.[0-9a-fA-F]+)(?:[pP][+-]?\d+)?"
    r"|[0-9a-fA-F]+[pP][+-]?\d+"
    r")$"
)

_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")


def _text_case(text: str) -> str | None:
    """整串大小写：``'lower'`` / ``'upper'`` / ``None``（串里没有字母，无法判定）。"""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return None
    return "upper" if any(c.isupper() for c in letters) else "lower"


def _case_matches(text: str, variant: type[Variant]) -> bool:
    case = _text_case(text)
    if case is None:
        return True
    return case == ("lower" if variant.case_char == "x" else "upper")


def _float_parts(value: float, case: str) -> tuple[str, str]:
    """分成 ``(前缀, 主体)``：主体是"最短精确"的尾数+指数，例如 ``('0x', '1.8p1')``。"""
    raw = abs(value).hex()                      # '0x1.8000000000000p+0'
    mant, _, exp = raw.partition("p")
    mant = mant[2:]                             # 去掉 0x
    if "." in mant:
        int_part, _, frac = mant.partition(".")
        frac = frac.rstrip("0")
        mant = int_part + ("." + frac if frac else "")
    exp = str(int(exp)) if exp else "0"          # '+0' → '0'，'-1' 保持
    if case == "X":
        return "0X", f"{mant}P{exp}".upper()
    return "0x", f"{mant}p{exp}"


class hexadecimal(Glyph):
    """十六进制字形：形式决定整串大小写，``pound`` 决定是否带 0x 前缀。"""

    priority = 300
    summary = "十六进制；形式决定整串大小写，pound 决定 0x 前缀（含 C99 十六进制浮点）"

    class upper(Variant):
        """大写十六进制（默认形式）：``0X41`` / ``0X1.8P1``。"""

        priority = 10
        value_types = frozenset({int, float})
        format_fields = frozenset(
            {"fill", "align", "sign", "pound", "zero", "width", "grouping_option"}
        )
        format_types = frozenset({FormatType.x, FormatType.X})
        case_char = "X"

        @classmethod
        def accepts(cls, value: object) -> bool:
            # 十六进制浮点只能表示有限浮点（inf/nan 不可表示）
            return super().accepts(value) and not (isinstance(value, float) and not math.isfinite(value))

        @classmethod
        def claim(cls, text: str) -> int:
            return _claim(text, cls)

        @classmethod
        def parse(cls, text: str, fmt: FormatSpec | None = None) -> list[Parsed]:
            return _parse(text, cls)

        @classmethod
        def render(cls, value: object, fmt: FormatSpec) -> str:
            return _render(value, fmt, cls)

        @classmethod
        def canonical_fmt(cls) -> FormatSpec:
            return FormatSpec(pound=True)

    class lower(Variant):
        """小写十六进制：``0x41`` / ``0x1.8p1``。"""

        priority = 20
        value_types = frozenset({int, float})
        format_fields = frozenset(
            {"fill", "align", "sign", "pound", "zero", "width", "grouping_option"}
        )
        format_types = frozenset({FormatType.x, FormatType.X})
        case_char = "x"

        @classmethod
        def accepts(cls, value: object) -> bool:
            return super().accepts(value) and not (isinstance(value, float) and not math.isfinite(value))

        @classmethod
        def claim(cls, text: str) -> int:
            return _claim(text, cls)

        @classmethod
        def parse(cls, text: str, fmt: FormatSpec | None = None) -> list[Parsed]:
            return _parse(text, cls)

        @classmethod
        def render(cls, value: object, fmt: FormatSpec) -> str:
            return _render(value, fmt, cls)

        @classmethod
        def canonical_fmt(cls) -> FormatSpec:
            return FormatSpec(pound=True)


def _claim(text: str, variant: type[Variant]) -> int:
    if _FLOAT_RE.match(text):
        return 95 if _case_matches(text, variant) else 0     # 十六进制浮点必须带 0x 前缀
    m = _INT_RE.match(text)
    if not m:
        return 0
    if not _case_matches(text, variant):
        return 0
    return 95 if m.group("prefix") else 30


def _parse(text: str, variant: type[Variant]) -> list[Parsed]:
    mf = _FLOAT_RE.match(text)
    if mf is not None:
        if not _case_matches(text, variant):
            return []
        try:
            value = float.fromhex(text)
        except (ValueError, OverflowError):
            return []
        if not math.isfinite(value):
            return []
        int_part = (mf.group(0).split(".")[0].lstrip("+-").lower().removeprefix("0x"))
        zero = len(int_part) > 1 and int_part.startswith("0")
        fmt0 = FormatSpec(
            sign=Sign.PLUS if mf.group("sign") == "+" else Sign.NONE,
            pound=True,
            zero=zero,
            width=infer_width(text, zero),
        )
        return [Parsed(value, variant, fmt0)]

    m = _INT_RE.match(text)
    if m is None or not _case_matches(text, variant):
        return []
    sign, prefix, digits = m.group("sign"), m.group("prefix"), m.group("digits")
    value = int(sign + digits.replace("_", ""), 16)
    # 前导零是补位证据（与 decimal 一致）：裸十六进制同样适用，"0A" 与 "0x0A" 都记 width
    zero = len(digits) > 1 and digits.startswith("0")
    fmt0 = FormatSpec(
        sign=Sign.PLUS if sign == "+" else Sign.NONE,
        pound=prefix is not None,
        zero=zero,
        width=infer_width(text, zero),
        grouping_option=GroupingOption.UNDERSCORE if "_" in digits else GroupingOption.NONE,
    )
    return [Parsed(value, variant, fmt0)]


def _render(value: object, fmt: FormatSpec, variant: type[Variant]) -> str:
    # 大小写来源：显式 format(v, spec) 里写了 x/X 就听它的，否则听形式的
    case = variant.case_char
    if fmt.type in (FormatType.x, FormatType.X):
        case = fmt.type.value
    if isinstance(value, float):
        return _render_float(value, fmt, case)
    return _render_int(int(value), fmt, case)


def _render_int(value: int, fmt: FormatSpec, case: str) -> str:
    spec = fmt.py_spec(type=FormatType(case))
    try:
        return format(value, spec)
    except (ValueError, TypeError) as exc:
        raise FormatNotSupportedError(
            f"hexadecimal.{'upper' if case == 'X' else 'lower'} 不能以 {spec!r} 渲染 {value!r}：{exc}"
        ) from None


def _render_float(value: float, fmt: FormatSpec, case: str) -> str:
    if not math.isfinite(value):
        raise RepresentationError(f"十六进制浮点无法表示 {value!r}")
    prefix, body = _float_parts(value, case)
    if not fmt.pound:
        prefix = ""
    sign = "-" if (value < 0 or math.copysign(1.0, value) < 0) else ""
    if not sign and fmt.sign is Sign.PLUS:
        sign = "+"
    elif not sign and fmt.sign is Sign.SPACE:
        sign = " "
    return pad_numeric(body, sign, fmt, prefix)
