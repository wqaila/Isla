# -*- coding: utf-8 -*-
"""第 8 周:轻量视觉基线 —— 画面可用性 / 遮挡识别。

诚实声明(对应任务卡"未经校准的模型分数不写成现实正确率")
--------------------------------------------------------
1. 这是**启发式基线**(亮度 / 对比度 / 边缘强度 / 颜色均匀度),不是训练出来的模型;
2. 输出的 score 是**置信度**,不是准确率,也没有在标注集上做校准;
3. 标签只回答"画面能不能用 / 是否被遮挡",**不做**场景类别、位置或人身安全判断;
4. 本轮的保底任务是"画面可用性/遮挡识别",场景粗分类属于拓展(未实现)。

标签
----
usable    画面可用
occluded  遮挡 / 画面不可用(近乎均匀,镜头被挡或全黑)
dark      过暗
bright    过曝
unknown   拒识(置信度不足,系统明说"无法确定")
"""

import io
from typing import Any, Dict

from PIL import Image, ImageFilter, ImageStat

MODEL_VERSION = "baseline-v1(亮度/对比度/边缘启发式,未校准)"
MODEL_NAME = "画面可用性基线"

LABEL_CN = {
    "usable": "画面可用",
    "occluded": "遮挡/画面不可用",
    "dark": "过暗",
    "bright": "过曝",
    "unknown": "无法确定",
}

# 拒识阈值:置信度低于此值就明说"无法确定",不硬猜
REJECT_BELOW = 0.60


def _features(img: Image.Image) -> Dict[str, float]:
    """提取可解释的图像特征(全部是简单统计量,便于向用户解释依据)。"""
    g = img.convert("L")
    st = ImageStat.Stat(g)
    brightness = float(st.mean[0])          # 0~255
    contrast = float(st.stddev[0])          # 灰度标准差

    # 边缘强度:FIND_EDGES 后的标准差,低 = 平/糊/被遮
    edges = g.filter(ImageFilter.FIND_EDGES)
    edge_std = float(ImageStat.Stat(edges).stddev[0])

    # 颜色均匀度:RGB 三通道标准差的均值,低 = 单一颜色(常见于遮挡)
    rgb = img.convert("RGB")
    color_std = float(sum(ImageStat.Stat(rgb).stddev) / 3.0)

    return {
        "brightness": round(brightness, 1),
        "contrast": round(contrast, 1),
        "edge_std": round(edge_std, 1),
        "color_std": round(color_std, 1),
    }


def analyze(img: Image.Image) -> Dict[str, Any]:
    """对一张 PIL 图像做可用性判定,返回结构化结果。

    返回:
      {label, label_cn, confidence, rejected, model_version, model_name,
       features, reasons, note}
    """
    f = _features(img)
    b, c, e, cs = f["brightness"], f["contrast"], f["edge_std"], f["color_std"]

    label = "usable"
    confidence = 0.0
    reasons = []

    # 判定顺序:先看亮度极端(过暗/过曝),再看"均匀"(遮挡),最后判可用。
    # 顺序很重要:全黑画面既"暗"又"均匀",先说"过暗"更贴近人的描述。
    if b < 20:
        # 又暗又均匀 → 更像"镜头被挡住";有结构则更像"环境过暗"
        if c < 6 and cs < 6:
            label = "occluded"
            confidence = min(0.95, 0.75 + (20 - b) / 60)
            reasons = [f"平均亮度仅 {b}/255 且画面近乎均匀", "镜头很可能被遮挡"]
        else:
            label = "dark"
            confidence = min(0.95, 0.70 + (20 - b) / 50)
            reasons = [f"平均亮度仅 {b}/255", "环境过暗(画面仍有结构)"]
    elif b > 240:
        label = "bright"
        confidence = min(0.95, 0.70 + (b - 240) / 50)
        reasons = [f"平均亮度 {b}/255", "画面过曝,细节丢失"]
    # 近乎均匀 → 遮挡/画面不可用(手挡住、贴桌面、对着白墙)
    elif c < 6 and cs < 6 and e < 6:
        label = "occluded"
        confidence = min(0.95, 0.72 + (6 - min(c, 6)) / 15 + (6 - min(e, 6)) / 15)
        reasons = [f"灰度对比度仅 {c}(近乎均匀)", f"颜色标准差仅 {cs}", "画面没有可辨识的结构"]
    # 有结构 → 可用;置信度随对比度/边缘强度上升
    else:
        label = "usable"
        confidence = min(0.95, 0.62 + min(0.20, c / 300.0) + min(0.13, e / 200.0))
        reasons = [f"灰度对比度 {c}", f"边缘强度 {e}", "画面存在可辨识结构"]

    rejected = confidence < REJECT_BELOW
    if rejected:
        label = "unknown"

    return {
        "label": label,
        "label_cn": LABEL_CN.get(label, label),
        "confidence": round(confidence, 3),
        "rejected": rejected,
        "model_version": MODEL_VERSION,
        "model_name": MODEL_NAME,
        "features": f,
        "reasons": reasons,
        "note": (
            "置信度不足,系统不做判断(可重新采集或人工纠正)" if rejected
            else "启发式基线的置信度,不是准确率"
        ),
    }


def analyze_bytes(raw: bytes) -> Dict[str, Any]:
    """从 JPEG 字节分析。解析失败时返回明确的 error,不抛异常给上层。"""
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except Exception as e:
        return {"error": f"图像解析失败:{e}"}
    return analyze(img)


def analyze_path(path: str) -> Dict[str, Any]:
    try:
        with open(path, "rb") as f:
            return analyze_bytes(f.read())
    except Exception as e:
        return {"error": f"读取失败:{e}"}


if __name__ == "__main__":
    # 自测:生成 4 种典型画面,打印判定结果
    from PIL import ImageDraw

    def make(kind):
        im = Image.new("RGB", (320, 240), (0, 0, 0))
        d = ImageDraw.Draw(im)
        if kind == "usable":
            im = Image.new("RGB", (320, 240), (235, 235, 230))
            d = ImageDraw.Draw(im)
            d.rectangle([40, 60, 280, 180], fill=(60, 90, 140))
            d.ellipse([120, 90, 200, 170], fill=(220, 120, 40))
        elif kind == "occluded":
            im = Image.new("RGB", (320, 240), (18, 18, 18))
        elif kind == "dark":
            im = Image.new("RGB", (320, 240), (8, 8, 10))
            d.rectangle([100, 100, 220, 140], fill=(30, 30, 34))
        elif kind == "bright":
            im = Image.new("RGB", (320, 240), (252, 252, 252))
        return im

    for k in ("usable", "occluded", "dark", "bright"):
        r = analyze(make(k))
        print(f"{k:<9} → {r['label']:<9} conf={r['confidence']:<5} rejected={r['rejected']}  {r['reasons'][0]}")
