"""`python -m valutil` 的冒烟演示。"""

from __future__ import annotations

import sys

from valutil import *  # noqa: F401,F403  （演示脚本，直接把全部名字拿进来）
from valutil import Value


def _smoke() -> None:
    try:  # Windows 控制台默认 GBK，装不下罗马数字专用字符
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    V = Value
    print("== 解析/显示 ==")
    for text in ["1", "123", "3.14", "007", "1,000", "1+2j", "0x123", "0xABC", "0X41", "0Xabc",
                 "0x1.8p1", "0x1.23p4", "7b", "A", "喵", "CXXIII", "ⅬⅩⅤ", "Ⅻ", "xii", "N",
                 "一", "六十五", "一二三", "陆拾伍", "一万零三", "三点一四", "负六十五", "一兆"]:
        try:
            print(f"  V({text!r:12}) = {V(text)!r}")
        except Exception as exc:  # noqa: BLE001 - 冒烟演示
            print(f"  V({text!r:12}) ! {type(exc).__name__}: {exc}")
    print("== 固化 ==")
    print(f"  V('A')                        -> {V('A')!r}")
    print(f"  V('A', glyph=hexadecimal)     -> {V('A', glyph=hexadecimal)!r}")
    print(f"  V('A', glyph=hexadecimal, glyphsolid=False) -> "
          f"{V('A', glyph=hexadecimal, glyphsolid=False)!r}")
    print(f"  V('0x123')(explicit)          -> "
          f"{V('0x123', glyphsolid=True, variant=hexadecimal.lower, variantsolid=False)!r}")
    print("== 推断 ==")
    print(f"  infer_glyph('A')  = {infer_glyph('A')}")
    print(f"  infer_format('3.14') = {infer_format('3.14')}")
    print(f"  infer_format('0x1.23p4') = {infer_format('0x1.23p4')}")
    print("== 趋同 ==")
    print(f"  unify_glyph(V('喵'), V('1')) = {unify_glyph(V('喵'), V('1'))}")
    print(f"  unify_variant(lower-nonsolid, V('0xABC')) = "
          f"{unify_variant(V('0x123', glyphsolid=True, variant=hexadecimal.lower, variantsolid=False), V('0xABC'))}")
    print(f"  V('0x123') + V('A') = {V('0x123') + V('A')!r}")
    print("== 转换 ==")
    print(f"  V('123').use_glyph(roman)              -> {V('123').use_glyph(roman)!r}")
    print(f"  _.use_variant(roman.unicode)           -> {V('123').use_glyph(roman).use_variant(roman.unicode)!r}")
    print(f"  strong_convert(V('A'), hexadecimal)    -> {strong_convert(V('A'), hexadecimal)!r}")
    print("== 运算 ==")
    print(f"  V('1') + V('1')      = {V('1') + V('1')!r}")
    print(f"  V('1') + 1           = {V('1') + 1!r}")
    print(f"  V('III') * V('0.5')  = {V('III') * V('0.5')!r}")
    print(f"  V('III') - V('V')    = {V('III') - V('V')!r}   （全局回退：汉字优先级最高）")
    print(f"  0x1.8p1 相加         = {V('0x1.8p1') + V('0x1.8p1')!r}")
    print("== 格式 ==")
    print(f"  format(V('123').use_glyph(roman), '') = {format(V('123').use_glyph(roman), '')!r}")
    try:
        format(V('123').use_glyph(roman), '03d')
    except Exception as exc:  # noqa: BLE001
        print(f"  format(roman, '03d') ! {type(exc).__name__}: {exc}")
    print("== 汉字字形 ==")
    print(f"  V('一') + V('二')      = {V('一') + V('二')!r}")
    print(f"  V('六十五') + V('0x123') = {V('六十五') + V('0x123')!r}")
    print(f"  V('一二三').use_variant(chinese.lower) = {V('一二三').use_variant(chinese.lower)!r}")
    print(f"  V('陆拾伍')            = {V('陆拾伍')!r}")
    print(f"  format(V('六五'), '03') = {format(V('六五'), '03')!r} | '04' = {format(V('六五'), '04')!r}")
    print(f"  V(3.14, glyph=chinese) = {V(3.14, glyph=chinese)!r}")
    print(f"  V('四十二') + V('1+0j') = {V('四十二') + V('1+0j')!r}")
    print(f"  V('四十二') + V('1+2j') = {V('四十二') + V('1+2j')!r}   （汉字装不下 complex → 回退）")


if __name__ == "__main__":
    _smoke()
