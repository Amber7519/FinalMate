"""确定性教学图。仅使用固定模板和有限范围数值，无外部脚本或模型生成的标记。"""
from __future__ import annotations

from html import escape
from math import exp, isfinite
from statistics import NormalDist

# 参数为 名称、最小值、最大值、默认值
TEMPLATES = {
    "正态分布": (("均值 μ", -100, 100, 0), ("标准差 σ", 1, 30, 10), ("分位点 z × 10", -30, 30, 10)),
    "库存与提前期": (("日需求", 1, 40, 10), ("提前期（天）", 1, 10, 4), ("安全库存", 0, 100, 20)),
    "供需均衡": (("需求截距", 40, 120, 90), ("供给截距", 0, 35, 10), ("需求斜率绝对值", 1, 5, 2)),
    "盈亏平衡": (("固定成本", 50, 500, 200), ("单价", 11, 30, 18), ("单位变动成本", 1, 10, 8)),
    "现金流时间线": (("初始投入", 10, 300, 150), ("每年回款", 1, 150, 60), ("年折现率（%）", 0, 30, 8)),
    "分析步骤": (),
}

MATCHES = {
    "库存与提前期": ("reorder", "rop", "库存", "订货", "lead time"),
    "正态分布": ("正态", "分位", "normal distribution", "z-score", "概率", "标准差"),
    "供需均衡": ("供需", "均衡", "supply and demand", "equilibrium"),
    "盈亏平衡": ("盈亏", "保本", "break-even", "break even"),
    "现金流时间线": ("现金流", "折现", "cash flow", "npv"),
}


def recommend(topic):
    text = " ".join(str(topic.get(k, "")) for k in ("title", "title_en", "canonical_concept", "profile")).lower()
    return next((name for name, words in MATCHES.items() if any(w in text for w in words)), "分析步骤")


def chart(name, values=None, *, hint=False):
    params = TEMPLATES[name]
    if values is None or hint:
        values = [p[3] for p in params]
    if len(values) != len(params) or not all(type(x) in (int, float) and isfinite(x) and p[1] <= x <= p[2]
                                             for x, p in zip(values, params)):
        raise ValueError("图示参数超出范围")
    blue, green, orange = "#285eae", "#007766", "#b94715"
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="680" height="300" viewBox="0 0 680 300">',
           '<rect width="680" height="300" fill="#f5f8fc" rx="16"/>']

    def label(x, y, text, color="#16324c", anchor="middle"):
        svg.append(f'<text x="{x}" y="{y}" font-size="16" font-family="sans-serif" fill="{color}" '
                   f'text-anchor="{anchor}">{escape(text)}</text>')

    def line(x1, y1, x2, y2, color=blue, dashed=False):
        dash = ' stroke-dasharray="6 4"' if dashed else ""
        svg.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="3"{dash}/>')

    def axes(y, x):
        line(58, 52, 58, 246, "#98a9b7")
        line(58, 246, 630, 246, "#98a9b7")
        label(58, 33, y)
        label(620, 276, x)

    if name == "正态分布":
        mu, sd, z10 = values
        z = z10 / 10
        axes("概率密度", "数值")
        points = [(340 + i * 2, 245 - 172 * exp(-.5 * (i / 34) ** 2)) for i in range(-136, 137)]
        cut = 340 + z * 68
        area = " ".join(f"{x},{y:.2f}" for x, y in points if x <= cut)
        svg.append(f'<polygon points="68,245 {area} {cut},245" fill="#b9e6dc"/>')
        curve = " ".join(f"{x},{y:.2f}" for x, y in points)
        svg.append(f'<polyline points="{curve}" fill="none" stroke="{blue}" stroke-width="3"/>')
        line(cut, 61, cut, 246, orange, True)
        label(340, 275, "均值 μ" if hint else f"μ = {mu}")
        label(cut, 48, "阈值" if hint else f"x = {mu + sd*z:g}", orange)
        note = ("先判断所求事件在阈值的哪一侧。阴影表示左侧累积概率。" if hint else
                f"z = {z:g}，阴影面积 P(X ≤ x) = {NormalDist().cdf(z):.4f}，右尾 = {NormalDist().cdf(-z):.4f}。")
    elif name == "库存与提前期":
        demand, lead, safety = values
        axes("库存量", "时间")
        # 固定 12 天补货周期，补货瞬间回到周期初水平。
        bottom = 246 - 174 * safety / (safety + 12 * demand)
        reorder = 540 - 38 * lead
        y = bottom - (bottom - 72) * lead / 12
        line(84, 72, 540, bottom)
        line(540, bottom, 540, 72, green)
        line(60, bottom, 540, bottom, green, True)
        line(60, y, reorder, y, orange, True)
        line(reorder, y, reorder, 246, orange, True)
        label(100, 268, "安全库存", green)
        label(reorder, y - 10, "下单", orange)
        label(540, 57, "到货", green)
        label((reorder + 540) / 2, 289, "提前期")
        note = ("从到货时刻往前找下单时刻，区分等待期间消耗的库存与缓冲库存。" if hint else
                f"假设需求均匀、每 12 天补货一次。下单时库存 = {demand} × {lead} + {safety} = {demand*lead+safety}。")
    elif name in ("供需均衡", "盈亏平衡"):
        a, b, c = values
        market = name == "供需均衡"
        q = (a - b) / (c + 1) if market else a / (b - c)
        xmax = q * 1.5
        f = (lambda x: a - c*x) if market else (lambda x: b*x)
        g = (lambda x: b + x) if market else (lambda x: a + c*x)
        scale = 173 / max(f(0), g(xmax), f(xmax))
        axes("价格" if market else "金额", "数量")
        for func, color in ((f, blue), (g, green)):
            end = min(xmax, a / c) if market and func is f else xmax
            line(58, 246 - func(0)*scale, 58 + end/xmax*550, 246 - func(end)*scale, color)
        x = 58 + q/xmax*550
        line(x, 246 - g(q)*scale, x, 246, orange, True)
        label(242, 35, "需求" if market else "总收入", blue)
        label(420, 35, "供给" if market else "总成本", green)
        label(x, 273, "交点对应的数量" if hint else f"Q = {q:.2f}", orange)
        desc = f"需求 P = {a} − {c}Q，供给 P = {b} + Q" if market else f"收入 = {b}Q，总成本 = {a} + {c}Q"
        note = ("观察两条线的交点，思考交点处哪两个量相等。" if hint else f"{desc}。交点纵坐标为 {g(q):.2f}。")
    elif name == "现金流时间线":
        cost, revenue, rate = values
        line(42, 147, 638, 147, "#98a9b7")
        for year in range(4):
            x = 86 + 165 * year
            dy = 77 if year == 0 else -77
            color = orange if year == 0 else green
            line(x, 147, x, 147 + dy, color)
            for delta in (-7, 7):
                line(x, 147 + dy, x + delta, 147 + dy * .85, color)
            label(x, 125 if not year else 178, f"第 {year} 年")
            value = "流入" if year else "流出"
            label(x, 252 if not year else 48, value if hint else (f"+{revenue}" if year else f"−{cost}"), color)
        npv = sum(revenue / (1 + rate / 100)**i for i in range(1, 4)) - cost
        note = ("先标出每笔现金流的时间和方向，再选定统一折现时点。" if hint else
                f"假设连续三年年末等额回款，按 {rate}% 折现至第 0 年，净现值为 {npv:.2f}。箭头仅表示方向。")
    else:
        for i, (title, desc) in enumerate((("明确问题", "对象与条件"), ("匹配原理", "依据与限制"), ("检验结论", "证据与反例"))):
            x = 116 + i * 224
            svg.append(f'<rect x="{x-86}" y="88" width="172" height="120" rx="12" fill="#d9eaf9"/>')
            label(x, 136, title, blue)
            label(x, 174, desc)
            if i < 2:
                label(x+112, 153, "→")
        note = "先找题目给出的事实，再说明它如何支持结论。最后检查原理的适用条件。"
    return "".join(svg) + "</svg>", note
