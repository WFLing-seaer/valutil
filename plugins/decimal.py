"""十进制阿拉伯数字字形（也是阶段 1 唯一能容纳 complex 的字形）。

* 形式：``decimal.decimal`` —— ``123`` / ``3.14`` / ``(1+2j)``
* 认领：合法数值字面量（int / float / 复数，允许 ``,``/``_`` 分组、复数两侧括号）
* 格式：交给 Python 的 format spec；定点小数推断出的类型码是 ``f``（inf/nan 常小写）
* 值域：int / float / complex
"""

from __future__ import annotations

import re

from ..core import (
    Align, FormatNotSupportedError, FormatSpec, FormatType, Glyph, GroupingOption,
    Parsed, Sign, Variant, infer_width,
)

__all__ = ["decimal"]

_NUM = r"(?:\d+(?:_\d+)*|\d{1,3}(?:,\d{3})+)(?:\.\d*)?(?:[eE][+-]?\d+)?"
_NUMBER_RE = re.compile(
    rf"^(?P<lead> *)(?:(?P<real>[+-]?{_NUM}))?(?:(?P<imag>[+-]?{_NUM})[jJ])?$"
)


def _match(text: str) -> tuple[re.Match[str] | None, bool]:
    """匹配十进制数值。返回 ``(match, parenthesized)``。

    Python 渲染带实部的复数时会加括号（``format(1+2j, "")`` → ``"(1+2j)"``），
    为了让"显示串能被自己解析回来"，括号形式也算合法写法。
    """
    m = _NUMBER_RE.match(text)
    if m is not None and (m.group("real") or m.group("imag")):
        return m, False
    stripped = text.strip()
    if len(stripped) > 2 and stripped.startswith("(") and stripped.endswith(")"):
        inner = _NUMBER_RE.match(stripped[1:-1])
        if inner is not None and (inner.group("real") or inner.group("imag")):
            return inner, True
    return None, False


def _value(text: str) -> int | float:
    body = text.replace(",", "").replace("_", "")
    if "." in body or "e" in body or "E" in body:
        return float(body)
    return int(body)


class decimal(Glyph):
    """十进制阿拉伯数字字形。"""

    priority = 200
    summary = "十进制的 Python 数值字面量写法"

    class decimal(Variant):
        """常规十进制写法：``123`` / ``3.14`` / ``1+2j``。"""

        priority = 10
        value_types = frozenset({int, float, complex})
        format_fields = None      # 全部字段
        format_types = None       # 全部类型码（不支持的组合由 Python 报错，再包成 FormatNotSupportedError）

        @classmethod
        def claim(cls, text: str) -> int:
            m, _paren = _match(text)
            if m is None:
                return 0
            return 90 if m.group("lead") else 100

        @classmethod
        def parse(cls, text: str, fmt: FormatSpec | None = None) -> list[Parsed]:
            m, _paren = _match(text)
            if m is None:
                return []
            lead, real, imag = m.group("lead"), m.group("real"), m.group("imag")
            if imag is not None:
                value: int | float | complex = complex(
                    float(_value(real)) if real else 0.0, float(_value(imag))
                )
            else:
                value = _value(real)  # type: ignore[arg-type]

            is_complex = imag is not None
            body = real if real is not None else imag
            assert body is not None
            core = body.lstrip("+-")
            int_part, dot, frac = core.partition(".")
            has_exp = ("e" in core) or ("E" in core)
            grouping = GroupingOption.NONE
            if "," in core:
                grouping = GroupingOption.COMMA
            elif "_" in core:
                grouping = GroupingOption.UNDERSCORE
            digits_only = int_part.replace(",", "").replace("_", "")
            # 前导零是补位证据（"007"）
            zero = bool(
                not is_complex and not has_exp and not dot
                and len(digits_only) > 1 and digits_only.startswith("0")
            )
            if is_complex:
                ty, precision = FormatType.NONE, None
            elif has_exp:
                # 指数字母的大小写来自源串；定点小数没有字母可依据 → 用 f（inf/nan 常小写）
                ty = FormatType.E if "E" in core else FormatType.e
                # 尾数没有小数位时（如 "1e5"）精度取 0，渲染才接近源串
                precision = len(frac) if dot else 0
            elif dot:
                ty, precision = FormatType.f, len(frac)
            else:
                ty, precision = FormatType.d, None
            fmt0 = FormatSpec(
                fill=" " if lead else "",
                align=Align.RIGHT if lead else Align.NONE,
                sign=Sign.PLUS if body.startswith("+") else Sign.NONE,
                pound=False, zero=zero,
                width=infer_width(text, bool(lead) or zero),
                grouping_option=grouping, precision=precision, type=ty,
            )
            return [Parsed(value, cls, cls.fit_fmt(value, text, fmt0))]

        @classmethod
        def render(cls, value: object, fmt: FormatSpec) -> str:
            spec = fmt.py_spec()
            try:
                return format(value, spec)
            except (ValueError, TypeError) as exc:
                raise FormatNotSupportedError(
                    f"decimal.decimal 不能以 {spec!r} 渲染 {value!r}"
                    f"（值类型 {type(value).__name__}）：{exc}"
                ) from None
