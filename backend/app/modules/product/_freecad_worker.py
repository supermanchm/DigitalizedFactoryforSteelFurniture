"""FreeCAD 无头 worker：STEP → STL 网格化。

用法: /path/to/freecad_python _freecad_worker.py <step_path> <output_dir>
"""
import sys
import os

FREECAD_LIB = os.environ.get("FREECAD_LIB", "/Applications/FreeCAD.app/Contents/Resources/lib")
if FREECAD_LIB not in sys.path:
    sys.path.insert(0, FREECAD_LIB)

import FreeCAD
import Mesh
import Import


def main():
    if len(sys.argv) < 3:
        print("用法: _freecad_worker.py <step_path> <output_dir>", file=sys.stderr)
        sys.exit(1)

    step_path = sys.argv[1]
    out_dir = sys.argv[2]
    step_name = os.path.splitext(os.path.basename(step_path))[0]

    os.makedirs(out_dir, exist_ok=True)

    doc = FreeCAD.newDocument("Convert")
    try:
        Import.insert(step_path, doc.Name)
        doc.recompute()

        objects = []
        for o in doc.Objects:
            if hasattr(o, 'Shape') and o.Shape is not None and not o.Shape.isNull():
                objects.append(o)

        if not objects:
            print("ERROR: No valid shapes found in STEP file", file=sys.stderr)
            sys.exit(1)

        stl_path = os.path.join(out_dir, f"{step_name}.stl")
        Mesh.export(objects, stl_path)
        print(f"STL exported: {stl_path}")

    finally:
        FreeCAD.closeDocument(doc.Name)


if __name__ == '__main__':
    main()
