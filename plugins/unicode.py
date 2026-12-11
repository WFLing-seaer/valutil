"""Unicode 字形：单个字符即其码点。

* 形式：``unicode.unicode`` —— ``A`` = 65、``喵`` = 21941
* 认领：任意**单个**字符（多字符串不认领）
* 格式：只有 fill/align/width 有意义（字符串类排版）
* 值域：0..0x10FFFF，排除代理区
"""

from __future__ import annotations

from ..core import (
    FormatNotSupportedError, FormatSpec, FormatType, Glyph, Parsed, Variant, string_spec,
)

__all__ = ["unicode"]


class unicode(Glyph):
    """Unicode 字形：单个字符表示其码点。"""

    priority = 100
    summary = "单个字符表示其码点"

    class unicode(Variant):
        """码点写法：``A`` = 65，``喵`` = 21941。"""

        priority = 10
        value_types = frozenset({int})
        format_fields = frozenset({"fill", "align", "width"})
        format_types = frozenset({FormatType.s})

        @classmethod
        def accepts(cls, value: object) -> bool:
            if not super().accepts(value):
                return False
            n = int(value)  # type: ignore[arg-type]
            return 0 <= n <= 0x10FFFF and not (0xD800 <= n <= 0xDFFF)

        @classmethod
        def claim(cls, text: str) -> int:
            return 50 if len(text) == 1 else 0

        @classmethod
        def parse(cls, text: str, fmt: FormatSpec | None = None) -> list[Parsed]:
            # 单字符没有补位证据 → 格式留空
            return [Parsed(ord(text), cls, FormatSpec())]

        @classmethod
        def render(cls, value: object, fmt: FormatSpec) -> str:
            ch = chr(int(value))  # type: ignore[arg-type]
            spec = string_spec(fmt)
            try:
                return format(ch, spec)
            except (ValueError, TypeError) as exc:
                raise FormatNotSupportedError(
                    f"unicode.unicode 不能以 {spec!r} 渲染 {value!r}：{exc}"
                ) from None
