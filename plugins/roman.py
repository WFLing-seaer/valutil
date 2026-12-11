"""罗马数字字形：``roman.ascii`` / ``roman.unicode``（渲染与解析都交给 rn2an）。

不自己造罗马数字表 —— 环境里的 ``rn2an`` 已经提供完整能力：

* ``rn2an.an2rnA`` → ASCII 形式（``CXXIII``）
* ``rn2an.an2rn``  → Unicode 形式（``ⅭⅩⅩⅢ``，1..12 用预组合字符 ``Ⅻ``）
* ``rn2an.rn2an``  → 解析（宽松：``xii``、``IIII``、``MMMM`` 都收）

形式判别按字符集：``roman.unicode`` 要求含非 ASCII 罗马字符（Ⅰ–Ⅻ、ⅬⅭⅮⅯ、上划线形式），
``roman.ascii`` 要求全 ASCII。解析结果按规范形式重新渲染（所以小写/非规范写法会被规范化）。

值域（已裁定）：**能被该形式的规范渲染精确表示的非负整数**。
``0`` → ``N``、``1..3999`` → 常见写法、``4000+`` → 带上划线；负数与分数（``S`` = 1/2）都不接受。
"""

from __future__ import annotations

from typing import ClassVar

from ..core import FormatSpec, Glyph, Parsed, Variant, string_spec

__all__ = ["roman"]

try:  # pragma: no cover - 取决于运行环境
    import rn2an as _rn2an
except ImportError:  # pragma: no cover
    _rn2an = None

_DEP_MISSING = (
    "roman 字形需要 rn2an 库（罗马数字 ↔ 阿拉伯数字）。请先安装：pip install rn2an"
)


def _text(value: int, variant: type[Variant]) -> str:
    if _rn2an is None:
        raise NotImplementedError(_DEP_MISSING)
    return _rn2an.an2rn(value) if variant.unicode_form else _rn2an.an2rnA(value)


def _renderable(value: int, variant: type[Variant]) -> bool:
    """该值能否被这个形式的规范渲染**精确**表示（渲染后退回来必须还是同一个值）。"""
    if value < 0:
        return False
    try:
        return _rn2an.rn2an(_text(value, variant)) == value
    except Exception:  # noqa: BLE001 - rn2an 对越界值抛 ValueError
        return False


def _parse(text: str, variant: type[Variant]) -> int | None:
    """按形式的字符集与值域解析；不受理则 None。"""
    if _rn2an is None:
        raise NotImplementedError(_DEP_MISSING)
    if not text:
        return None
    if variant.unicode_form:
        if not any(ord(ch) > 127 for ch in text):     # 必须含专用罗马数字字符
            return None
    elif not text.isascii():
        return None
    try:
        value = _rn2an.rn2an(text)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(value, int) or value < 0:       # 罗马分数不在本字形值域内
        return None
    return value if _renderable(value, variant) else None


class roman(Glyph):
    """罗马数字字形（渲染/解析由 rn2an 提供）。"""

    priority = 400
    summary = "罗马数字；只有 fill/align/width 有意义（渲染与解析交给 rn2an）"

    class ascii(Variant):
        """ASCII 罗马数字：``LXV`` / ``CXXIII``。"""

        priority = 10
        value_types = frozenset({int})
        format_fields = frozenset({"fill", "align", "width"})
        format_types = frozenset()
        unicode_form: ClassVar[bool] = False

        @classmethod
        def accepts(cls, value: object) -> bool:
            return super().accepts(value) and _renderable(int(value), cls)  # type: ignore[arg-type]

        @classmethod
        def claim(cls, text: str) -> int:
            if _parse(text, cls) is None:
                return 0
            # 单字母弱认领：让 V("C") 归 unicode 字形（与 V("A") 同构）
            return 80 if len(text) > 1 else 40

        @classmethod
        def parse(cls, text: str, fmt: FormatSpec | None = None) -> list[Parsed]:
            value = _parse(text, cls)
            return [] if value is None else [Parsed(value, cls, FormatSpec())]

        @classmethod
        def render(cls, value: object, fmt: FormatSpec) -> str:
            return format(_text(int(value), cls), string_spec(fmt))  # type: ignore[arg-type]

    class unicode(Variant):
        """Unicode 罗马数字：``ⅬⅩⅤ`` / ``ⅭⅩⅩⅢ``。"""

        priority = 20
        value_types = frozenset({int})
        format_fields = frozenset({"fill", "align", "width"})
        format_types = frozenset()
        unicode_form: ClassVar[bool] = True

        @classmethod
        def accepts(cls, value: object) -> bool:
            return super().accepts(value) and _renderable(int(value), cls)  # type: ignore[arg-type]

        @classmethod
        def claim(cls, text: str) -> int:
            return 85 if _parse(text, cls) is not None else 0

        @classmethod
        def parse(cls, text: str, fmt: FormatSpec | None = None) -> list[Parsed]:
            value = _parse(text, cls)
            return [] if value is None else [Parsed(value, cls, FormatSpec())]

        @classmethod
        def render(cls, value: object, fmt: FormatSpec) -> str:
            return format(_text(int(value), cls), string_spec(fmt))  # type: ignore[arg-type]
