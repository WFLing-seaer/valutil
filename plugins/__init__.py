"""valutil.plugins —— 挂载的字形插件目录。

这个文件夹整体就是一个"插件集合"：每个模块实现一个字形（书写系统），模块里的逻辑只服务于该字形，
核心模块 ``valutil`` 不内嵌任何具体字形。核心在文件底部 ``import valutil.plugins`` 完成挂载，
因此 ``from valutil.core import *`` 依然能拿到全部字形。

挂载约定（即插即用）
--------------------

* 字形 =  ``Glyph`` 的子类；形式 = 字形类体内 ``Variant`` 的子类。**定义即注册**，无需声明。
* 插件模块只依赖核心的公开名字：``from valutil.core import Glyph, Variant, FormatSpec, Parsed, ...``。
* 第三方插件包同样可以 ``valutil.mount("your_pkg.your_glyphs")`` 挂载。

当前挂载的字形
--------------

===============  ==============================================  ==================
模块              字形                                            状态
===============  ==============================================  =================================
``decimal``      ``decimal.decimal``                             完整（含 complex）
``hexadecimal``  ``hexadecimal.upper`` / ``.lower``              完整（含 C99 十六进制浮点）
``unicode``      ``unicode.unicode``                             完整
``roman``        ``roman.ascii`` / ``roman.unicode``             完整（基于 rn2an）
``chinese``      ``chinese.lower`` / ``.direct`` / ``.upper``    完整（基于 cn2an，含零补位）
===============  ==============================================  =================================
"""

from __future__ import annotations

from ..core import Glyph  # noqa: F401  （供插件模块与使用者参考的入口）

from .decimal import decimal
from .hexadecimal import hexadecimal
from .unicode import unicode
from .roman import roman
from .chinese import chinese

__all__ = ["decimal", "hexadecimal", "unicode", "roman", "chinese", "glyph_classes"]


def glyph_classes() -> tuple[type[Glyph], ...]:
    """本包导出的字形类（按挂载顺序）。"""
    return (decimal, hexadecimal, unicode, roman, chinese)
