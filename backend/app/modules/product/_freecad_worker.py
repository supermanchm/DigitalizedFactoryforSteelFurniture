"""FreeCAD 无头 worker：STEP → STL 网格化。

用法:
  普通模式: /path/to/freecad_python _freecad_worker.py <step_path> <output_dir>
  装配体模式: /path/to/freecad_python _freecad_worker.py <step_path> <output_dir> --assembly
"""
import json
import os
import re
import sys

FREECAD_LIB = os.environ.get("FREECAD_LIB", "/Applications/FreeCAD.app/Contents/Resources/lib")
if FREECAD_LIB not in sys.path:
    sys.path.insert(0, FREECAD_LIB)

import FreeCAD
import Import
import Mesh


def _safe_filename(label):
    """将零件标签转为安全的文件名片段。"""
    return re.sub(r'[^\w\-.]', '_', label)[:80]


def _base_label(label):
    """去除 FreeCAD 为重复实例自动追加的数字后缀，获取零件基础名称。

    FreeCAD 对同名对象追加 001、002… 后缀，例如:
      BottomPanel, BottomPanel001, BottomPanel002
      FrontPanel_1, FrontPanel_001, FrontPanel_002
    """
    return re.sub(r'[_]?\d+$', '', label) or label


def _collect_shapes(doc):
    """收集文档中所有有效 Shape 的对象。"""
    objects = []
    for o in doc.Objects:
        if hasattr(o, 'Shape') and o.Shape is not None and not o.Shape.isNull():
            objects.append(o)
    return objects


def main():
    if len(sys.argv) < 3:
        print("用法: _freecad_worker.py <step_path> <output_dir> [--assembly]", file=sys.stderr)
        sys.exit(1)

    step_path = sys.argv[1]
    out_dir = sys.argv[2]
    assembly_mode = "--assembly" in sys.argv

    step_name = os.path.splitext(os.path.basename(step_path))[0]
    os.makedirs(out_dir, exist_ok=True)

    doc = FreeCAD.newDocument("Convert")
    try:
        Import.insert(step_path, doc.Name)
        doc.recompute()

        objects = _collect_shapes(doc)
        if not objects:
            print("ERROR: No valid shapes found in STEP file", file=sys.stderr)
            sys.exit(1)

        # 整体 STL（两种模式都需要）
        stl_path = os.path.join(out_dir, f"{step_name}.stl")
        Mesh.export(objects, stl_path)
        print(f"STL exported: {stl_path}")

        if assembly_mode and len(objects) > 1:
            # 按基础标签分组去重，只保留每种零件的第一个实例
            groups = {}
            skipped = []
            for obj in objects:
                label = obj.Label or "Part"
                base = _base_label(label)

                # 过滤：跳过装配体容器（根节点 / 成品总成）
                if 'assembly' in base.lower():
                    skipped.append(f"{label} (assembly)")
                    continue

                # 过滤：跳过包含多个 Solid 的 Compound（合体/柜体等成品，不是单独零件）
                try:
                    solids_count = len(obj.Shape.Solids)
                except Exception:
                    solids_count = 0
                if solids_count > 1:
                    skipped.append(f"{label} (compound, {solids_count} solids)")
                    continue

                # 过滤：跳过非实体几何（边线、折弯线、辅助草图等体积为零的对象）
                try:
                    vol = obj.Shape.Volume
                except Exception:
                    vol = 0
                if vol < 1.0:
                    skipped.append(f"{label} (vol={vol:.2f})")
                    continue

                if base not in groups:
                    groups[base] = {"representative": obj, "count": 0}
                groups[base]["count"] += 1

            if skipped:
                print(f"Skipped {len(skipped)} objects: {', '.join(skipped)}")

            manifest = []
            for idx, (base, info) in enumerate(groups.items()):
                safe = _safe_filename(base)
                part_stl = os.path.join(out_dir, f"part_{idx}_{safe}.stl")
                Mesh.export([info["representative"]], part_stl)
                manifest.append({
                    "index": idx,
                    "label": base,
                    "stl_file": os.path.basename(part_stl),
                    "qty": info["count"],
                })
                print(f"Part STL exported: {part_stl} (x{info['count']})")

            manifest_path = os.path.join(out_dir, "manifest.json")
            with open(manifest_path, 'w', encoding='utf-8') as f:
                json.dump(manifest, f, ensure_ascii=False)
            print(f"Manifest exported: {manifest_path} ({len(manifest)} unique parts)")

    finally:
        FreeCAD.closeDocument(doc.Name)


if __name__ == '__main__':
    main()
