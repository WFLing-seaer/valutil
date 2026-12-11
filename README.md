声明：所有代码均为AIGC ft. DS V4F，本人不保证对所有AIGC内容进行了充分审阅，也不保证其可用性。

所有关键设计由本人人工完成。

本README亦为AIGC。

# valutil 使用文档

`valutil` 提供**显示与值分离的数值对象** `Value`：同一个数值可以有不同的写法（字形）、
同一字形内又有不同的表现（形式）与排版（格式），三者互不干扰，且**能互相转换**。

```python
>>> from valutil import *
>>> V = Value
>>> V("123")
123 (123, decimal.decimal)
>>> V("123").use_glyph(roman)
CXXIII (123, roman*.ascii)
>>> V("一二三").use_variant(chinese.lower)
一百二十三 (123, chinese.lower*)
>>> V("0x123") + V("A")          # 十六进制 291 + 十六进制的 A(=10)
0x12d (301, hexadecimal.lower*)
>>> format(V(0.5, glyph=chinese), "%")
百分之五十
>>> format(V(65).use_glyph(chinese), "04")          # 汉字零补位
零六十五
```

安装与依赖：

```bash
pip install -e .          # 开发安装（依赖 cn2an / rn2an）
python -m pytest tests -q # 跑测试
python -m valutil         # 跑冒烟演示
```

---

## 1. 三个概念

| 概念 | 含义 | 例子（值 65） |
|---|---|---|
| **字形** glyph | 书写系统 | `decimal`、`hexadecimal`、`unicode`、`roman`、`chinese` |
| **形式** variant | 同一字形内的表现 | `chinese.lower`(六十五) / `.direct`(六五) / `.upper`(陆拾伍) |
| **格式** fmt | 同一形式内的排版、取值方式 | `:03` → 零六五、`:04` → 零零六五 |

每个概念都有**固化**（solidity）标记：当这个字符串不可能被同维度的其它选择解释时，该维度就固化。

```python
>>> V("A")                      # 'A' 既可能是 unicode(65) 也可能是十六进制(10) → 字形不固化
A (65, unicode.unicode)
>>> V("A", glyph=hexadecimal)   # 显式指定字形 = 明确声明唯一解析方式 → 字形固化
A (10, hexadecimal.upper*)
>>> V("A", glyph=hexadecimal, glyphsolid=False)   # 手动撤销固化
A (10, hexadecimal.upper)
```

`repr` 的形态是 `显示串 (值, 字形.形式)`，星号表示固化：`hexadecimal*.lower` 是"字形固化、形式不固化"，
`hexadecimal.upper*` 是"字形与形式都固化"（形式固化一定蕴含字形固化，所以只写一个星号）。
尾部带 `?` 的是**借来的样式**（值装不下本来的样式，只好像普通数字那样借一套显示，
`v.intent` 里记着本来的那套，见 §5）：`decimal.decimal?`。
想看完整信息用 `v.info()`。

---

## 2. 创建 Value

```python
V("123")  # 从字符串解析，自动推断字形/形式/格式
V(123)  # 从数字构造（无字形：纯数字，不参与趋同）
V(123, glyph=hexadecimal)  # 显式字形（字形固化；形式用该字形的默认形式）
V(65, glyph=chinese, variant=chinese.direct)  # 显式形式（形式固化）
V("3.14", fmt=".1f")  # 显式格式（字符串 spec 或 FormatSpec 对象）
V("0x123", glyphsolid=True, variant=hexadecimal.lower, variantsolid=False)
```

几个要点：

* 从字符串创建时会**保留原始串**（`v.source`），供形式趋同与诊断使用。
* 从数字构造时"**能降则降**"：`V(3.0)` 是 int 3、`V(complex(1, 0))` 是 int 1；
  但**解析**忠实于字面量：`V("3.0")` 仍是 float（那份精度是 `"3.0"` 这个串携带的信息）。
* 显式给出的字形/形式默认**固化**；想撤销用 `glyphsolid=False` / `variantsolid=False`。
* **numpy 标量直接用**：`np.int64` / `np.float64` / `np.complex128` / `np.bool_` / 0 维数组
  都会自动降成内置 `int` / `float` / `complex`（`as_builtin`，鸭子类型 `.item()`，不 import numpy）。
  凡是吃数字的地方都吃它们：构造、混算、比较、位运算、`pow(v, e, m)`、下标、取整、`to_int()`…

---

## 3. 显示

```python
>>> v = V("0x123")
>>> str(v)          # 按 Value 自己的样式显示
'0x123'
>>> repr(v)
'0x123 (291, hexadecimal.lower*)'
>>> format(v, "#08X")  # 显式格式：严格检查，不支持的字段会报错
'0X000123'
>>> v.info()        # 诊断：把 repr 省略的字段全部摊开
显示      : 0x123
样式      : hexadecimal.lower*
值        : 291 (int)
...
```

* `str(v)` / f-string 直接用 `v`：**视图路径**，会静默丢弃当前形式不支持的格式字段。
* `format(v, spec)`：**显式路径**，不支持的字段/类型码会抛 `FormatNotSupportedError`。

---

## 4. 格式（FormatSpec）

内部不用字符串，而是 `FormatSpec` dataclass；`FormatSpec.parse(spec)` 与 `py_spec()` 负责和
Python format spec 双向转换。**没有整体固化维度**：每个字段各自用"哨兵/最小值"表示未固化。

| 字段 | 未固化值 | 合并（趋同）规则 |
|---|---|---|
| `fill` | `""` | 一方空取另一方，否则取左 |
| `align` | `NONE` | 一方 NONE 取另一方，否则取左 |
| `sign` | `NONE` | 同上 |
| `pound` | `False` | 取大（十六进制 = 带 0x 前缀；小数/汉字无关） |
| `zero` | `False` | 取大（汉字 = 用「零」补位） |
| `width` | `0` | 取大 |
| `grouping_option` | `NONE` | 都不同则取左 |
| `precision` | `None` | 取大（汉字 = 小数补位位数） |
| `type` | `NONE` | 都不同则取左 |

```python
>>> infer_format("3.14")
FormatSpec(fill="", align=NONE, sign=NONE, pound=False, zero=False, width=0,
           grouping_option=NONE, precision=2, type=f)
>>> unify_format("03", "05")     # 有序字段取大
FormatSpec(... width=5 ...)
```

**格式推断只在有证据时才写下 width**（前导空格、前导零、汉字的补位零）；否则留 `0`。

各字形的格式能力：

| 字形.形式 | 值类型 | 支持字段 | 支持类型码 |
|---|---|---|---|
| `decimal.decimal` | int / float / complex | 全部 | 全部（`d`/`f`/`e`/`%`/`x`…） |
| `hexadecimal.upper` / `.lower` | int、有限 float（C99 十六进制浮点） | fill, align, sign, pound, zero, width, grouping | `x`/`X` |
| `unicode.unicode` | int（码点域，排除代理区） | fill, align, width | `s` |
| `roman.ascii` / `.unicode` | 非负 int（能被精确表示） | fill, align, width | 无 |
| `chinese.lower` / `.direct` / `.upper` | int / float | fill, align, width, zero, sign, precision | `%` |

---

## 5. 运算

`Value` 支持 `+ - * / // % ** divmod`、取负/正/绝对值/取整（`round`、`math.floor`、`math.ceil`、`math.trunc`）、
比较、`hash`、`int()/float()/complex()`，并可与普通数字混算（普通数字**无样式**，不影响结果样式）。
值是整数时还支持**位运算**（`& | ^ << >> ~`）、**模幂**（`pow(v, e, m)`）与下标协议（`__index__`）。

```python
>>> V("1") + V("1")
2 (2, decimal.decimal)
>>> V("一") + V("二")
三 (3, chinese.lower)
>>> V("六十五") + V("0x123")       # 汉字(400) 优先级高于十六进制(300)
三百五十六 (356, chinese.lower*)
>>> V("0x10") + 12                  # 普通数字只贡献值，不会被当成十六进制解析
0x1c (28, hexadecimal.lower*)
```

**运算规则**（详见 DESIGN.md §3）：

1. 先按"固化者胜 → 优先级大者胜 → 平级取左"统一**字形**；两方**都没固化**且字形不同时，
   改取「两个显示串都能解析」的字形（按优先级，见下）；
2. 字形不一致的一方走**字形强转**（显示串不变、值可能变化！）；
3. 再统一**形式**与**格式**，然后才做数值运算；
4. 值类型按 `int → float → complex` 提升，结果**能降则降**；
5. 结果容纳不下时：先试另一个输入字形 → 再按**回退专用链**回落 → 最后抛 `RepresentationError`（细节见下）。

```python
>>> V("III") * V("0.5")    # 罗马只收整数 → 回退到另一个输入字形（decimal）
1.5 (1.5, decimal.decimal*)
>>> V("III") - V("V")      # -2 装不下罗马 → 回退链默认落在十进制（注意尾缀 ? 的借来样式）
-2 (-2, decimal.decimal?)
>>> V("A") + V("12")       # 十进制读不了 "A"、unicode 读不了 "12" → 共同可解析的是 hex
1C (28, hexadecimal.upper)
```

**为什么 `V("A")+V("12")` 走 hex**：`V("A")` 落在 unicode(65)、`V("12")` 落在 decimal(12)，两边都不固化。
按优先级本该十进制赢，但十进制根本读不了 `"A"`，那条路只能靠「值保持重渲染」把 65 硬写成 `"65"`——
等于凭空换了一套显示。所以改为：**找一个「两个显示串都解析得动」的字形**，这里只有 hexadecimal
（`A`=10、`12`=0x12=18）→ `28`。趋同对齐时**不伪造固化**，所以两边都不带星号。

### 装不下时怎么回退：借来的样式 + 「理应是」

回退**走自己的优先级链**（`policy.fallback_glyph_order`），与趋同用的字形优先级无关：

```python
policy.fallback_glyph_order = (
    "decimal",
    "hexadecimal",
    "chinese",
    "roman",
    "unicode",
)  # 默认
```

`decimal` 打头是因为十进制能装下所有数值、是"没有更好选择时"最不意外的兜底；装上不下的
具体记数法（罗马不收负数、unicode 只是码点、汉字有上限）都不该在回退时抢答——那个
`Glyph.priority`（汉字 400 / 十六进制 300 …）是给**两个已解析样式撞车**用的，不是给回退用的。

```python
>>> V("III") - V("V")      # 罗马不收负数
-2 (-2, decimal.decimal?)
>>> V("-") - V(">")        # 两个码点相减，unicode 收不了 -17
-17 (-17, decimal.decimal?)
>>> policy.fallback_glyph_order = ("chinese", "decimal")   # 想要汉字兜底就改链
>>> V("III") - V("V")
负二 (-2, chinese.lower?)
```

回退的结果是一套**借来的样式**（`repr` 尾缀 `?`）：**不固化**，并且 `v.intent` 里记着
**「理应是」的那个样式**（本来该用的、只是装不下这个值的那套）。之后这个值再参与运算时：

* **判定趋同**用 `intent`（固化/优先级都按「理应是」算）；
* **显示**用借来的那个字形（它才装得下这个值）；
* 只交出**值**，不走字形强转（显示串是策略挑的，拿去重新解析会凭空改值）。

一旦值能回到「理应是」的字形，就真的回去了；回不去就继续借表示，`intent` 一直保留。

```python
>>> (V("Z") - V("A")) * 0.12345        # 码点字形装不下 float → 借十进制显示，理应是 unicode
3.08625 (3.08625, decimal.decimal?)
>>> ((V("Z") - V("A")) * 0.12345).intent.label()
'unicode.unicode*'
>>> span = V("龠") - V("一")            # 40864 - 19968 = 20896，unicode 固化
>>> part = math.floor(span * 0.12345)   # 2579：装不下码点 → 借 decimal
2579 (2579, decimal.decimal?)
>>> V("一") + part                      # 按「理应是 unicode（固化）」判 → 回到码点空间
堓 (22547, unicode.unicode*)
>>> V("III") * 0.5                      # 罗马装不下 1.5 → 借 decimal，理应是罗马
1.5 (1.5, decimal.decimal?)
>>> (V("III") * 0.5) * 2                # 值能回罗马 → 真的回罗马
III (3, roman.ascii*)
>>> (V("III") - V("V")) + V("0x10")     # 理应是罗马（固化）→ 14 装得下 → XIV
XIV (14, roman.ascii*)
```

`use_glyph` / `use_variant` / `direct_convert` / `strong_convert` 这类显式操作会把「借来」撤销
（你自己挑的样式就不是借的了）。

### 取整：结果仍是 `Value`

`round(v)` / `math.floor(v)` / `math.ceil(v)` / `math.trunc(v)` 都**返回 `Value`**：
值是真取整后的整数，字形/形式/格式原样保留，所以能接着运算、比较、格式化，
不会像 `int()` 那样把样式丢掉。

```python
>>> import math
>>> math.floor(V("二点六"))        # 格式里的 precision=1 保留 → 显示 二点零；值就是 2
二点零 (2, chinese*.direct)
>>> math.trunc(V("负二点六"))      # 向零取整：-2（floor 才是 -3）
负二点零 (-2, chinese*.direct)
>>> math.floor(V("0x1f"))
0x1f (31, hexadecimal.lower*)
>>> math.floor(V("2.6")) + V("一")  # 直接参与后续运算
3.0 (3, decimal.decimal*)
```

`int()` / `float()` / `complex()` / `__index__` 受语言协议约束只能返回内置类型
（`__index__` 还必须是 `int`，否则 `list[v]`、`range(v)` 会炸），那几条路**必然**丢样式。
确实要「值本身」时用 `v.to_int()` / `v.to_float()` / `v.to_complex()`——它们仍返回 `Value`，
且要求**精确**：`V("2.6").to_int()` 抛 `ValueError`，要取整请用上面四个。

### 整数专属：位运算 / 模幂 / 下标

值是 **int** 时，`& | ^ << >> ~`、`pow(v, e, m)`、`__index__`（下标、`hex()`、`range()`）都照常可用，
结果仍是同样式的 `Value`；值不是 int（float / complex）时这些操作**一律 `TypeError`**，
错误信息里会带上字形/形式，方便定位：

```python
>>> V("0x1f") & V("0xf0")        # 位运算也走字形趋同
0x10 (16, hexadecimal.lower*)
>>> ~V("三")                      # 一元也一样
负四 (-4, chinese.lower)
>>> hex(V("五"))                  # __index__ 只认整数
'0x5'
>>> pow(V("2"), V("10"), V("7"))  # 模幂
2 (2, decimal.decimal)
>>> V("3.5") & 1
TypeError: & 只支持整数：左操作数是 3.5（float）（decimal.decimal*）
>>> V("1+2j") << 1
TypeError: << 只支持整数：左操作数是 (1+2j)（complex）（decimal.decimal*）
```

分工是这样的：**int 值**有位运算/模幂/下标；**float 值**有普通算术、取整、比较（没有位运算）；
**complex 值**只有算术、幂（不取模）与 `abs`——比较、取整、位运算、下标都会 `TypeError`，
和内置数字的语义完全一致。

---

## 6. 转换

| 操作 | 值 | 显示串 | 用法 |
|---|---|---|---|
| 形式直转 | 不变 | 变 | `v.use_variant(...)` / `direct_convert(v, variant)` |
| 字形强转 | **变** | 不变 | `strong_convert(v, glyph)` |
| 重渲染 | 不变 | 变 | `v.use_glyph(glyph)` / `v.use_variant(...)` |

```python
>>> V("123").use_glyph(roman)                      # 值保持、换字形、字形固化
CXXIII (123, roman*.ascii)
>>> V("一二三").use_variant(chinese.lower)          # 值保持、换形式、形式固化
一百二十三 (123, chinese.lower*)
>>> strong_convert(V("A"), hexadecimal)             # 显示串 'A' 不变，值 65 → 10
A (10, hexadecimal.upper*)
>>> strong_convert(V("喵"), hexadecimal)            # 目标字形不认 '喵' → 回退为值保持重渲染
0X55B5 (21941, hexadecimal*.upper)
```

---

## 7. 形式趋同（可单独使用的构件）

```python
>>> unify_glyph(V("喵"), V("1"))
<class 'valutil.plugins.unicode.unicode'>
>>> unify_variant(V("0x123", glyphsolid=True, variant=hexadecimal.lower, variantsolid=False),
...               V("0xABC"))
<class 'valutil.plugins.hexadecimal.hexadecimal.upper'>
>>> unify_format("03", "+05")
FormatSpec(... sign=PLUS, width=5 ...)
>>> converge(V("六十五"), V("0x123"))     # 纯函数：算出共同样式，无副作用
Style(glyph=<class '...chinese'>, glyphsolid=True, variant=<class '...lower'>, ...)
>>> prepare(V("六十五"), V("0x123"))      # 按共同样式真正统一两个操作数
```

`converge` 只算样式（纯函数），`prepare` 才会做转换（可能改变操作数的值）。

---

## 8. 查询与自省

```python
>>> infer_glyph("A")          # 谁认领这个串（按认领强度排序）
[<class 'valutil.plugins.unicode.unicode'>, <class 'valutil.plugins.hexadecimal.hexadecimal'>]
>>> infer_variant("A", glyph=hexadecimal)
[<class 'valutil.plugins.hexadecimal.hexadecimal.upper'>]
>>> infer_format("0x1.23p4")
FormatSpec(... pound=True ...)
>>> glyphs()                  # 已注册字形（按挂载顺序）
(<class '...decimal'>, <class '...hexadecimal'>, <class '...unicode'>, <class '...roman'>, <class '...chinese'>)
>>> v.fmt, v.value, v.source, v.glyphsolid, v.variantsolid
```

---

## 9. 字形速查

| 字形 | 形式 | 例子 | 说明 |
|---|---|---|---|
| `decimal` | `decimal` | `65`、`3.14`、`(1+2j)` | 唯一能容 complex 的字形；支持全部 Python 格式 |
| `hexadecimal` | `upper`(默认)、`lower` | `0X41`、`0x1.8p1` | 整串大小写由形式决定；`pound` 决定 0x 前缀；支持 C99 十六进制浮点 |
| `unicode` | `unicode` | `A`(=65)、`喵`(=21941) | 单个字符即码点 |
| `roman` | `ascii`、`unicode` | `LXV`、`ⅬⅩⅤ` | 由 `rn2an` 渲染/解析；非负整数；分数不收 |
| `chinese` | `lower`、`direct`、`upper` | `六十五`、`六五`、`陆拾伍` | 由 `cn2an` 渲染/解析；支持零补位、小数补位、百分数、正号/空格号 |

汉字专项：

```python
>>> format(V("六五"), "03")                    # 零补位
零六五
>>> format(V("三点五"), ".3")                   # 小数补位
三点五零零
>>> format(V(0.5, glyph=chinese), "%")          # 百分数（大写形式用「佰分之」）
百分之五十
>>> format(V(5, glyph=chinese), "+"), format(V(5, glyph=chinese), " ")   # 正号 / 空格号
('正五', '\u3000五')
>>> V("一万零三"), V("两"), V("廿"), V("一千萬"), V("一兆")
```

---

## 10. 扩展：写一个新字形

字形 = `Glyph` 子类，形式 = 字形类体内的 `Variant` 子类，**定义即注册**：

```python
from valutil import FormatSpec, Glyph, Parsed, Variant, policy


class binary(Glyph):
    priority = 250  # 趋同优先级（大者胜）

    class bin(Variant):
        value_types = frozenset({int})
        format_fields = frozenset({"width", "zero", "pound"})
        format_types = frozenset()

        @classmethod
        def claim(cls, text):  # 认领强度，0 = 不认领
            return 90 if text[:2] in ("0b", "0B") else 0

        @classmethod
        def parse(cls, text, fmt=None):
            return [
                Parsed(int(text[2:], 2), cls, FormatSpec(pound=True, width=len(text)))
            ]

        @classmethod
        def render(cls, value, fmt):
            return ("0b" if fmt.pound else "") + format(int(value), "b")

        @classmethod
        def canonical_fmt(cls):  # 换字形进来时用这份格式
            return FormatSpec(pound=True)


V("0b101")  # 立即生效
```

* `valutil/plugins/` 里的五个模块是最好的范例。
* 外部包可以放在任意模块里，用 `valutil.mount("your_pkg.your_glyphs")` 挂载。
* 核心提供的工具：`infer_width(text, evidence)`（width 推断）、`string_spec(fmt)`（字符串排版 spec）、
  `pad_numeric(body, sign, fmt, prefix)`（自己拼装的数字串补位）、`Variant.fit_fmt`（格式自洽校验/降级）。
* 想让注册可撤销（比如测试里），直接操作 `valutil.core._GLYPHS` / `valutil.core._GLYPH_ORDER`。

---

## 11. 策略开关 `policy`

```python
from valutil import policy

policy.infer_width_without_evidence = (
    False  # 没有补位证据时是否也推断 width（默认 False）
)
policy.drop_width_on_glyph_change = True  # 换字形时丢弃 width（默认 True）
policy.explicit_glyph_solidifies = True  # 显式 glyph= 默认固化
policy.explicit_variant_solidifies = True  # 显式 variant= 默认固化
policy.strict_explicit_format = True  # 显式 format() 严格报错
policy.strong_fallback_to_render = True  # 强转失败回退为值保持重渲染
policy.global_fallback = True  # 结果容纳不下时回退（回退产物是借来的样式，见 §5）
policy.fallback_glyph_order = (
    "decimal",
    "hexadecimal",
    "chinese",
    "roman",
    "unicode",
)  # 回退专用优先级链
```

---

## 12. 异常

| 异常 | 场景 |
|---|---|
| `ParseError` | 字符串无法被（候选范围内的）任何字形解析 |
| `ConversionError` | 直转/强转无法完成（如跨字形直转） |
| `RepresentationError` | 目标形式装不下该值（如罗马数字收负数、汉字装 complex） |
| `FormatNotSupportedError` | 该形式不支持这个格式字段/类型码 |
| `NotImplementedError` | 可选依赖缺失（缺 `rn2an` / `cn2an`） |

`AttributeError` 表示你试图修改 `Value`：它是**不可变**的，请用 `use_glyph` / `use_variant` /
`with_format` 等派生方法。

---

## 13. 常见疑问

**为什么 `V("0x123") + V("A")` 得到 301 而不是 356？**
因为字形不统一时，非固化的一方走**字形强转**（显示串不变、值可变）：`"A"` 作为十六进制是 10。
这是"显示与值分离"的必然结果。

**为什么 `V("123")` 的标签没有星号？**
裸十六进制（无 0x 前缀）也会弱认领 `"123"`，所以字形不固化。

**为什么 `V("十")` 不是字形固化？**
单字符 `十` 也能被 `unicode` 字形解释成码点 21313，所以两个字形都认领。

**为什么 `format(V("1000"), "05")` 会补零，而 `V("1000")` 本身不补？**
width 只在**有补位证据**时才被推断进格式；显式写 `05` 就是明确的补位要求。

**解析与构造的类型不一样？**
`V("3.0")` 是 float、`V(3.0)` 是 int：字符串里的 `.0` 是一份精度信息，解析时保留，
直接构造时则"能降则降"。
