#!/usr/bin/env python3
"""为 21 道工序各生成一份专业的 SOP 作业指导书（HTML 格式，可直接打印为 PDF）。

   每份 SOP 包含：
   - 文件控制页眉（编号/版本/日期/页数）
   - 工序基本信息（名称、设备、标准工时、适用产品）
   - 操作步骤（带序号，含关键参数与公差）
   - 工艺参数表
   - 质检要点
   - 安全须知
   - 修订历史

   生成后存入 static/uploads/sops/，更新 process_steps.sop_file 字段。
"""

from __future__ import annotations

import os
import datetime
from pathlib import Path

import psycopg2

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "port": os.getenv("DB_PORT", "5432"),
    "dbname": os.getenv("DB_NAME", "steel_factory"),
    "user": os.getenv("DB_USER", "postgres"),
    "password": os.getenv("DB_PASSWORD", ""),
}

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SOP_DIR = PROJECT_ROOT / "static" / "uploads" / "sops"
SOP_DIR.mkdir(parents=True, exist_ok=True)
TODAY = datetime.date.today().strftime("%Y-%m-%d")


# ══════════════════════════════════════════════════════════════
#  HTML SOP 模板
# ══════════════════════════════════════════════════════════════

CSS = """
  * { margin:0; padding:0; box-sizing:border-box; }
  body { font-family: 'PingFang SC','Hiragino Sans GB','Microsoft YaHei',sans-serif;
         font-size: 13px; color: #1a1a1a; line-height:1.7;
         max-width: 794px; margin:0 auto; padding:40px 50px; }
  .header { border-bottom:3px solid #1e3a5f; padding-bottom:16px; margin-bottom:24px; }
  .header .doc-type { font-size:11px; color:#666; letter-spacing:3px; text-transform:uppercase; }
  .header h1 { font-size:26px; color:#1e3a5f; margin:6px 0 2px; }
  .header .meta { display:flex; gap:28px; font-size:11px; color:#555; margin-top:8px; flex-wrap:wrap; }
  .header .meta span { display:flex; align-items:center; gap:4px; }
  .header .meta strong { color:#333; }

  .info-grid { display:grid; grid-template-columns:1fr 1fr; gap:10px 30px;
                background:#f4f6f9; border-radius:8px; padding:16px 20px; margin-bottom:24px; }
  .info-grid .item { display:flex; gap:6px; font-size:12px; }
  .info-grid .label { color:#666; white-space:nowrap; }
  .info-grid .value { color:#1a1a1a; font-weight:600; }

  h2 { font-size:17px; color:#1e3a5f; border-bottom:1px solid #d0d7e0;
       padding-bottom:5px; margin:28px 0 12px; }

  .step-list { list-style:none; counter-reset:step; }
  .step-list li { counter-increment:step; display:flex; gap:14px; margin-bottom:14px; }
  .step-list .num { flex-shrink:0; width:28px; height:28px; border-radius:50%;
                    background:#1e3a5f; color:#fff; font-size:13px; font-weight:700;
                    display:flex; align-items:center; justify-content:center; margin-top:1px; }
  .step-list .body { flex:1; }
  .step-list .body p { margin-bottom:4px; }
  .step-list .param { font-size:11px; color:#555; background:#f8f9fb;
                      border-left:3px solid #1e3a5f; padding:4px 10px; border-radius:0 4px 4px 0; }

  table.params { width:100%; border-collapse:collapse; font-size:12px; margin:10px 0; }
  table.params th { background:#1e3a5f; color:#fff; padding:8px 12px; text-align:left; font-weight:600; }
  table.params td { padding:7px 12px; border-bottom:1px solid #e8ecf1; }
  table.params tr:nth-child(even) td { background:#f8f9fb; }

  .checklist { list-style:none; }
  .checklist li { padding:6px 0 6px 24px; position:relative; }
  .checklist li::before { content:'☑'; position:absolute; left:0; color:#1e3a5f; font-size:14px; }

  .safety { background:#fff8f0; border:1px solid #f0c080; border-radius:8px; padding:14px 18px; }
  .safety li { margin-bottom:4px; padding-left:4px; }
  .safety li::marker { color:#d08040; }

  .footer { margin-top:40px; padding-top:14px; border-top:1px solid #d0d7e0;
            font-size:10px; color:#999; display:flex; justify-content:space-between; }
  .stamp { width:90px; height:90px; border:2px solid #c33; border-radius:50%;
           color:#c33; font-size:11px; font-weight:700; display:flex;
           align-items:center; justify-content:center; text-align:center;
           position:absolute; right:50px; top:340px; opacity:0.25; transform:rotate(-15deg); }
"""


def build_sop_html(doc_id: str, product_name: str, step_name: str, seq: str,
                   equip: str, time_est: str, sop_text: str,
                   params: list[tuple], checks: list[str], safety: list[str]) -> str:
    """组装完整 SOP HTML。"""
    param_rows = "\n".join(
        f"<tr><td>{p}</td><td>{v}</td><td>{n}</td></tr>"
        for p, v, n in params
    )
    check_items = "\n".join(f"<li>{c}</li>" for c in checks)
    safety_items = "\n".join(f"<li>{s}</li>" for s in safety)
    steps_html = "\n".join(
        f'<li><span class="num">{i}</span><div class="body"><p>{body}</p>{param_html}</div></li>'
        for i, (body, param_html) in enumerate(_parse_steps(sop_text), 1)
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>SOP-{doc_id}</title><style>{CSS}</style></head>
<body>
<div class="header">
  <div class="doc-type">标准作业指导书 · Standard Operating Procedure</div>
  <h1>{step_name}</h1>
  <div class="meta">
    <span>编号: <strong>SOP-{doc_id}</strong></span>
    <span>版本: <strong>A/0</strong></span>
    <span>生效日期: <strong>{TODAY}</strong></span>
    <span>页数: <strong>1/1</strong></span>
  </div>
</div>

<div class="info-grid">
  <div class="item"><span class="label">适用产品:</span><span class="value">{product_name}</span></div>
  <div class="item"><span class="label">工序序号:</span><span class="value">SEQ-{seq}</span></div>
  <div class="item"><span class="label">使用设备:</span><span class="value">{equip}</span></div>
  <div class="item"><span class="label">标准工时:</span><span class="value">{time_est}</span></div>
</div>

<h2>一、操作步骤</h2>
<ol class="step-list">
{steps_html}
</ol>

<h2>二、工艺参数</h2>
<table class="params">
<thead><tr><th>参数名称</th><th>标准值/范围</th><th>备注</th></tr></thead>
<tbody>{param_rows}</tbody>
</table>

<h2>三、质量检验要点</h2>
<ul class="checklist">{check_items}</ul>

<h2>四、安全注意事项</h2>
<ul class="safety">{safety_items}</ul>

<div class="stamp">受控文件<br>CONTROLLED</div>

<div class="footer">
  <span>编制: 工艺工程部 | 审核: ________ | 批准: ________</span>
  <span>钢制家具数字化工厂 © {datetime.date.today().year}</span>
</div>
</body></html>"""


def _parse_steps(sop_text: str) -> list[tuple[str, str]]:
    """从 SOP 文本中按句号拆分为操作步骤，每步提取参数提示。"""
    sentences = [s.strip() + "。" for s in sop_text.replace("。", "。|").split("|") if s.strip()]
    # 合并过短的句子
    merged = []
    buf = ""
    for s in sentences:
        if len(buf) + len(s) < 60:
            buf += s
        else:
            if buf:
                merged.append(buf)
            buf = s
    if buf:
        merged.append(buf)
    if not merged:
        merged = [sop_text]

    result = []
    for body in merged:
        # 提取数字参数作为提示
        param = ""
        for word in ["精度", "公差", "温度", "压力", "速度", "时间", "力矩", "厚度", "粗糙度", "硬度", "电流", "电压", "余量"]:
            if word in body:
                param = f'<div class="param">⚙ 关键参数: {word}</div>'
                break
        result.append((body, param))
    return result


# ══════════════════════════════════════════════════════════════
#  21 道工序的工艺参数、质检、安全 数据
# ══════════════════════════════════════════════════════════════

SOP_META = {
    # ── 文件柜 550 ──
    (2, "10"): {
        "params": [
            ("激光功率", "3000 W", "光纤激光器"),
            ("切割速度", "18 m/min", "视板厚微调"),
            ("定位精度", "±0.05 mm", "首件全检"),
            ("断面粗糙度", "Ra ≤ 12.5 μm", "按 5% 抽检"),
            ("排版间距", "≥ 1.5×板厚", ""),
        ],
        "checks": [
            "首件全部尺寸与图纸比对，偏差 ≤0.05mm",
            "切割断面无挂渣、无过烧变色",
            "排版利用率 ≥75%，废料分类回收",
            "每班清洁保护镜片，检查喷嘴同轴度",
        ],
        "safety": [
            "激光作业必须佩戴防护眼镜（OD4+）",
            "切割区禁止放置易燃物，配备 CO₂ 灭火器",
            "设备运行时禁止打开防护门",
            "更换气体瓶时先关闭阀门，排空余压",
        ],
    },
    (2, "20"): {
        "params": [
            ("冲压速度", "600 次/min", "数控转塔冲床"),
            ("最大冲压力", "300 kN", ""),
            ("模具间隙", "板厚 × 8%", "Q235 材质"),
            ("孔距公差", "±0.12 mm", "批量稳定性监控"),
            ("冲压油黏度", "ISO VG32", "挥发份 <3%"),
        ],
        "checks": [
            "每 200 冲次清理模具表面碎屑",
            "首件检测所有孔径、孔位偏差",
            "模具刃口无崩缺、无粘着磨损",
            "冲压件平面度 ≤0.3mm/100mm",
        ],
        "safety": [
            "双手操作按钮，严禁单手/脚踏启动",
            "模具安装前确认上下模闭合高度",
            "清理废料时先停机、断开气源",
            "佩戴防割手套及护目镜",
        ],
    },
    (2, "30"): {
        "params": [
            ("折弯力", "1000 kN", "WC67Y-100"),
            ("滑块行程", "200 mm", ""),
            ("上模 R 角", "= 板厚", "防压痕"),
            ("下模 V 口", "板厚 × 8", "标准开口"),
            ("回弹补偿角", "2°~3°", "Q235 冷轧板"),
            ("折弯角度允差", "±0.5°", "角度规测量"),
        ],
        "checks": [
            "首件折弯角度及尺寸全检",
            "折弯线无明显压痕、拉伤",
            "多道折弯时检查累积误差",
            "模具 R 角磨损量 ≤0.2mm 需更换",
        ],
        "safety": [
            "折弯机光电保护装置每日测试",
            "手部严禁进入模具闭合区域",
            "多人协作时明确指挥信号",
            "折弯长料时两端需辅助支撑",
        ],
    },
    (2, "40"): {
        "params": [
            ("焊接方法", "CO₂/MAG 混合气", "80%Ar+20%CO₂"),
            ("焊丝规格", "ER50-6 Φ1.2 mm", "低飞溅型"),
            ("焊接电流", "180~220 A", "视板厚调节"),
            ("焊接电压", "24~28 V", ""),
            ("焊接速度", "35 cm/min", "机器人编程预设"),
            ("焊缝余高", "≤1.5 mm", "100% 目视检验"),
        ],
        "checks": [
            "所有焊缝 100% 目视检查，无气孔、无裂纹",
            "焊缝余高 ≤1.5mm，焊脚尺寸允差 ±0.5mm",
            "焊接变形量 ≤1mm/500mm 长度",
            "焊后清渣，飞溅物须打磨平整",
        ],
        "safety": [
            "焊接烟尘净化器必须运行正常",
            "佩戴自动变光焊接面罩（DIN 11-13）",
            "焊接区 5m 内无可燃物",
            "气瓶固定牢靠，用后关闭主阀",
        ],
    },
    (2, "50"): {
        "params": [
            ("粉末类型", "环氧聚酯粉末", "RAL 标准色"),
            ("固化温度", "190 ± 5 ℃", "链速 2.5m/min"),
            ("膜厚", "60~80 μm", "涂层测厚仪"),
            ("光泽度", "70~85 GU", "60° 光泽度计"),
            ("附着力", "0-1 级", "划格法 GB/T 9286"),
        ],
        "checks": [
            "每批次首件测膜厚、色差、光泽度",
            "附着力测试：划格后胶带撕拉，脱落 ≤5%",
            "耐冲击：50cm·kg 正冲无裂纹",
            "前处理槽液浓度每 4h 检测一次",
        ],
        "safety": [
            "喷涂区防爆电气，禁止明火",
            "操作人员佩戴防尘口罩（N95 以上）",
            "粉末回收装置每日清理",
            "固化炉高温区设置警示标识",
        ],
    },
    (2, "60"): {
        "params": [
            ("节拍时间", "30 min/台", "流水线速率"),
            ("铰链力矩", "8 ± 1 N·m", "定扭扳手"),
            ("门缝间隙", "2 ± 0.5 mm", "塞尺检测"),
            ("抽屉滑轨", "推拉顺滑", "无卡滞异响"),
        ],
        "checks": [
            "门板开合 5 次无卡滞、无异响",
            "门缝间隙均匀一致，目视无偏差",
            "锁具开关灵活，锁舌到位",
            "层板托卡入到位，承载试验 50kg 无变形",
        ],
        "safety": [
            "流水线急停按钮每班测试一次",
            "搬运大件时两人配合，使用吸盘提手",
            "装配工具使用后归位，保持通道畅通",
            "气动工具气压 ≤0.6MPa，软管无破损",
        ],
    },
    (2, "70"): {
        "params": [
            ("外形尺寸偏差", "≤0.5 mm", "GB/T 3325-2017"),
            ("对角线差", "≤1.5 mm", "卷尺/数显尺"),
            ("门板平整度", "≤0.3 mm/300mm", "塞尺+直尺"),
            ("喷涂色差", "ΔE ≤ 1.0", "色差仪 D65 光源"),
            ("耐冲击", "50 cm·kg", "正冲无开裂"),
        ],
        "checks": [
            "全尺寸测量（长宽高），偏差 ≤0.5mm",
            "门板、抽屉间隙及平整度逐台检验",
            "喷涂附着力 0-1 级，耐盐雾 ≥240h（型式试验）",
            "产品标识、合格证、说明书完整",
        ],
        "safety": [
            "检验区照明 ≥500 lux",
            "搬运成品时佩戴劳保鞋（防砸）",
            "检验量具定期校准（有效期标签）",
            "不合格品贴红牌隔离存放",
        ],
    },
    # ── X端法兰 ──
    (3, "10"): {
        "params": [
            ("设备吨位", "2500 T", "摩擦压力机"),
            ("始锻温度", "1150 ± 30 ℃", "红外测温仪监控"),
            ("终锻温度", "≥ 850 ℃", "低于此温度停锻"),
            ("坯料规格", "20#锻钢 Φ160×350", "镦粗比 ≥2.5"),
            ("模具预热", "200~250 ℃", "石墨水基润滑"),
            ("锻件余量", "单边 2.5 mm", "拔模斜度 5°"),
        ],
        "checks": [
            "坯料加热均匀，无过烧、无脱碳",
            "锻件表面无裂纹、折叠、结疤",
            "尺寸检查：外径余量 ≥2mm，高度余量 ≥2mm",
            "模具每 50 件检查型腔磨损",
        ],
        "safety": [
            "高温作业穿戴铝箔隔热服及防护面罩",
            "锻造区地面干燥无油污，防滑",
            "夹钳与坯料尺寸匹配，夹持稳固",
            "紧急停机按钮位置明确，每班确认",
        ],
    },
    (3, "20"): {
        "params": [
            ("炉型", "台车式电阻炉 RT-180", "额定温度 1200℃"),
            ("正火温度", "880 ± 10 ℃", ""),
            ("保温时间", "2.5 h", "按截面 1.2min/mm"),
            ("冷却方式", "空冷至室温", "分散摆放"),
            ("硬度要求", "HB 140~170", "布氏硬度计"),
            ("晶粒度", "≥ 5 级", "金相检验"),
        ],
        "checks": [
            "炉温均匀性 ±10℃，记录仪全程记录",
            "工件均匀摆放，间距 ≥100mm",
            "冷却后检测硬度，每批次 3 点取平均",
            "金相组织：铁素体+珠光体，晶粒度 ≥5 级",
        ],
        "safety": [
            "高温炉区设置护栏及警示标识",
            "出炉时佩戴高温手套及防护面罩",
            "炉膛定期清理氧化皮，防止短路",
            "热电偶每月校验一次",
        ],
    },
    (3, "30"): {
        "params": [
            ("设备", "数控双柱立车 CK5263", "最大车削 Φ6300mm"),
            ("刀片材质", "YT15 硬质合金", ""),
            ("切削深度", "3~5 mm", ""),
            ("进给量", "0.25 mm/r", ""),
            ("主轴转速", "120 rpm", ""),
            ("精车余量", "外径 0.8 mm", "端面跳动 ≤0.05mm"),
        ],
        "checks": [
            "外径尺寸按图纸要求，留精车余量 0.8mm",
            "端面跳动 ≤0.05mm/Φ500",
            "刀片每加工 5 件检查刃口磨损",
            "切削液浓度 5%-8%，每日检测",
        ],
        "safety": [
            "工件装夹牢固，确认卡爪锁紧",
            "旋转时禁止靠近，保持安全距离",
            "铁屑用专用钩清理，严禁手掏",
            "机床防护门关闭后方可启动主轴",
        ],
    },
    (3, "40"): {
        "params": [
            ("设备", "数控卧车 CK6150", ""),
            ("刀片材质", "CBN 立方氮化硼", "精密加工"),
            ("切削深度", "0.15~0.3 mm", ""),
            ("进给量", "0.08 mm/r", ""),
            ("主轴转速", "800 rpm", ""),
            ("密封面 Ra", "≤ 1.6 μm", "粗糙度仪检测"),
            ("平面度", "≤ 0.02 mm", "光学平晶检测"),
        ],
        "checks": [
            "密封面粗糙度 Ra≤1.6μm，100% 检测",
            "平面度 ≤0.02mm，光学平晶无连续干涉带",
            "水线纹路深度 0.3~0.5mm，均匀完整",
            "加工后密封面贴保护膜防磕碰",
        ],
        "safety": [
            "精加工时切屑细小，佩戴防护眼镜",
            "CBN 刀片脆性大，轻拿轻放",
            "使用切削液，防止粉尘吸入",
            "工件温度降至室温后再测量",
        ],
    },
    (3, "50"): {
        "params": [
            ("设备", "龙门加工中心 GMC2040", ""),
            ("钻孔", "Φ22→Φ22.5 铰", "麻花钻+铰刀"),
            ("钻孔转速", "800 rpm", ""),
            ("铰孔转速", "200 rpm", ""),
            ("孔距公差", "±0.1 mm", ""),
            ("攻丝", "M20 机用丝锥", "深度 ≥35mm"),
        ],
        "checks": [
            "螺栓孔位置度 ≤Φ0.2mm（三坐标检测首件）",
            "螺纹精度 6H，通止规 100% 检验",
            "孔壁粗糙度 Ra≤6.3μm",
            "倒角均匀无毛刺，C1 标准",
        ],
        "safety": [
            "工件装夹稳固，大平面朝下",
            "钻孔时切削液充分冷却",
            "丝锥磨损后及时更换，防折断",
            "清理铁屑前主轴完全停止",
        ],
    },
    (3, "60"): {
        "params": [
            ("设备", "水压试验台 SY-16MPa", ""),
            ("壳体强度试验压力", "1.5×PN = 2.4 MPa", "GB/T 13927"),
            ("保压时间", "10 min", "压降 ≤0.01MPa"),
            ("密封试验压力", "1.1×PN", "保压 5min"),
        ],
        "checks": [
            "壳体强度试验：无渗漏、无可见变形",
            "密封试验：密封面无渗漏、无滴落",
            "压力表精度 1.6 级以上（在检定有效期内）",
            "试验用水氯离子含量 ≤25mg/L（不锈钢时）",
        ],
        "safety": [
            "高压试验区域设围栏，非操作人员禁止入内",
            "试压前确认管路连接牢固，密封垫完好",
            "加压过程缓慢升压，严禁骤升",
            "泄压完全后方可拆卸连接件",
        ],
    },
    (3, "70"): {
        "params": [
            ("防锈油型号", "R531 硬膜型", "油膜厚 15~25μm"),
            ("密封面保护", "PE 保护膜", "贴合无气泡"),
            ("螺栓孔保护", "塑料堵头", "全部封堵"),
            ("包装方式", "VCI 防锈袋+瓦楞纸+木托", ""),
        ],
        "checks": [
            "防锈油膜均匀无漏涂，测厚抽检",
            "密封面无划伤、无腐蚀斑",
            "标识清晰：产品名称/规格/材质/炉号/日期",
            "附合格证及材质证明书（EN 10204 3.1）",
        ],
        "safety": [
            "防锈油使用区通风良好",
            "包装木材无虫害、无霉变",
            "木托钉尖不外露，防扎伤",
            "搬运法兰时两人配合或使用吊具",
        ],
    },
    # ── 手轮 ──
    (4, "10"): {
        "params": [
            ("设备", "中频感应电炉 500kg", ""),
            ("材质", "HT200", "灰铸铁"),
            ("熔炼温度", "1450 ± 20 ℃", ""),
            ("浇注温度", "1350~1380 ℃", "浇注时间 ≤15s"),
            ("造型工艺", "树脂砂造型", "紧实率 38%~42%"),
            ("浇注比", "∑F直:∑F横:∑F内 = 1:1.2:1.4", ""),
        ],
        "checks": [
            "炉前化学成分：C 3.1-3.4%, Si 1.8-2.2%, Mn 0.6-0.9%",
            "浇注温度每包测量，低于 1320℃ 不得浇注",
            "铸件表面无缩孔、裂纹、冷隔、夹砂",
            "首批铸件做金相检测：A 型石墨，珠光体 ≥95%",
        ],
        "safety": [
            "熔炼区严禁积水，防钢水遇水爆炸",
            "操作人员穿戴阻燃服、防护面罩、安全鞋",
            "浇包使用前烘烤至暗红色（>500℃）",
            "应急沙坑及灭火器就位",
        ],
    },
    (4, "20"): {
        "params": [
            ("设备", "抛丸机 Q378", ""),
            ("钢丸直径", "Φ1.0~1.5 mm", "钢丝切丸"),
            ("抛丸速度", "75 m/s", ""),
            ("清理时间", "5~8 min/件", ""),
            ("清洁度", "Sa 2.5 级", "近白级"),
        ],
        "checks": [
            "表面清洁度 Sa2.5 级，100% 目视",
            "浇冒口残留高度 ≤1mm",
            "飞边毛刺去除干净，圆角过渡",
            "钢丸粒度每 20 批次筛分检测一次",
        ],
        "safety": [
            "抛丸机运行时机门必须锁紧",
            "钢丸添加时停机操作",
            "除尘器每日清理，防粉尘爆炸",
            "佩戴防尘口罩和护目镜",
        ],
    },
    (4, "30"): {
        "params": [
            ("设备", "数控车床 CK6150", ""),
            ("刀片", "YT15 硬质合金", ""),
            ("粗车", "ap=2mm, f=0.3mm/r", ""),
            ("精车", "ap=0.3mm, f=0.1mm/r", ""),
            ("转速", "600 rpm", ""),
            ("轮毂外径", "φ60h7", "圆度 ≤0.01mm"),
        ],
        "checks": [
            "轮毂外径 φ60h7(0/-0.03)，千分尺检测",
            "圆度 ≤0.01mm，同轴度 ≤0.02mm",
            "表面粗糙度 Ra≤3.2μm",
            "首件三坐标全尺寸检测",
        ],
        "safety": [
            "三爪卡盘夹持力均匀，防工件变形",
            "切削液充分，防止烫伤",
            "铁屑缠绕时用专用钩清除",
            "车削中禁止测量或触摸工件",
        ],
    },
    (4, "40"): {
        "params": [
            ("设备", "立式加工中心 VMC850", ""),
            ("钻孔", "Φ7.8 底孔→铰 Φ8H7", ""),
            ("键槽宽度", "8JS9 (±0.018mm)", "Φ8 立铣刀"),
            ("键槽对称度", "≤0.05 mm", ""),
            ("铣削深度", "4 mm", "分层铣削"),
        ],
        "checks": [
            "键槽宽度 8JS9，塞规 100% 检验",
            "键槽对称度 ≤0.05mm（三坐标检测）",
            "键槽与孔轴线垂直度 ≤0.02mm",
            "孔壁粗糙度 Ra≤3.2μm",
        ],
        "safety": [
            "工件装夹基准面清洁，确保定位准确",
            "铣刀装夹牢靠，刀柄锥度清洁",
            "微量润滑或切削液充分",
            "加工中心防护门关闭后启动",
        ],
    },
    (4, "50"): {
        "params": [
            ("设备", "摇臂钻床 Z3050", ""),
            ("攻丝规格", "M8×1.25", "螺孔"),
            ("底孔直径", "Φ6.8 mm", "钻深 22mm"),
            ("攻丝深度", "≥ 16 mm", "机用丝锥"),
            ("螺纹精度", "6H", "通止规检验"),
            ("力矩要求", "≥ 25 N·m", "不滑牙"),
        ],
        "checks": [
            "螺纹精度 6H，通规通、止规止",
            "螺孔垂直度目视无歪斜",
            "拧入力矩 ≥25N·m 不滑牙（抽检 5%）",
            "孔口倒角均匀无毛刺",
        ],
        "safety": [
            "攻丝时主轴转速 ≤100rpm",
            "切屑用刷子清理，禁止吹气",
            "丝锥磨损后及时更换防折断",
            "手部远离旋转中的丝锥",
        ],
    },
    (4, "60"): {
        "params": [
            ("粉末类型", "环氧聚酯 RAL 9005", "黑色"),
            ("固化温度", "185 ± 5 ℃", "链速 2.8m/min"),
            ("膜厚", "50~70 μm", "测厚仪"),
            ("前处理", "抛丸→磷化→烘干", ""),
            ("耐盐雾", "≥ 240 h", "GB/T 1771"),
            ("附着力", "≤ 1 级", "GB/T 9286"),
        ],
        "checks": [
            "膜厚 50~70μm，每批次首件测量",
            "附着力 ≤1 级（划格法）",
            "色差 ΔE≤1.0，批次间无色差",
            "表面无流挂、橘皮、颗粒、针孔",
        ],
        "safety": [
            "喷涂区防爆电气，禁止一切火源",
            "操作人员穿戴防静电服及防尘口罩",
            "粉末回收系统正常运行，定期清理",
            "固化炉出口设置冷却区及警示标识",
        ],
    },
    (4, "70"): {
        "params": [
            ("压装过盈量", "0.02~0.05 mm", "轮毂-轮辐"),
            ("热装温度", "150 ℃", "恒温烘箱"),
            ("手柄过盈", "0.01~0.03 mm", "芯轴-套"),
            ("紧定螺钉力矩", "28 N·m", "定扭扳手"),
            ("静平衡", "≤5 g·cm", "G6.3 级 GB/T 9239"),
        ],
        "checks": [
            "轮毂与轮辐压装到位，无偏斜",
            "手柄转动灵活，无卡涩",
            "键装配轻敲入槽，两侧间隙均匀",
            "静平衡试验：剩余不平衡量 ≤5g·cm，100% 检验",
        ],
        "safety": [
            "热装操作佩戴隔热手套",
            "压装时工件对中，防止偏载飞出",
            "平衡机旋转范围设护栏",
            "装配工具定置管理，防止混用",
        ],
    },
}


def main():
    print("=" * 60)
    print("生成专业 SOP 作业指导书（HTML 格式）")
    print("=" * 60)

    conn = psycopg2.connect(**DB_CONFIG)
    conn.autocommit = True
    cur = conn.cursor()

    # 查询所有工序信息
    cur.execute("""
        SELECT ps.product_id, ps.seq, ps.name, ps.equip, ps.time_est, ps.sop_text, p.name
          FROM products.process_steps ps
          JOIN products.products p ON p.id = ps.product_id
         WHERE ps.product_id IN (2,3,4)
         ORDER BY ps.product_id, ps.seq
    """)
    steps = cur.fetchall()

    count = 0
    for pid, seq, step_name, equip, time_est, sop_text, prod_name in steps:
        meta = SOP_META.get((pid, seq), {})
        if not meta:
            print(f"  ⚠ 跳过: p{pid}_s{seq}（无数据）")
            continue

        doc_id = f"WJG-{pid:03d}-{seq}"
        html = build_sop_html(
            doc_id=doc_id,
            product_name=prod_name,
            step_name=step_name,
            seq=seq,
            equip=equip,
            time_est=time_est,
            sop_text=sop_text or "",
            params=meta["params"],
            checks=meta["checks"],
            safety=meta["safety"],
        )

        filename = f"p{pid}_s{seq}.html"
        filepath = SOP_DIR / filename
        filepath.write_text(html, encoding="utf-8")
        file_url = f"/uploads/sops/{filename}"

        cur.execute(
            "UPDATE products.process_steps SET sop_file = %s WHERE product_id = %s AND seq = %s",
            (file_url, pid, seq),
        )
        count += 1
        print(f"  ✓ {prod_name} | {seq} {step_name} → {filename}")

    conn.commit()
    cur.close()
    conn.close()

    print(f"\n{'=' * 60}")
    print(f"✅ 已生成 {count} 份 SOP 作业指导书")
    print(f"   存储位置: {SOP_DIR}")
    print(f"   访问示例: http://localhost:8001/uploads/sops/p3_s10.html")
    print("=" * 60)


if __name__ == "__main__":
    main()
