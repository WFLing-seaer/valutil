"""valutil —— 显示与值分离的数值对象。

一个 :class:`Value` 是「数值 + 显示样式 + 固化标记」：

* **字形 glyph**：书写系统（``decimal`` / ``hexadecimal`` / ``unicode`` / ``roman`` / ``chinese``）
* **形式 variant**：同一字形内的表现（``hexadecimal.upper`` / ``chinese.direct`` …）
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

包结构
------

* ``valutil.core`` —— 核心：格式 / 插件协议 / 解析 / 显示 / 值类型 / 转换 / 趋同 / 算术，
  以及给插件作者用的工具（``infer_width`` / ``string_spec`` / ``pad_numeric``）。
* ``valutil.plugins`` —— **挂载的字形插件目录**，一个字形一个模块；
  字形专用逻辑（含中文相关）都在那里，核心不内嵌任何具体字形。
* 第三方字形包用 ``valutil.mount("your_pkg.your_glyphs")`` 挂载。

用法速查见 ``USAGE.md``；设计、规则表与待确认项见 ``DESIGN.md``。
"""

from __future__ import annotations

from .core import *
from .core import __all__ as _core_all
from .plugins import chinese, decimal, hexadecimal, roman, unicode

#: 已挂载的字形插件包（``valutil.core.mount()`` 可追加）
glyph_packages: tuple[str, ...] = ("valutil.plugins",)

__all__ = [
    *_core_all,
    "decimal",
    "hexadecimal",
    "unicode",
    "roman",
    "chinese",
    "glyph_packages",
]
