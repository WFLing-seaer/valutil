"""valutil —— 显示与值分离的数值对象（核心）。

一个 :class:`Value` 是「数值 + 显示样式 + 固化标记」：

* **字形 glyph**：书写系统（``decimal`` / ``hexadecimal`` / ``unicode`` / ``roman`` / ``chinese``）
* **形式 variant**：同一字形内的表现（``hexadecimal.upper`` / ``hexadecimal.lower`` …）
* **格式 fmt**：同一形式内的排版取值（:class:`FormatSpec`）
* **固化 solidity**：该字符串不可能被同维度的其它选择解释时，该维度固化
  （``variantsolid ⇒ glyphsolid``；repr 里 ``a.b*`` 是 ``a*.b*`` 的简写）

三种转换语义严格区分：

===============  ======  ======
名称              值      显示串
===============  ======  ======
形式直转 direct    不变    变    （同字形内换形式）
字形强转 strong    可变    不变  （跨字形，重新解析显示串）
重渲染 render      不变    变    （``use_glyph`` / ``use_variant``）
===============  ======  ======

布局
----

* 本文件 = **核心**：格式 / 插件协议 / 解析 / 显示 / 值类型 / 转换 / 趋同 / 算术，以及给插件作者用的工具函数。
* ``valutil_glyphs/`` = **挂载的字形插件目录**：每个字形一个模块，字形专用逻辑（含中文相关）都在那里，
  核心不内嵌任何具体字形。本文件底部会自动挂载它。
* 第三方字形包可以用 :func:`mount` 挂载，例如 ``mount("my_pkg.valutil_plugins")``。

新增字形 = 在插件模块里 ``class foo(Glyph)``；新增形式 = 在字形类体内写 ``class bar(Variant)``。
完整设计、规则表与待确认项见 DESIGN.md。
"""

from __future__ import annotations

import math
import operator
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from enum import Enum
from types import ModuleType
from typing import Any, ClassVar

__version__ = "0.3.0"


# =============================================================================
# 策略开关
# =============================================================================


@dataclass
class Policy:
    """全局策略开关（每个都在 DESIGN.md 有对应条目，可一行翻转）。"""

    infer_width_without_evidence: bool = False
    """是否在没有补位证据时也把 width 推断成串长。

    默认 False（已裁定）：只在**明确能确认 width** 时才推断——即串里有补位证据
    （前导空格、前导零）。否则 width 留最小值 0（= 未固化）。
    因此 ``infer_format("3.14")`` 的 width 是 0、``V("III")*V("III")`` 显示 ``IX``。
    """

    drop_width_on_glyph_change: bool = True
    """换字形时丢弃 width（width 是"旧字形下这个串有多宽"）。"""

    explicit_glyph_solidifies: bool = True
    """显式 ``glyph=`` 默认等同于"明确声明唯一解析方式"，即字形固化。"""

    explicit_variant_solidifies: bool = True
    """显式 ``variant=`` 默认固化形式（并因不变量连带固化字形）。"""

    strict_explicit_format: bool = True
    """``format(v, spec)`` 显式传入 spec 时，不支持的字段/类型抛 FormatNotSupportedError。"""

    strong_fallback_to_render: bool = True
    """字形强转失败（目标字形不认该显示串）时回退为"值保持重渲染"。"""

    global_fallback: bool = True
    """结果两个输入字形都装不下时，回退到能容纳该值的字形（已裁定"需要有"）。

    关掉它则改为抛 RepresentationError。候选顺序见 :attr:`fallback_glyph_order`。
    """

    fallback_glyph_order: tuple[str, ...] = ("decimal", "hexadecimal", "chinese", "roman", "unicode")
    """回退**专用**的字形优先级链，与趋同用的 ``Glyph.priority`` 完全无关。

    默认 ``decimal`` 打头：十进制能装下所有数值，是"没有更好选择时"最不意外的兜底；
    之后才是十六进制 / 汉字等具体记数法。名字不在这条链里的字形（第三方插件）排在链尾，
    彼此之间仍按 ``Glyph.priority``。
    """

    def reset(self) -> None:
        for f in self.__dataclass_fields__:
            setattr(self, f, self.__dataclass_fields__[f].default)


policy = Policy()


class _Sentinel:
    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        self.name = name

    def __repr__(self) -> str:  # pragma: no cover - 仅调试
        return self.name


_UNSET = _Sentinel("UNSET")
"""区分"未传参"与"显式传 None/False"。"""


# =============================================================================
# 异常
# =============================================================================


class ValutilError(Exception):
    """valutil 所有异常的基类。"""


class ParseError(ValutilError, ValueError):
    """字符串无法被任何（候选范围内的）字形/形式解析。"""


class ConversionError(ValutilError, ValueError):
    """转换（直转/强转/重渲染）无法完成。"""


class RepresentationError(ValutilError, ValueError):
    """目标形式/字形容纳不下该值。"""


class FormatNotSupportedError(ValutilError, ValueError):
    """形式不支持该格式规格。"""


# =============================================================================
# 枚举（repr/str 只打印成员名，便于 FormatSpec 的可读显示）
# =============================================================================


class _NamedEnum(Enum):
    def __repr__(self) -> str:
        return self.name

    def __str__(self) -> str:
        return self.name

    def __format__(self, spec: str) -> str:
        if spec:
            raise TypeError(f"{type(self).__name__} 不支持格式规格 {spec!r}")
        return self.name


class Align(_NamedEnum):
    LEFT = "<"
    RIGHT = ">"
    CENTER = "^"
    EQUAL = "="  # Python 的 '='：补位插在符号之后、数字之前
    NONE = None  # 哨兵：未固化
    UNSET = None  # 别名


class Sign(_NamedEnum):
    PLUS = "+"
    MINUS = "-"
    SPACE = " "
    NONE = None
    UNSET = None


class GroupingOption(_NamedEnum):
    COMMA = ","
    UNDERSCORE = "_"
    NONE = None
    UNSET = None


class FormatType(_NamedEnum):
    """格式类型码，成员名与 Python format spec 的类型字符一一对应。

    注意 ``f``/``F``、``e``/``E``、``x``/``X`` 是**不同成员**（大小写影响 nan/inf 的拼写、
    十六进制的整串大小写）。推断默认值（已裁定）：定点小数用 ``f``（inf/nan 常小写），
    十六进制用大写形式（hex 常大写）。
    """

    b = "b"
    c = "c"
    d = "d"
    e = "e"
    E = "E"
    f = "f"
    F = "F"
    g = "g"
    G = "G"
    n = "n"
    o = "o"
    s = "s"
    x = "x"
    X = "X"
    PERCENT = "%"
    NONE = None
    UNSET = None


_FIELD_NAMES: tuple[str, ...] = (
    "fill",
    "align",
    "sign",
    "pound",
    "zero",
    "width",
    "grouping_option",
    "precision",
)

_SPEC_RE = re.compile(
    r"""
    ^
    (?:(?P<fill>.)?(?P<align>[<>=^]))?
    (?P<sign>[+\- ])?
    (?P<alt>\#)?
    (?P<zero>0)?
    (?P<width>\d+)?
    (?P<group>[,_])?
    (?:\.(?P<prec>\d+))?
    (?P<type>[bcdDeEfFgGnosxX%])?
    $
    """,
    re.VERBOSE,
)

_ALIGN_BY_CHAR = {"<": Align.LEFT, ">": Align.RIGHT, "^": Align.CENTER, "=": Align.EQUAL}


# =============================================================================
# FormatSpec
# =============================================================================


@dataclass(frozen=True, slots=True)
class FormatSpec:
    """格式规格。**没有**整体固化维度：逐字段用哨兵（枚举）或最小值（良序值）表示未固化。

    合并（趋同）规则见 :func:`unify_format`：有序字段取大，无序字段一方哨兵取另一方、否则取左。
    """

    fill: str = ""
    align: Align = Align.NONE
    sign: Sign = Sign.NONE
    pound: bool = False
    zero: bool = False
    width: int = 0
    grouping_option: GroupingOption = GroupingOption.NONE
    precision: int | None = None
    type: FormatType = FormatType.NONE

    # ---------------------------------------------------------------- 显示
    def __repr__(self) -> str:
        parts = [
            f'fill="{self.fill}"',
            f"align={self.align.name}",
            f"sign={self.sign.name}",
            f"pound={self.pound}",
            f"zero={self.zero}",
            f"width={self.width}",
            f"grouping_option={self.grouping_option.name}",
            f"precision={self.precision}",
            f"type={self.type.name}",
        ]
        return "FormatSpec(" + ", ".join(parts) + ")"

    # ---------------------------------------------------------------- 查询
    def is_empty(self) -> bool:
        return (
            not self.fill
            and self.align is Align.NONE
            and self.sign is Sign.NONE
            and not self.pound
            and not self.zero
            and self.width == 0
            and self.grouping_option is GroupingOption.NONE
            and self.precision is None
            and self.type is FormatType.NONE
        )

    def field_is_set(self, name: str) -> bool:
        value = getattr(self, name)
        if name == "fill":
            return bool(value)
        if name in ("align", "sign", "grouping_option", "type"):
            return value is not type(value).NONE
        if name in ("pound", "zero"):
            return bool(value)
        if name == "width":
            return value > 0
        if name == "precision":
            return value is not None
        raise KeyError(name)  # pragma: no cover

    def set_fields(self) -> frozenset[str]:
        return frozenset(n for n in _FIELD_NAMES if self.field_is_set(n))

    def without(self, names: Iterable[str]) -> FormatSpec:
        """清空给定字段（回到未固化哨兵/最小值）。"""
        blank = FormatSpec()
        return replace(self, **{n: getattr(blank, n) for n in names})

    # ---------------------------------------------------------------- 与 Python spec 互转
    def py_spec(self, *, type: FormatType | None = None) -> str:
        """导出为 Python format spec 字符串。``type`` 可覆盖类型字符（None = 用自身）。"""
        t = self.type if type is None else type
        out = []
        if self.align is not Align.NONE:
            out.append((self.fill or "") + self.align.value)
        if self.sign is not Sign.NONE:
            out.append(self.sign.value)
        if self.pound:
            out.append("#")
        if self.zero:
            out.append("0")
        if self.width:
            out.append(str(self.width))
        if self.grouping_option is not GroupingOption.NONE:
            out.append(self.grouping_option.value)
        if self.precision is not None:
            out.append("." + str(self.precision))
        if t is not FormatType.NONE:
            out.append(t.value)
        return "".join(out)

    @classmethod
    def parse(cls, spec: str | FormatSpec) -> FormatSpec:
        """从 Python format spec 字符串解析（也是 :meth:`FormatSpec.coerce`）。"""
        if isinstance(spec, FormatSpec):
            return spec
        if not isinstance(spec, str):
            raise TypeError(f"格式规格必须是 str 或 FormatSpec，得到 {type(spec).__name__}")
        if "z" in spec:
            raise FormatNotSupportedError("未支持 z（负数零归一）标志")
        m = _SPEC_RE.match(spec)
        if not m:
            raise FormatNotSupportedError(f"无法解析的格式规格：{spec!r}")
        g = m.groupdict()
        ty = FormatType.NONE
        if g["type"]:
            ty = FormatType(g["type"]) if g["type"] != "%" else FormatType.PERCENT
        return cls(
            fill=g["fill"] or "",
            align=_ALIGN_BY_CHAR[g["align"]] if g["align"] else Align.NONE,
            sign={"+": Sign.PLUS, "-": Sign.MINUS, " ": Sign.SPACE}[g["sign"]] if g["sign"] else Sign.NONE,
            pound=bool(g["alt"]),
            zero=bool(g["zero"]),
            width=int(g["width"]) if g["width"] else 0,
            grouping_option={"": GroupingOption.NONE, ",": GroupingOption.COMMA, "_": GroupingOption.UNDERSCORE}[g["group"] or ""],
            precision=int(g["prec"]) if g["prec"] is not None else None,
            type=ty,
        )

    coerce = parse

    # ---------------------------------------------------------------- 合并
    def merge(self, other: FormatSpec) -> FormatSpec:
        return unify_format(self, other)


def _merge_left(a, b, sentinel):
    """无序字段：一方为哨兵则取另一方，否则取左。"""
    if a == sentinel:
        return b
    if b == sentinel:
        return a
    return a


def _merge_max(a, b):
    """良序字段：取大（None 视为最小）。"""
    if a is None:
        return b
    if b is None:
        return a
    return max(a, b)


def unify_format(a: str | FormatSpec | None, b: str | FormatSpec | None) -> FormatSpec:
    """格式趋同：逐字段合并（有序取大，无序一方哨兵取另一方、否则取左）。"""
    fa = FormatSpec.coerce(a) if a is not None else FormatSpec()
    fb = FormatSpec.coerce(b) if b is not None else FormatSpec()
    return FormatSpec(
        fill=_merge_left(fa.fill, fb.fill, ""),
        align=_merge_left(fa.align, fb.align, Align.NONE),
        sign=_merge_left(fa.sign, fb.sign, Sign.NONE),
        pound=fa.pound or fb.pound,
        zero=fa.zero or fb.zero,
        width=_merge_max(fa.width, fb.width),
        grouping_option=_merge_left(fa.grouping_option, fb.grouping_option, GroupingOption.NONE),
        precision=_merge_max(fa.precision, fb.precision),
        type=_merge_left(fa.type, fb.type, FormatType.NONE),
    )


# =============================================================================
# 插件协议：Variant / Glyph
# =============================================================================


@dataclass(frozen=True, slots=True)
class Parsed:
    """一次形式解析的结果。固化标记不在此处，由核心解析器按完整候选集判定。"""

    value: object
    variant: type[Variant]
    fmt: FormatSpec
    score: int = 0


class Variant:
    """形式（嵌在字形类体内定义，故 ``__qualname__`` 形如 ``hexadecimal.upper``）。"""

    name: ClassVar[str] = ""
    glyph: ClassVar[type[Glyph] | None] = None
    priority: ClassVar[int] = 100  # 字形内默认形式选择，小者优先（也是解析并列时的次序）
    value_types: ClassVar[frozenset[type]] = frozenset({int, float, complex})
    format_fields: ClassVar[frozenset[str] | None] = None  # None = 全部字段
    format_types: ClassVar[frozenset[FormatType] | None] = None  # None = 全部类型
    implemented: ClassVar[bool] = True  # False = 占位实现（全局回退会跳过它）
    summary: ClassVar[str] = ""

    # ---------------------------------------------------------------- 标签
    @classmethod
    def label(cls) -> str:
        g = cls.glyph.name if cls.glyph is not None else "?"
        return f"{g}.{cls.name}"

    # ---------------------------------------------------------------- 值域
    @classmethod
    def accepts(cls, value: object) -> bool:
        value = as_builtin(value)  # numpy 标量按内置类型算
        return type(value) in cls.value_types

    @classmethod
    def coerce(cls, value: object) -> object:
        """把值降级到能容纳的最简类型；容纳不下则抛 RepresentationError。"""
        value = simplify(value)
        if cls.accepts(value):
            return value
        t = int if type(value) is bool else type(value)
        if t in cls.value_types:
            raise RepresentationError(f"{cls.label()} 无法表示 {value!r}（值类型没问题，但超出该形式的可表示范围）")
        raise RepresentationError(
            f"{cls.label()} 容纳不下 {value!r}（值类型 {t.__name__}）；" f"该形式可容纳：{sorted(x.__name__ for x in cls.value_types)}"
        )

    # ---------------------------------------------------------------- 格式能力
    @classmethod
    def unsupported(cls, fmt: FormatSpec) -> frozenset[str]:
        bad: set[str] = set()
        if cls.format_fields is not None:
            for name in _FIELD_NAMES:
                if name not in cls.format_fields and fmt.field_is_set(name):
                    bad.add(name)
        if cls.format_types is not None and fmt.type is not FormatType.NONE and fmt.type not in cls.format_types:
            bad.add("type")
        return frozenset(bad)

    @classmethod
    def adapt(cls, fmt: FormatSpec) -> FormatSpec:
        """把不适用的格式字段静默丢掉（转换/显示路径用）。"""
        return fmt.without(cls.unsupported(fmt))

    @classmethod
    def check(cls, fmt: FormatSpec) -> None:
        """严格检查（显式 ``format(v, spec)`` 用），不适用则报错。"""
        bad = cls.unsupported(fmt)
        if bad:
            hint = _SUPPORT_HINT.get(cls.label(), "")
            raise FormatNotSupportedError(f"{cls.label()} 不支持格式字段/类型：{sorted(bad)}；{hint}".rstrip("；"))

    # ---------------------------------------------------------------- 解析/渲染
    @classmethod
    def claim(cls, text: str) -> int:
        """认领强度；0 = 不认领。"""
        raise NotImplementedError

    @classmethod
    def parse(cls, text: str, fmt: FormatSpec | None = None) -> list[Parsed]:
        raise NotImplementedError

    @classmethod
    def render(cls, value: object, fmt: FormatSpec) -> str:
        raise NotImplementedError

    @classmethod
    def accept_forms(cls, value: object, fmt: FormatSpec) -> frozenset[str]:
        """该值在该格式下所有"合法渲染串"的集合（解析校验与形式歧义判定都用它）。"""
        return frozenset({cls.render(value, fmt)})

    @classmethod
    def canonical_fmt(cls) -> FormatSpec:
        """该形式的"规范格式"：换字形进来、没有别的信息时用什么渲染。

        只有带基数前缀的字形需要覆盖它（十六进制：``pound=True``，即保留 0x 前缀）。
        """
        return FormatSpec()

    @classmethod
    def fit_fmt(cls, value: object, text: str, fmt: FormatSpec) -> FormatSpec:
        """解析用：推断出的格式应能还原原串，否则逐级降级。

        降级只丢"补位类"字段（zero/width/fill/align/grouping），**保留 type/precision**——
        类型码与精度是形状信息，丢了反而失真（例如指数写法 ``1e5``：Python 渲染成 ``1e+05``，
        与源串不完全一致，但保留 ``type=e, precision=0`` 比退化成 ``100000.0`` 更贴近）。
        """
        padding = {"zero", "width", "fill", "align", "grouping_option"}
        trials = [
            fmt,
            fmt.without({"zero"}),
            fmt.without(padding),
            fmt.without(padding | {"precision"}),
        ]
        for cand in trials:
            try:
                if text in cls.accept_forms(value, cand):
                    return cand
            except ValutilError:
                continue
        return fmt.without(padding)


_SUPPORT_HINT: dict[str, str] = {
    "roman.ascii": "罗马数字只有 fill/align/width 有意义",
    "roman.unicode": "罗马数字只有 fill/align/width 有意义",
    "hexadecimal.lower": "十六进制只接受 x/X 类型码",
    "hexadecimal.upper": "十六进制只接受 x/X 类型码",
    "chinese.lower": "汉字只有 fill/align/width/zero 有意义，补零用「零」",
    "chinese.direct": "汉字只有 fill/align/width/zero 有意义，补零用「零」",
    "chinese.upper": "汉字只有 fill/align/width/zero 有意义，补零用「零」",
}


class Glyph:
    """字形（书写系统）。新增字形 = ``class foo(Glyph)``；新增形式 = 类体内 ``class bar(Variant)``。"""

    name: ClassVar[str] = ""
    priority: ClassVar[int] = 0  # 趋同优先级，大者胜
    summary: ClassVar[str] = ""
    variants: ClassVar[tuple[type[Variant], ...]] = ()
    default_variant: ClassVar[type[Variant] | None] = None

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if not cls.name:
            cls.name = cls.__name__
        variants: list[type[Variant]] = []
        for attr, obj in vars(cls).items():
            if isinstance(obj, type) and issubclass(obj, Variant) and obj is not Variant:
                if not obj.name:
                    obj.name = attr
                obj.glyph = cls
                variants.append(obj)
        variants.sort(key=lambda v: v.priority)
        cls.variants = tuple(variants)
        cls.default_variant = variants[0] if variants else None
        register_glyph(cls)

    @classmethod
    def register_variant(cls, variant: type[Variant]) -> type[Variant]:
        """外挂一个形式（形式类定义在字形类体之外时使用）。"""
        if not variant.name:
            variant.name = variant.__name__
        variant.glyph = cls
        vs = list(cls.variants)
        if variant not in vs:
            vs.append(variant)
        vs.sort(key=lambda v: v.priority)
        cls.variants = tuple(vs)
        cls.default_variant = vs[0]
        return variant

    @classmethod
    def label(cls) -> str:
        return cls.name

    @classmethod
    def parse_all(cls, text: str) -> list[Parsed]:
        out: list[Parsed] = []
        for v in cls.variants:
            score = v.claim(text)
            if score > 0:
                out.extend(v.parse(text))
        return out


_GLYPHS: dict[str, type[Glyph]] = {}
_GLYPH_ORDER: dict[type[Glyph], int] = {}


def register_glyph(glyph: type[Glyph]) -> None:
    _GLYPH_ORDER[glyph] = len(_GLYPHS)
    _GLYPHS[glyph.name] = glyph


def glyphs() -> tuple[type[Glyph], ...]:
    """已注册字形，按挂载/定义顺序。"""
    return tuple(_GLYPHS.values())


def glyph_by_name(name: str) -> type[Glyph]:
    try:
        return _GLYPHS[name]
    except KeyError:
        raise KeyError(f"未注册的字形：{name!r}（已有：{sorted(_GLYPHS)}）") from None


def mount(target: str | ModuleType) -> tuple[type[Glyph], ...]:
    """挂载一个字形插件模块/包，返回它新注册的字形。

    插件模块只要在导入时定义 ``Glyph`` 子类即可（定义即注册），不需要额外声明。
    """
    import importlib

    before = set(_GLYPH_ORDER)
    module = importlib.import_module(target) if isinstance(target, str) else target
    new = tuple(g for g in _GLYPHS.values() if g not in before)
    if not new:
        shapes = [v for v in vars(module).values() if isinstance(v, type) and issubclass(v, Glyph) and v is not Glyph]
        return tuple(shapes)
    return new


# =============================================================================
# 值类型
# =============================================================================


_BUILTIN_NUMBERS = (int, float, complex)


def as_builtin(value: object) -> object:
    """把「数值标量」降成内置 ``int`` / ``float`` / ``complex``，非数值原样返回。

    不 import numpy，纯鸭子类型：

    * ``np.int64`` / ``np.float64`` / ``np.complex128`` / ``np.bool_`` / 0 维数组 →
      走它们自己的 ``.item()``；
    * ``int`` / ``float`` / ``complex`` 的子类（``np.float64`` 本身就是 ``float`` 子类、
      ``IntEnum`` 之类）→ 按 ``int()`` / ``float()`` / ``complex()`` 降级；
    * 多元素数组的 ``.item()`` 会抛错 → 说明不是标量，原样返回，交给上层报 TypeError。
    """
    t = type(value)
    if t in _BUILTIN_NUMBERS:
        return value
    if t is bool:
        return int(value)
    item = getattr(value, "item", None)
    if item is not None and callable(item):
        try:
            got = item()
        except Exception:  # noqa: BLE001 - 多元素数组之类：不是标量
            got = None
        if got is not None and got is not value and isinstance(got, (bool, int, float, complex)):
            return as_builtin(got)
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        return float(value)
    if isinstance(value, complex):
        return complex(value)
    return value


def _check_number(value: object) -> int | float | complex:
    value = as_builtin(value)  # numpy 标量 / 数值子类先降成内置
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float, complex)):
        return value
    raise TypeError(f"Value 只容纳 int/float/complex（含 numpy 标量），得到 {type(value).__name__}")


def simplify(value: object) -> int | float | complex:
    """能降则降：complex(imag==0) → float → int(is_integer)。

    .. note:: 解析路径**不**调用它（``"3.0"`` 仍是 float：那一份精度是"3.0"这个串携带的信息，
       降级会把它丢掉）；只有运算与转换路径调用。
    """
    value = _check_number(value)
    if isinstance(value, complex):
        if value.imag != 0:
            return value
        value = value.real  # type: ignore[assignment]
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def coerce_value(value: object, variant: type[Variant]) -> int | float | complex:
    """把值降到给定形式能容纳的最简类型。"""
    return variant.coerce(value)


def _exact(value: object, target: type) -> int | float | complex:
    value = _check_number(value)
    if target is int:
        if isinstance(value, complex):
            if value.imag != 0:
                raise ValueError(f"{value!r} 无法精确表示为 int")
            value = value.real
        if isinstance(value, float):
            if not value.is_integer():
                raise ValueError(f"{value!r} 无法精确表示为 int")
        return int(value)
    if target is float:
        if isinstance(value, complex):
            if value.imag != 0:
                raise ValueError(f"{value!r} 无法精确表示为 float")
            value = value.real
        return float(value)
    if target is complex:
        return complex(value)
    raise TypeError(target)  # pragma: no cover


def _require_int(v: Any, opname: str, side: str = "") -> int:
    """int 专属操作（位运算 / 模幂）的守卫：值不是 int 就抛 TypeError（带上样式，便于定位）。"""
    value = as_builtin(v.value if isinstance(v, Value) else v)
    if type(value) is not int:
        where = f"{side}操作数" if side else "当前值"
        label = f"（{v.style_label()}）" if isinstance(v, Value) else ""
        raise TypeError(f"{opname} 只支持整数：{where}是 {value!r}（{type(value).__name__}）{label}")
    return value


# =============================================================================
# 给插件作者用的工具
# =============================================================================


def infer_width(text: str, evidence: bool = False) -> int:
    """width 推断：只在有补位证据（前导空格/前导零）时才取串长，否则留最小值 0。

    见 :class:`Policy` 的 ``infer_width_without_evidence``。
    """
    return len(text) if (evidence or policy.infer_width_without_evidence) else 0


def string_spec(fmt: FormatSpec) -> str:
    """字符串类渲染的 Python spec：只保留 fill/align/width（以及可选的 s 类型）。"""
    out = []
    if fmt.align is not Align.NONE:
        out.append((fmt.fill or "") + fmt.align.value)
    if fmt.width:
        out.append(str(fmt.width))
    if fmt.type is FormatType.s:
        out.append("s")
    return "".join(out)


def pad_numeric(body: str, sign: str = "", fmt: FormatSpec | None = None, prefix: str = "") -> str:
    """给"自己拼装的数字串"补位（数字默认右对齐）。

    ``zero``（或 ``align=EQUAL``）时把填充插在**符号与前缀之后、主体之前**，
    这样 ``0x01.8p1`` 这类补零形态能被还原。
    """
    fmt = FormatSpec() if fmt is None else fmt
    text = sign + prefix + body
    if fmt.width <= len(text):
        return text
    pad = fmt.width - len(text)
    fill = fmt.fill or " "
    if fmt.zero or fmt.align is Align.EQUAL:
        zero_fill = fmt.fill if (fmt.fill and fmt.zero) else "0"
        return sign + prefix + zero_fill * pad + body
    if fmt.align is Align.LEFT:
        return text + fill * pad
    if fmt.align is Align.CENTER:
        left = pad // 2
        return fill * left + text + fill * (pad - left)
    return fill * pad + text


# =============================================================================
# 核心解析
# =============================================================================


def _glyph_arg(glyph: Any) -> type[Glyph]:
    if isinstance(glyph, type) and issubclass(glyph, Glyph):
        return glyph
    raise TypeError(f"glyph 必须是 Glyph 的子类，得到 {glyph!r}")


def _variant_arg(variant: Any) -> type[Variant]:
    if isinstance(variant, type) and issubclass(variant, Variant) and variant is not Variant:
        return variant
    raise TypeError(f"variant 必须是 Variant 的子类，得到 {variant!r}")


def _scan(
    text: str, glyph: type[Glyph] | None, variant: type[Variant] | None
) -> tuple[list[Parsed], list[tuple[int, type[Variant], NotImplementedError]]]:
    """扫描所有认领该串的形式。

    返回 ``(candidates, pending)``；``pending`` 是"认领了、但解析尚未实现"的形式
    （阶段 1 只有 chinese 占位会走到这里）。严格解析路径会把它升级成异常，
    而 :func:`infer_glyph` / :func:`infer_variant` 这类查询会把它算作候选。
    """
    gs = [glyph] if glyph is not None else list(glyphs())
    cands: list[Parsed] = []
    pending: list[tuple[int, type[Variant], NotImplementedError]] = []
    for g in gs:
        vs = [variant] if variant is not None else list(g.variants)
        if variant is not None and variant.glyph is not g:
            continue
        for v in vs:
            score = v.claim(text)
            if score <= 0:
                continue
            try:
                parsed = v.parse(text)
            except NotImplementedError as exc:
                pending.append((score, v, exc))
                continue
            for p in parsed:
                cands.append(replace(p, score=score))
    return cands, pending


def _collect(text: str, glyph: type[Glyph] | None, variant: type[Variant] | None, *, strict: bool = True) -> list[Parsed]:
    cands, pending = _scan(text, glyph, variant)
    if strict and pending:
        raise pending[0][2]
    return cands


def _pick(cands: Sequence[Parsed]) -> Parsed:
    """选优：认领分 → 字形优先级 → 字形注册顺序 → 形式 priority → 定义顺序。"""

    def key(p: Parsed):
        g = p.variant.glyph
        return (
            p.score,
            g.priority if g is not None else 0,
            -_GLYPH_ORDER.get(g, 0) if g is not None else 0,
            -p.variant.priority,
        )

    return max(cands, key=key)


def _unique_glyph(cands: Sequence[Parsed]) -> bool:
    return len({p.variant.glyph for p in cands}) == 1


def _unique_variant(best: Parsed, fmt: FormatSpec, text: str) -> bool:
    """同字形内是否存在其它形式能把同一个值渲染成同一个字符串。"""
    glyph = best.variant.glyph
    if glyph is None:
        return False
    for other in glyph.variants:
        if other is best.variant:
            continue
        try:
            if text in other.accept_forms(best.value, other.adapt(fmt)):
                return False
        except ValutilError:
            continue
    return True


def infer_glyph(text: str) -> list[type[Glyph]]:
    """认领该字符串的字形候选，按（认领分 → 字形优先级）排序，同一字形只出现一次。

    这是**查询**：即使某个字形（如阶段 1 的 chinese 占位）还不能真正解析，也会被列出。
    """
    cands, pending = _scan(text, None, None)
    scored: list[tuple[int, type[Glyph]]] = [(p.score, p.variant.glyph) for p in cands]
    scored += [(score, v.glyph) for score, v, _ in pending]
    scored = [(s, g) for s, g in scored if g is not None]
    scored.sort(key=lambda t: (t[0], t[1].priority), reverse=True)
    out: list[type[Glyph]] = []
    for _, g in scored:
        if g not in out:
            out.append(g)
    return out


def infer_variant(text: str, *, glyph: type[Glyph] | None = None) -> list[type[Variant]]:
    """认领该字符串的形式候选（限定字形时只在该字形内），按认领分与形式 priority 排序。"""
    if glyph is not None:
        glyph = _glyph_arg(glyph)
    cands, pending = _scan(text, glyph, None)
    scored: list[tuple[int, type[Variant]]] = [(p.score, p.variant) for p in cands]
    scored += [(score, v) for score, v, _ in pending]
    scored.sort(key=lambda t: (t[0], -t[1].priority), reverse=True)
    out: list[type[Variant]] = []
    for _, v in scored:
        if v not in out:
            out.append(v)
    return out


def infer_format(text: str) -> FormatSpec:
    """从"已经是渲染结果"的字符串反推格式（取认领最强候选的推断结果）。"""
    cands = _collect(text, None, None, strict=False)
    if not cands:
        raise ParseError(f"{text!r} 不是任何已知字形的合法写法，无法推断格式")
    return _pick(cands).fmt


def parse(text: str, **kwargs: Any) -> Value:
    """``Value(text, **kwargs)`` 的函数式写法。"""
    return Value(text, **kwargs)


# =============================================================================
# Style / 趋同
# =============================================================================


@dataclass(frozen=True, slots=True)
class Style:
    """一套完整的显示样式（趋同的结果）。"""

    glyph: type[Glyph] | None = None
    glyphsolid: bool = False
    variant: type[Variant] | None = None
    variantsolid: bool = False
    fmt: FormatSpec = FormatSpec()
    intent: Style | None = None
    """「理应是」的样式：仅当这套样式是**借来的**（值装不下本来的样式）时非 None。

    借来的样式：显示用它（能装下值的那个字形 + 它的规范格式），
    但判定趋同用 ``intent``（见 :func:`_decide_style`），label 尾缀 ``?``。
    """

    @property
    def weak(self) -> bool:
        """是否「借来的样式」（等价于 ``intent is not None``）。"""
        return self.intent is not None

    def label(self) -> str:
        if self.glyph is None or self.variant is None:
            return "<无样式>"
        star_g = "*" if (self.glyphsolid and not self.variantsolid) else ""
        star_v = "*" if self.variantsolid else ""
        tail = "?" if self.intent is not None else ""
        return f"{self.glyph.name}{star_g}.{self.variant.name}{star_v}{tail}"


def _decide_style(v: Value) -> Style:
    """判定趋同用的样式：借来的样式拿它的「理应是」去比，显示仍用借来的那个字形。

    ``V("龠")-V("一")`` 这类 unicode 值被浮点运算挤出码点域后，会借 decimal 显示，
    但它的「理应是」仍是 ``unicode.unicode*``；之后再和 ``V("一")``（汉字，未固化）相遇时，
    固化的一方是 unicode → 结果回到码点空间（19968 + 2579），而不是掉进汉字里的 1 + 2579。
    """
    return v.intent if v.intent is not None else Style(v.glyph, v.glyphsolid, v.variant, v.variantsolid, v.fmt)


def _parses(text: str, glyph: type[Glyph]) -> bool:
    """这个显示串能不能被该字形解析（解析不了就意味着要「值保持重渲染」，等于凭空造显示）。"""
    try:
        return bool(_collect(text, glyph, None))
    except (NotImplementedError, ValutilError):  # 占位字形 / 解析器自己炸了：当作不认
        return False


def _common_glyph(a: Value, b: Value) -> type[Glyph] | None:
    """两个操作数的**显示串**都能解析的字形里，优先级最高的那个。

    两个操作数都没固化、字形又不同时，要么把一方硬拆成新显示（重渲染），要么换一套
    「两边都读得懂」的记数法。后者才是本意：``V("A") + V("12")`` 里 ``"A"`` 十进制读不了、
    ``"12"`` unicode 读不了，只有 hexadecimal 两边都读得动（``A``=10、``12``=0x12）。
    """
    ta, tb = str(a), str(b)
    for g in sorted(glyphs(), key=lambda g: (-g.priority, _GLYPH_ORDER.get(g, 0))):
        if _parses(ta, g) and _parses(tb, g):
            return g
    return None


def _unify_glyph_full(a: Value, b: Value) -> tuple[type[Glyph] | None, bool]:
    sa, sb = _decide_style(a), _decide_style(b)
    ga, gb = sa.glyph, sb.glyph
    if ga is None:
        return gb, sb.glyphsolid
    if gb is None:
        return ga, sa.glyphsolid
    if ga is gb:
        return ga, sa.glyphsolid or sb.glyphsolid
    # 异字形：固化者胜（固化意味着不能回退），同状态按优先级，平级取左
    if sa.glyphsolid and not sb.glyphsolid:
        return ga, True
    if sb.glyphsolid and not sa.glyphsolid:
        return gb, True
    # 都没固化：先找「两个显示串都读得懂」的字形，避免把一方硬拆成新显示
    # （固化的一方有发言权，不为它改道；两边都固化时仍按优先级裁决）
    if not (sa.glyphsolid or sb.glyphsolid):
        common = _common_glyph(a, b)
        if common is not None:
            return common, False
    if ga.priority > gb.priority:
        return ga, sa.glyphsolid
    return gb, sb.glyphsolid


def unify_glyph(a: Any, b: Any) -> type[Glyph] | None:
    """字形趋同：返回结果字形类（固化标记见 :func:`converge`）。"""
    return _unify_glyph_full(as_value(a), as_value(b))[0]


def _unify_variant_full(a: Value, b: Value, glyph: type[Glyph] | None) -> tuple[type[Variant] | None, bool]:
    da, db = _decide_style(a), _decide_style(b)
    va = da.variant if (da.variant is not None and da.variant.glyph is glyph) else None
    vb = db.variant if (db.variant is not None and db.variant.glyph is glyph) else None
    sa = da.variantsolid if va is not None else False
    sb = db.variantsolid if vb is not None else False
    if va is None:
        return vb, sb
    if vb is None:
        return va, sa
    if va is vb:
        return va, sa or sb
    if sa and not sb:
        return va, True
    if sb and not sa:
        return vb, True
    # 同固化状态、形式不同：形式在同一字形内没有全局优先级 → 平级取左
    return va, sa


def unify_variant(a: Any, b: Any, glyph: type[Glyph] | None = None) -> type[Variant] | None:
    """形式趋同：返回结果形式类（固化标记见 :func:`converge`）。"""
    va, vb = as_value(a), as_value(b)
    if glyph is None:
        glyph = unify_glyph(va, vb)
    elif not isinstance(glyph, type) or not issubclass(glyph, Glyph):
        raise TypeError(f"glyph 必须是 Glyph 的子类，得到 {glyph!r}")
    return _unify_variant_full(va, vb, glyph)[0]


def converge(a: Any, b: Any) -> Style:
    """纯函数：算出两个操作数应当共同使用的样式（不做任何转换副作用）。

    借来的样式用它的「理应是」参与判定，但算出来的样式本身是**决定**、不是借来的，
    所以结果 ``intent`` 恒为 None。
    """
    va, vb = as_value(a), as_value(b)
    glyph, glyphsolid = _unify_glyph_full(va, vb)
    variant, variantsolid = _unify_variant_full(va, vb, glyph)
    if variantsolid:
        glyphsolid = True
    return Style(glyph, glyphsolid, variant, variantsolid, unify_format(va.fmt, vb.fmt))


def _align_glyph(v: Value, glyph: type[Glyph] | None) -> Value:
    """把一个操作数的字形统一到目标字形。

    * 无样式的 Value（普通数字包出来的）直接返回：它没有显示串，不该被"重新解析"，
      否则 ``V("0x10") + 12`` 会把 12 当成十六进制的 0x12。
    * 弱样式（回退借来的显示）同理：显示串是策略挑的、不是用户写的，所以遇到真样式时
      只交出**值**、退化成无样式，绝不拿显示串去重新解析——否则十进制显示串 ``"3"``
      进了 unicode（码点）字形就会被读成 51，
      ``V("A") + floor(回退结果)`` 会莫名其妙变成 116。
    """
    if v.glyph is None or glyph is None or v.glyph is glyph:
        return v
    if v.weak:
        # 借来的样式：只交值（顺手把「理应是」带下去，判定形式时还要用）
        return Value._make(v.value, None, None, False, False, v.fmt, v.source, v.intent)
    # 趋同对齐不是用户的显式声明 → 不伪造固化（否则会把 "A"→"65" 这种重渲染标成 decimal*）
    return strong_convert(v, glyph, solidify=False)


def _alternate_styles(va: Value, vb: Value, chosen: type[Glyph] | None, fmt: FormatSpec) -> Iterator[Style]:
    """收敛字形不可用时的备选：先另一个输入字形（低优先级/右操作数），再左操作数。"""
    for cand in (vb, va):
        g = cand.glyph
        if g is None or g is chosen:
            continue
        variant = cand.variant if (cand.variant is not None and cand.variant.glyph is g) else g.default_variant
        yield Style(g, cand.glyphsolid, variant, cand.variantsolid, fmt)


def prepare(a: Any, b: Any) -> tuple[Value, Value, Style]:
    """按 :func:`converge` 的结果统一两个操作数（含字形强转/重渲染），返回 (a', b', Style)。

    顺序很关键：**先**统一字形（强转/重渲染可能改变值、并固化形式），
    再在转换后的操作数上算形式与格式的趋同。

    若收敛字形容纳不下某个操作数（例如 ``V("III") * V("0.5")``：罗马字形装不下 0.5），
    按规则先试另一个输入字形，仍不行则抛 RepresentationError。
    """

    def finish(glyph, glyphsolid, a2, b2) -> tuple[Value, Value, Style]:
        variant, variantsolid = _unify_variant_full(a2, b2, glyph)
        if variantsolid:
            glyphsolid = True
        return a2, b2, Style(glyph, glyphsolid, variant, variantsolid, unify_format(a2.fmt, b2.fmt))

    va, vb = as_value(a), as_value(b)
    glyph, glyphsolid = _unify_glyph_full(va, vb)
    try:
        return finish(glyph, glyphsolid, _align_glyph(va, glyph), _align_glyph(vb, glyph))
    except RepresentationError as first:
        for alt in _alternate_styles(va, vb, glyph, unify_format(va.fmt, vb.fmt)):
            try:
                return finish(alt.glyph, alt.glyphsolid, _align_glyph(va, alt.glyph), _align_glyph(vb, alt.glyph))
            except RepresentationError:
                continue
        raise RepresentationError(f"两个输入字形都容纳不下操作数（收敛字形 {glyph.name if glyph else None}）：{first}") from first


# =============================================================================
# 转换
# =============================================================================


def _fmt_for_new_glyph(fmt: FormatSpec, variant: type[Variant] | None) -> FormatSpec:
    """换字形后的格式适配。

    * 丢弃 ``pound``/``type``：它们与旧字形的基数绑定（如十进制的 ``d``、旧串的 0x 前缀），
      改由目标形式的规范格式（:meth:`Variant.canonical_fmt`）决定；
    * 默认再丢弃 ``width``（见 :class:`Policy`）；
    * 其余（fill/align/sign/zero/grouping/precision）是字形无关的排版信息，保留。
    """
    drop = {"pound", "type"} | ({"width"} if policy.drop_width_on_glyph_change else set())
    base = fmt.without(drop)
    return unify_format(base, variant.canonical_fmt()) if variant is not None else base


def direct_convert(v: Any, variant: type[Variant], *, solidify: bool | None = None) -> Value:
    """形式直转：值不变、只换形式（仅限同字形内）。"""
    value = as_value(v)
    variant = _variant_arg(variant)
    if value.glyph is not None and variant.glyph is not value.glyph:
        raise ConversionError(
            f"形式直转只能在同一字形内进行：{value.glyph.name} → {variant.label()}；" f"跨字形请用 strong_convert（字形强转，显示串不变）"
        )
    value_out = variant.coerce(value.value)
    if solidify is None:
        solidify = value.variantsolid
    return Value._make(
        value_out,
        variant.glyph,
        variant,
        True if solidify else value.glyphsolid,
        bool(solidify),
        value.fmt,
        value.source,
    )


def strong_convert(v: Any, glyph: type[Glyph] | Variant, *, variant: type[Variant] | None = None, solidify: bool | None = None) -> Value:
    """字形强转：**显示串不变**，用目标字形重新解析（值可能改变）。

    目标字形不认这个显示串时，回退为「值保持重渲染」（策略开关
    ``policy.strong_fallback_to_render``）。
    """
    value = as_value(v)
    if isinstance(glyph, type) and issubclass(glyph, Variant):
        variant, glyph = glyph, glyph.glyph
    else:
        glyph = _glyph_arg(glyph)
    if variant is not None:
        variant = _variant_arg(variant)
        if variant.glyph is not glyph:
            raise ConversionError(f"{variant.label()} 不属于字形 {glyph.name}")
    text = str(value)
    cands = _collect(text, glyph, variant)
    if cands:
        best = _pick(cands)
        gs = True if solidify is None else bool(solidify)
        vs = _unique_variant(best, best.fmt, text) if gs else False
        return Value._make(best.value, glyph, best.variant, gs, vs, best.fmt, text)
    if not policy.strong_fallback_to_render:
        raise ConversionError(f"{glyph.name} 无法解析显示串 {text!r}（来自 {value.style_label()}），强转失败")
    # 回退：值保持重渲染（值不变，只换显示）
    target_var = variant
    if target_var is None:
        same_name = [x for x in glyph.variants if value.variant is not None and x.name == value.variant.name]
        target_var = same_name[0] if same_name else glyph.default_variant
    assert target_var is not None
    return Value._make(
        target_var.coerce(value.value),
        glyph,
        target_var,
        True if solidify is None else bool(solidify),
        False,
        _fmt_for_new_glyph(value.fmt, target_var),
        value.source,
    )


# =============================================================================
# Value
# =============================================================================


_VIEW_DEGRADE_STEPS: tuple[frozenset[str], ...] = (
    frozenset({"type"}),
    frozenset({"type", "precision"}),
    frozenset({"type", "precision", "grouping_option"}),
    frozenset({"type", "precision", "grouping_option", "zero", "sign"}),
    frozenset({"type", "precision", "grouping_option", "zero", "sign", "fill", "align", "width"}),
)


def _render_view(value: object, variant: type[Variant], fmt: FormatSpec) -> str:
    """显示路径的渲染：丢弃不适用的字段；仍失败就逐级降级（``str()`` 不该因格式问题炸掉）。

    典型场景：``V("-1") ** V("0.5")`` 结果变成 complex，而格式里还留着十进制的 ``d``。
    显式 ``format(v, spec)`` 走 :meth:`Variant.check` + ``render``，不受这里的宽容影响。
    """
    try:
        return variant.render(value, variant.adapt(fmt))
    except FormatNotSupportedError as first:
        for drop in _VIEW_DEGRADE_STEPS:
            try:
                return variant.render(value, variant.adapt(fmt.without(drop)))
            except FormatNotSupportedError:
                continue
        raise first


#: :class:`Value` 的全部字段（同时用作 ``__slots__``）。
#: ``_resolve_text`` / ``_resolve_number`` / ``_resolve_copy`` 按**字段名**返回这些字段，
#: 因此赋值与顺序无关：``__slots__``、元组顺序怎么排都不影响结果。
_VALUE_FIELDS: tuple[str, ...] = (
    "value",
    "glyph",
    "variant",
    "glyphsolid",
    "variantsolid",
    "fmt",
    "source",
    "intent",  # 「理应是」的样式（只有借来的样式才有）：判定趋同用它，显示用借来的字形
)

_VALUE_FIELD_SET = frozenset(_VALUE_FIELDS)


class Value:
    """显示与值分离的数值对象（不可变）。"""

    __slots__ = _VALUE_FIELDS

    def __init__(
        self,
        value: Any,
        *,
        glyph: type[Glyph] | _Sentinel = _UNSET,
        variant: type[Variant] | _Sentinel = _UNSET,
        fmt: str | FormatSpec | _Sentinel = _UNSET,
        glyphsolid: bool | _Sentinel = _UNSET,
        variantsolid: bool | _Sentinel = _UNSET,
        source: str | None | _Sentinel = _UNSET,
    ) -> None:
        g_given, v_given = glyph is not _UNSET, variant is not _UNSET
        if isinstance(value, str):
            res = self._resolve_text(
                value,
                _glyph_arg(glyph) if g_given else None,
                _variant_arg(variant) if v_given else None,
                fmt,
                glyphsolid,
                variantsolid,
                g_given,
                v_given,
            )
        elif isinstance(value, Value):
            res = self._resolve_copy(value, glyph, variant, fmt, glyphsolid, variantsolid, g_given, v_given, source)
        else:
            res = self._resolve_number(value, glyph, variant, fmt, glyphsolid, variantsolid, g_given, v_given)
        if res.keys() != _VALUE_FIELD_SET:
            raise AssertionError(f"解析函数返回的字段与 Value 字段不一致：{sorted(res)}")
        for name, item in res.items():
            object.__setattr__(self, name, item)
        self._check_invariants()

    # ---------------------------------------------------------------- 不可变
    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError(f"Value 不可变：不允许设置 {name!r}（请用 use_glyph/use_variant/with_format 等派生方法）")

    def __delattr__(self, name: str) -> None:
        raise AttributeError(f"Value 不可变：不允许删除 {name!r}")

    # ---------------------------------------------------------------- 构造路径
    @classmethod
    def _resolve_text(cls, text, glyph, variant, fmt, glyphsolid, variantsolid, g_given, v_given):
        if v_given and glyph is not None and variant.glyph is not glyph:
            raise ValueError(f"variant={variant.label()} 与 glyph={glyph.name} 不匹配")
        cands = _collect(text, glyph, variant)
        if not cands:
            scope = glyph.name if glyph is not None else "所有字形"
            raise ParseError(f"{text!r} 无法被 {scope} 解析（字形/形式/格式是否与字符串自洽？）")
        best = _pick(cands)
        out_fmt = FormatSpec.coerce(fmt) if fmt is not _UNSET else best.fmt
        if glyphsolid is not _UNSET:
            gs = bool(glyphsolid)
        elif g_given:
            gs = policy.explicit_glyph_solidifies
        else:
            gs = _unique_glyph(cands)
        if variantsolid is not _UNSET:
            vs = bool(variantsolid)
            if vs and not gs:
                raise ValueError("形式固化意味着字形固化：variantsolid=True 时不能 glyphsolid=False")
        elif v_given:
            vs = policy.explicit_variant_solidifies
        else:
            vs = gs and _unique_variant(best, out_fmt, text)
        return {
            "value": best.value,
            "glyph": best.variant.glyph,
            "variant": best.variant,
            "glyphsolid": gs,
            "variantsolid": vs,
            "fmt": out_fmt,
            "source": text,
            "intent": None,
        }

    @classmethod
    def _resolve_number(cls, value, glyph, variant, fmt, glyphsolid, variantsolid, g_given, v_given):
        value = simplify(_check_number(value))
        if v_given:
            variant = _variant_arg(variant)
            glyph = variant.glyph
            gs_default = policy.explicit_glyph_solidifies
            vs_default = policy.explicit_variant_solidifies
        elif g_given:
            glyph = _glyph_arg(glyph)
            variant = glyph.default_variant
            gs_default, vs_default = policy.explicit_glyph_solidifies, False
        else:
            glyph = variant = None
            gs_default = vs_default = False
        value = variant.coerce(value) if variant is not None else value
        # 没给格式时用该形式的规范格式（十六进制 → 带 0x 前缀），而不是空白格式
        out_fmt = FormatSpec.coerce(fmt) if fmt is not _UNSET else (variant.canonical_fmt() if variant is not None else FormatSpec())
        gs = gs_default if glyphsolid is _UNSET else bool(glyphsolid)
        vs = vs_default if variantsolid is _UNSET else bool(variantsolid)
        if vs and not gs:
            raise ValueError("形式固化意味着字形固化：variantsolid=True 时不能 glyphsolid=False")
        if variant is None:
            gs = vs = False
        return {
            "value": value,
            "glyph": glyph,
            "variant": variant,
            "glyphsolid": gs,
            "variantsolid": vs,
            "fmt": out_fmt,
            "source": None,
            "intent": None,
        }

    @classmethod
    def _resolve_copy(cls, src, glyph, variant, fmt, glyphsolid, variantsolid, g_given, v_given, source):
        declared_g = declared_v = False
        if v_given:
            variant = _variant_arg(variant)
            declared_v = variant is not src.variant
            declared_g = declared_g or variant.glyph is not src.glyph
            glyph = variant.glyph
        elif g_given:
            glyph = _glyph_arg(glyph)
            declared_g = glyph is not src.glyph
            same = [v for v in glyph.variants if src.variant is not None and v.name == src.variant.name]
            variant = same[0] if same else glyph.default_variant
        else:
            glyph, variant = src.glyph, src.variant
        value = variant.coerce(src.value) if variant is not None else src.value
        if fmt is not _UNSET:
            out_fmt = FormatSpec.coerce(fmt)
        elif declared_g:
            out_fmt = _fmt_for_new_glyph(src.fmt, variant)
        else:
            out_fmt = src.fmt
        gs, vs = src.glyphsolid, src.variantsolid
        if declared_g and policy.explicit_glyph_solidifies:
            gs = True
        if declared_v and policy.explicit_variant_solidifies:
            gs = vs = True
        if glyphsolid is not _UNSET:
            gs = bool(glyphsolid)
        if variantsolid is not _UNSET:
            vs = bool(variantsolid)
        if vs and not gs:
            raise ValueError("形式固化意味着字形固化：variantsolid=True 时不能 glyphsolid=False")
        if variant is None:
            gs = vs = False
        src_source = source if source is not _UNSET else src.source
        return {
            "value": value,
            "glyph": glyph,
            "variant": variant,
            "glyphsolid": gs,
            "variantsolid": vs,
            "fmt": out_fmt,
            "source": src_source,
            # 显式指定字形/形式 = 用户自己的选择，不算借来的
            "intent": None if (g_given or v_given) else src.intent,
        }

    @classmethod
    def _make(cls, value, glyph, variant, glyphsolid, variantsolid, fmt, source, intent: Style | None = None) -> Value:
        self = object.__new__(cls)
        object.__setattr__(self, "value", value)
        object.__setattr__(self, "glyph", glyph)
        object.__setattr__(self, "variant", variant)
        object.__setattr__(self, "glyphsolid", bool(glyphsolid))
        object.__setattr__(self, "variantsolid", bool(variantsolid))
        object.__setattr__(self, "intent", intent)
        object.__setattr__(self, "fmt", fmt if isinstance(fmt, FormatSpec) else FormatSpec.coerce(fmt))
        object.__setattr__(self, "source", source)
        self._check_invariants()
        return self

    def _check_invariants(self) -> None:
        if self.variantsolid and not self.glyphsolid:
            raise AssertionError("不变量破坏：variantsolid 必须蕴含 glyphsolid")
        if self.intent is not None:
            if self.glyphsolid or self.variantsolid:
                raise AssertionError("不变量破坏：借来的样式不能固化")
            if self.intent.intent is not None or self.intent.glyph is None:
                raise AssertionError("不变量破坏：「理应是」必须是一个具体的、非借来的样式")
        if self.variant is not None:
            if self.glyph is None or self.variant.glyph is not self.glyph:
                raise AssertionError("不变量破坏：variant.glyph 必须与 glyph 一致")
            if not self.variant.accepts(self.value):
                raise AssertionError(f"不变量破坏：{self.variant.label()} 容纳不下 {self.value!r}")

    # ---------------------------------------------------------------- 显示
    def __str__(self) -> str:
        if self.variant is None:
            return str(self.value)
        return _render_view(self.value, self.variant, self.fmt)

    def __format__(self, spec: str) -> str:
        if spec == "":
            return str(self)
        if self.variant is None:
            raise FormatNotSupportedError("无样式的 Value 不支持格式化")
        fmt = FormatSpec.parse(spec)
        if policy.strict_explicit_format:
            self.variant.check(fmt)
        return self.variant.render(self.value, fmt)

    def __repr__(self) -> str:
        if self.variant is None:
            return repr(self.value)
        return f"{self} ({self.value!r}, {self.style_label()})"

    @property
    def weak(self) -> bool:
        """是否「借来的样式」：值装不下本来的样式，只能借这套显示（``intent`` 记着本来的）。"""
        return self.intent is not None

    def style_label(self) -> str:
        return Style(self.glyph, self.glyphsolid, self.variant, self.variantsolid, self.fmt, self.intent).label()

    def info(self) -> str:
        """诊断用：把 repr 里故意不显示的字段全部摊开。"""
        return "\n".join(
            [
                f"显示      : {self}",
                f"样式      : {self.style_label()}",
                f"值        : {self.value!r} ({type(self.value).__name__})",
                f"字形      : {self.glyph.name if self.glyph else None} (solid={self.glyphsolid})",
                f"形式      : {self.variant.label() if self.variant else None} (solid={self.variantsolid})",
                f"格式      : {self.fmt!r}",
                f"格式(可用): {self.variant.adapt(self.fmt)!r}" if self.variant else "格式(可用): -",
                f"借来样式  : {'是（理应是 ' + self.intent.label() + '）' if self.intent is not None else '否'}",
                f"来源串    : {self.source!r}",
            ]
        )

    # ---------------------------------------------------------------- 派生
    def use_glyph(self, glyph: type[Glyph]) -> Value:
        """值保持地换字形（重渲染），并固化字形。"""
        glyph = _glyph_arg(glyph)
        same = [v for v in glyph.variants if self.variant is not None and v.name == self.variant.name]
        variant = same[0] if same else glyph.default_variant
        assert variant is not None
        fmt = self.fmt if glyph is self.glyph else _fmt_for_new_glyph(self.fmt, variant)
        return Value._make(
            variant.coerce(self.value),
            glyph,
            variant,
            True,
            self.variantsolid and variant is self.variant,
            fmt,
            None,
        )

    def use_variant(self, variant: type[Variant]) -> Value:
        """形式直转（值不变）+ 固化形式（并因不变量连带固化字形）。"""
        variant = _variant_arg(variant)
        if self.glyph is not None and variant.glyph is not self.glyph:
            raise ConversionError(f"换形式只能在同一字形内：{self.glyph.name} → {variant.label()}")
        return Value._make(variant.coerce(self.value), variant.glyph, variant, True, True, self.fmt, None)

    def with_format(self, fmt: str | FormatSpec) -> Value:
        """替换格式（不影响固化标记，也不改变"是不是回退样式"）。"""
        return Value._make(
            self.value,
            self.glyph,
            self.variant,
            self.glyphsolid,
            self.variantsolid,
            FormatSpec.coerce(fmt),
            self.source,
            self.intent,
        )

    def strong_convert(self, glyph: type[Glyph | Variant]) -> Value:
        return strong_convert(self, glyph)

    def direct_convert(self, variant: type[Variant]) -> Value:
        return direct_convert(self, variant)

    def to_int(self) -> Value:
        return self._retarget(_exact(self.value, int))

    def to_float(self) -> Value:
        return self._retarget(_exact(self.value, float))

    def to_complex(self) -> Value:
        return self._retarget(_exact(self.value, complex))

    def _retarget(self, value) -> Value:
        if self.variant is not None:
            value = self.variant.coerce(value)
        return Value._make(value, self.glyph, self.variant, self.glyphsolid, self.variantsolid, self.fmt, self.source, self.intent)

    # ---------------------------------------------------------------- 值语义
    def __bool__(self) -> bool:
        return bool(self.value)

    def __int__(self) -> int:
        return int(self.value)

    def __float__(self) -> float:
        return float(self.value)

    def __complex__(self) -> complex:
        return complex(self.value)

    def __index__(self) -> int:
        # 协议要求非整数抛 TypeError（float/complex 不是合法下标）；要让值落成 int 用 to_int()
        return _require_int(self, "__index__")

    def __hash__(self) -> int:
        return hash(self.value)

    def _cmp_value(self, other: Any) -> Any:
        if isinstance(other, Value):
            return other.value
        other = as_builtin(other)  # numpy 标量也能比
        if isinstance(other, bool):
            return int(other)
        if isinstance(other, (int, float, complex)):
            return other
        return NotImplemented

    def __eq__(self, other: object) -> bool:
        ov = self._cmp_value(other)
        if ov is NotImplemented:
            return NotImplemented
        return self.value == ov

    def __ne__(self, other: object) -> bool:
        result = self.__eq__(other)
        return result if result is NotImplemented else not result

    def __lt__(self, other: Any) -> bool:
        ov = self._cmp_value(other)
        if ov is NotImplemented:
            return NotImplemented
        return self.value < ov

    def __le__(self, other: Any) -> bool:
        ov = self._cmp_value(other)
        if ov is NotImplemented:
            return NotImplemented
        return self.value <= ov

    def __gt__(self, other: Any) -> bool:
        ov = self._cmp_value(other)
        if ov is NotImplemented:
            return NotImplemented
        return self.value > ov

    def __ge__(self, other: Any) -> bool:
        ov = self._cmp_value(other)
        if ov is NotImplemented:
            return NotImplemented
        return self.value >= ov

    # ---------------------------------------------------------------- 算术
    def _bin(self, other: Any, fn, opname: str, *, reflected: bool = False) -> Value:
        if isinstance(other, bool):
            other = int(other)
        other = as_builtin(other)  # numpy 标量也能混算
        if not isinstance(other, (Value, int, float, complex)):
            return NotImplemented
        a, b = (other, self) if reflected else (self, other)  # 这里已经把顺序摆成 (左, 右)
        a2, b2, style = prepare(a, b)
        value = simplify(fn(a2.value, b2.value))
        return _build_result(value, style, (a2, b2), opname, a, b)

    def _un(self, fn, opname: str) -> Value:
        style = Style(self.glyph, self.glyphsolid, self.variant, self.variantsolid, self.fmt, self.intent)
        value = simplify(fn(self.value))
        return _build_result(value, style, (self,), opname, self, None)

    def _bin_pair(self, other: Any, fn, opname: str, *, reflected: bool = False):
        """返回一对 Value 的运算（用于 divmod）。"""
        if isinstance(other, bool):
            other = int(other)
        other = as_builtin(other)  # numpy 标量也能混算
        if not isinstance(other, (Value, int, float, complex)):
            return NotImplemented
        a, b = (other, self) if reflected else (self, other)  # 这里已经把顺序摆成 (左, 右)
        a2, b2, style = prepare(a, b)
        return tuple(_build_result(simplify(r), style, (a2, b2), opname, a, b) for r in fn(a2.value, b2.value))

    def __add__(self, other):
        return self._bin(other, operator.add, "+")

    def __radd__(self, other):
        return self._bin(other, operator.add, "+", reflected=True)

    def __sub__(self, other):
        return self._bin(other, operator.sub, "-")

    def __rsub__(self, other):
        return self._bin(other, operator.sub, "-", reflected=True)

    def __mul__(self, other):
        return self._bin(other, operator.mul, "*")

    def __rmul__(self, other):
        return self._bin(other, operator.mul, "*", reflected=True)

    def __truediv__(self, other):
        return self._bin(other, operator.truediv, "/")

    def __rtruediv__(self, other):
        return self._bin(other, operator.truediv, "/", reflected=True)

    def __floordiv__(self, other):
        return self._bin(other, operator.floordiv, "//")

    def __rfloordiv__(self, other):
        return self._bin(other, operator.floordiv, "//", reflected=True)

    def __mod__(self, other):
        return self._bin(other, operator.mod, "%")

    def __rmod__(self, other):
        return self._bin(other, operator.mod, "%", reflected=True)

    def __pow__(self, other, modulo=None):
        if modulo is None:
            return self._bin(other, operator.pow, "**")
        return self._mod_pow(other, modulo, reflected=False)

    def __rpow__(self, other, modulo=None):
        if modulo is None:
            return self._bin(other, operator.pow, "**", reflected=True)
        return self._mod_pow(other, modulo, reflected=True)

    def _mod_pow(self, other: Any, modulo: Any, *, reflected: bool):
        """三参数 ``pow(v, e, m)``：模幂，int 专属。"""
        if isinstance(other, bool):
            other = int(other)
        other = as_builtin(other)  # numpy 标量也能混算
        if not isinstance(other, (Value, int, float, complex)):
            return NotImplemented
        modulo = as_builtin(modulo)  # numpy 标量也能当模
        if not isinstance(modulo, (Value, int, float, complex)):
            raise TypeError(f"pow 的模参数必须是整数：得到 {modulo!r}（{type(modulo).__name__}）")
        left, right = (other, self) if reflected else (self, other)
        _require_int(left, "pow", "左")
        _require_int(right, "pow", "右")
        m = _require_int(modulo, "pow", "模")
        a2, b2, style = prepare(left, right)
        value = simplify(pow(a2.value, b2.value, m))
        return _build_result(value, style, (a2, b2), "pow", left, right)

    def __divmod__(self, other):
        return self._bin_pair(other, divmod, "divmod")

    def __rdivmod__(self, other):
        return self._bin_pair(other, divmod, "divmod", reflected=True)

    def __neg__(self):
        return self._un(operator.neg, "-")

    def __pos__(self):
        return self._un(operator.pos, "+")

    def __abs__(self):
        return self._un(operator.abs, "abs")

    def __round__(self, ndigits: int | None = None):
        if ndigits is None:
            return self._un(round, "round")
        return self._un(lambda v: round(v, ndigits), "round")

    # 取整：``round`` / ``math.floor`` / ``math.ceil`` / ``math.trunc`` 的返回值
    # **不**受内置类型约束（与 ``__int__`` / ``__index__`` 不同），因此可以把样式一路带下去；
    # 想让值落成内置 ``int`` 时再用 ``int()`` / :meth:`to_int`。
    def __floor__(self) -> Value:
        """``math.floor(v)``：向下取整，结果仍是同样式的 :class:`Value`。"""
        return self._un(math.floor, "floor")

    def __ceil__(self) -> Value:
        """``math.ceil(v)``：向上取整，结果仍是同样式的 :class:`Value`。"""
        return self._un(math.ceil, "ceil")

    def __trunc__(self) -> Value:
        """``math.trunc(v)``：向零取整，结果仍是同样式的 :class:`Value`。"""
        return self._un(math.trunc, "trunc")

    # ---------------------------------------------------------------- 位运算
    # 位运算是 **int 专属**：float / complex 一律 TypeError（与内置语义一致，
    # 只是错误信息会带上字形/形式，方便定位是哪个值不配合）。
    def _bit(self, other: Any, fn, opname: str, *, reflected: bool = False):
        if isinstance(other, bool):
            other = int(other)
        other = as_builtin(other)  # numpy 标量也能混算
        if not isinstance(other, (Value, int, float, complex)):
            return NotImplemented  # 非数值：交给 Python 抛原生 TypeError
        left, right = (other, self) if reflected else (self, other)
        _require_int(left, opname, "左")
        _require_int(right, opname, "右")
        a2, b2, style = prepare(left, right)
        value = simplify(fn(a2.value, b2.value))
        return _build_result(value, style, (a2, b2), opname, left, right)

    def __and__(self, other):
        return self._bit(other, operator.and_, "&")

    def __rand__(self, other):
        return self._bit(other, operator.and_, "&", reflected=True)

    def __or__(self, other):
        return self._bit(other, operator.or_, "|")

    def __ror__(self, other):
        return self._bit(other, operator.or_, "|", reflected=True)

    def __xor__(self, other):
        return self._bit(other, operator.xor, "^")

    def __rxor__(self, other):
        return self._bit(other, operator.xor, "^", reflected=True)

    def __lshift__(self, other):
        return self._bit(other, operator.lshift, "<<")

    def __rlshift__(self, other):
        return self._bit(other, operator.lshift, "<<", reflected=True)

    def __rshift__(self, other):
        return self._bit(other, operator.rshift, ">>")

    def __rrshift__(self, other):
        return self._bit(other, operator.rshift, ">>", reflected=True)

    def __invert__(self):
        _require_int(self, "~")
        return self._un(operator.invert, "~")


def _fallback_glyphs() -> list[type[Glyph]]:
    """回退候选顺序：``policy.fallback_glyph_order`` 打头，其余按字形优先级垫底。"""
    rank = {name: i for i, name in enumerate(policy.fallback_glyph_order)}
    return sorted(glyphs(), key=lambda g: (rank.get(g.name, len(rank)), -g.priority, _GLYPH_ORDER.get(g, 0)))


def _global_fallback_style(value: object, style: Style) -> Style | None:
    """两个输入字形都装不下时，找一个能容纳该值的形式；结果一律是**弱样式**。

    候选顺序走**回退专用**的链（:attr:`policy.fallback_glyph_order`，默认 ``decimal`` 打头），
    不复用趋同用的 ``Glyph.priority``：装不下时用户并没有在挑书写系统，不该让"汉字 400 分"
    这种为**冲突裁决**设计的排序替他做决定。``V("-") - V(">")`` → ``-17``、``V("III") - V("V")``
    → ``-2`` 都落在十进制；想换默认值改 ``policy.fallback_glyph_order`` 即可。

    借来的这套样式**不固化**，并把「理应是」的那个样式记进 ``intent``：
    之后参与运算时，判定趋同用 ``intent``（见 :func:`_decide_style`），
    显示仍用这里选出来的字形（它才装得下这个值）。
    """
    for g in _fallback_glyphs():
        for cand in g.variants:
            if not cand.implemented:
                continue  # 占位字形（如阶段 1 的 chinese）不参与回退
            if cand.accepts(simplify(value)):
                variant = g.default_variant if cand is g.default_variant else cand
                intent = style.intent if style.intent is not None else Style(style.glyph, style.glyphsolid, style.variant, style.variantsolid, style.fmt)
                return Style(g, False, variant, False, _fmt_for_new_glyph(style.fmt, cand), intent)
    return None


def _build_result(value, style: Style, operands, opname: str, a: Any, b: Any) -> Value:
    """用趋同样式构造运算结果；容纳不下时按「另一输入字形 → 全局优先级 → 抛错」回退。"""
    try:
        return _make_with_style(value, style)
    except RepresentationError as first:
        # ① 先试另一个输入字形（低优先级 / 右操作数）；借来的字形不算数
        for cand in reversed(operands):
            g = cand.glyph
            if g is None or g is style.glyph or cand.weak:
                continue
            alt_variant = cand.variant if (cand.variant is not None and cand.variant.glyph is g) else g.default_variant
            alt = Style(g, cand.glyphsolid, alt_variant, cand.variantsolid, style.fmt)
            try:
                return _make_with_style(value, alt)
            except RepresentationError:
                continue
        # ② 再按回退专用链回落（已裁定"需要有"；可用 policy.global_fallback 关掉）
        if policy.global_fallback:
            fb = _global_fallback_style(value, style)
            if fb is not None:
                try:
                    return _make_with_style(value, fb)
                except RepresentationError:
                    pass
        raise RepresentationError(f"{style.label()} 容纳不下 {value!r}（{opname} 的结果）；" f"已尝试另一个输入字形与全局回退") from first


def _make_with_style(value, style: Style) -> Value:
    """按样式构造结果：目标形式容纳不下该值时抛 RepresentationError（回退逻辑的触发点）。"""
    if style.variant is not None:
        value = style.variant.coerce(value)
    return Value._make(value, style.glyph, style.variant, style.glyphsolid, style.variantsolid, style.fmt, None, style.intent)


def as_value(x: Any) -> Value:
    """把普通数字（含 numpy 标量）包成"无样式"Value；Value 原样返回。"""
    if isinstance(x, Value):
        return x
    x = as_builtin(x)
    if isinstance(x, (int, float, complex)):
        return Value._make(simplify(x), None, None, False, False, FormatSpec(), None)
    raise TypeError(f"不能把 {type(x).__name__} 当作 Value 使用")


__all__ = [
    "__version__",
    # 策略
    "Policy",
    "policy",
    # 异常
    "ValutilError",
    "ParseError",
    "ConversionError",
    "RepresentationError",
    "FormatNotSupportedError",
    # 格式
    "Align",
    "Sign",
    "GroupingOption",
    "FormatType",
    "FormatSpec",
    "infer_format",
    "unify_format",
    # 插件协议
    "Glyph",
    "Variant",
    "Parsed",
    "glyphs",
    "glyph_by_name",
    "register_glyph",
    "mount",
    # 插件工具（字形作者可用）
    "infer_width",
    "string_spec",
    "pad_numeric",
    # Value
    "Value",
    "as_value",
    # 解析
    "parse",
    "infer_glyph",
    "infer_variant",
    # 趋同
    "Style",
    "converge",
    "prepare",
    "unify_glyph",
    "unify_variant",
    # 转换
    "direct_convert",
    "strong_convert",
    # 值类型
    "simplify",
    "coerce_value",
    "as_builtin",
]
