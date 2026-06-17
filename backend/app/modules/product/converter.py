"""STEP 文件转换管道：.step → .glb + .png 缩略图 + 2D 工程图。

阶段 1：FreeCAD 无头网格化（STEP→STL）
阶段 2：trimesh 格式封装（STL→GLB）
阶段 3：numpy+Pillow 等轴测缩略图渲染
阶段 4：numpy+Pillow 正交多视图 2D 工程图渲染

所有阶段均通过 asyncio.to_thread/subprocess 执行，不阻塞事件循环。
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import tempfile
import uuid
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger("product.converter")

_FREECAD_PYTHON = "/Applications/FreeCAD.app/Contents/Resources/bin/python"
_FREECAD_LIB = "/Applications/FreeCAD.app/Contents/Resources/lib"
_WORKER_SCRIPT = os.path.join(os.path.dirname(__file__), "_freecad_worker.py")


async def convert_step_to_glb_and_thumbnail(
    step_data: bytes,
    step_filename: str = "",
) -> tuple[bytes, bytes, bytes]:
    """将 .step 字节流转换为 .glb、.png 缩略图和 2D 工程图。

    Returns:
        (glb_data, thumbnail_data, drawing_data)
    """
    work_dir = os.path.join(tempfile.gettempdir(), f"steel_conv_{uuid.uuid4().hex[:8]}")
    os.makedirs(work_dir, exist_ok=True)

    step_name = Path(step_filename).stem if step_filename else "model"
    step_path = os.path.join(work_dir, f"{step_name}.step")

    try:
        with open(step_path, 'wb') as f:
            f.write(step_data)

        # ----- 阶段 1：FreeCAD STEP→STL -----
        logger.info("FreeCAD 转换开始: %s（%.1f KB）", step_filename, len(step_data) / 1024)
        stl_path = await _run_freecad_step_to_stl(step_path, work_dir)
        logger.info("FreeCAD STL 导出完成: %s", stl_path)

        # ----- 阶段 2：trimesh STL→GLB -----
        logger.info("trimesh STL→GLB 开始: %s", step_filename)
        glb_data = await _stl_to_glb(stl_path)

        # ----- 阶段 3：numpy+Pillow 等轴测缩略图 -----
        logger.info("缩略图渲染开始: %s", step_filename)
        thumbnail_data = await _render_thumbnail(stl_path)

        # ----- 阶段 4：numpy+Pillow 正交多视图 2D 工程图 -----
        logger.info("2D 工程图渲染开始: %s", step_filename)
        drawing_data = await _render_orthographic_drawing(stl_path, step_filename)

        logger.info(
            "转换管道完成: %s → GLB %.0f KB, PNG %.0f KB, 2D %.0f KB",
            step_filename, len(glb_data) / 1024, len(thumbnail_data) / 1024, len(drawing_data) / 1024,
        )
        return glb_data, thumbnail_data, drawing_data

    finally:
        for fn in os.listdir(work_dir):
            try:
                os.unlink(os.path.join(work_dir, fn))
            except OSError:
                pass
        try:
            os.rmdir(work_dir)
        except OSError:
            pass


async def _run_freecad_step_to_stl(step_path: str, work_dir: str, assembly: bool = False) -> str:
    """阶段 1：调用 FreeCAD 无头 Python 将 STEP 转为 STL。"""
    cmd = [_FREECAD_PYTHON, _WORKER_SCRIPT, step_path, work_dir]
    if assembly:
        cmd.append("--assembly")
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=120)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise RuntimeError("FreeCAD 转换超时（>120s）")

    if proc.returncode != 0:
        err_msg = stderr.decode() if stderr else stdout.decode()
        raise RuntimeError(f"FreeCAD 转换失败: {err_msg}")

    out = stdout.decode()
    stl_path = ""
    for line in out.splitlines():
        if "STL exported:" in line:
            stl_path = line.split("STL exported:")[-1].strip()
            break

    if not stl_path or not os.path.exists(stl_path):
        stl_path = os.path.join(work_dir, f"{Path(step_path).stem}.stl")

    if not os.path.exists(stl_path):
        raise RuntimeError(f"FreeCAD 未生成 STL 文件: {out[:500]}")

    return stl_path


async def _stl_to_glb(stl_path: str) -> bytes:
    """阶段 2：用 trimesh 将 STL 网格转为 .glb。"""

    def _convert():
        import trimesh
        mesh = trimesh.load(stl_path)

        if isinstance(mesh, trimesh.Scene):
            mesh = mesh.dump(concatenate=True)

        if mesh is None or (hasattr(mesh, 'vertices') and len(mesh.vertices) == 0):
            raise RuntimeError("转换后的网格为空")

        mesh.fix_normals()
        # 确保顶点法线已计算（GLB 导出需要，否则前端 PBR 材质渲染为黑色）
        _ = mesh.vertex_normals
        return mesh.export(file_type='glb')

    return await asyncio.to_thread(_convert)


async def _render_thumbnail(stl_path: str, size: int = 400) -> bytes:
    """阶段 3：用 numpy+Pillow 渲染等轴测 flat-shaded 缩略图。"""

    def _render():
        import trimesh
        import io

        mesh = trimesh.load(stl_path)
        if isinstance(mesh, trimesh.Scene):
            mesh = mesh.dump(concatenate=True)

        verts = mesh.vertices.copy()
        faces = mesh.faces

        center = (mesh.bounds[0] + mesh.bounds[1]) / 2
        verts = verts - center
        scale = size * 0.38 / max(mesh.extents)

        theta_y = np.radians(45)
        theta_x = np.radians(35.264)
        Ry = np.array([
            [np.cos(theta_y), 0, np.sin(theta_y)],
            [0, 1, 0],
            [-np.sin(theta_y), 0, np.cos(theta_y)],
        ])
        Rx = np.array([
            [1, 0, 0],
            [0, np.cos(theta_x), -np.sin(theta_x)],
            [0, np.sin(theta_x), np.cos(theta_x)],
        ])
        R = Rx @ Ry
        projected = verts @ R.T
        px = (projected[:, 0] * scale + size / 2).astype(int)
        py = (-projected[:, 1] * scale + size / 2).astype(int)
        pz = projected[:, 2]

        light_dir = np.array([0.577, 0.577, 0.577])
        face_normals = mesh.face_normals
        brightness = np.dot(face_normals, light_dir)
        brightness = np.clip(brightness, -1, 1)

        base_color = np.array([79, 70, 229])
        dark_color = np.array([49, 46, 129])
        light_color = np.array([165, 180, 252])

        face_centers_z = np.mean(pz[faces], axis=1)
        sorted_idx = np.argsort(face_centers_z)[::-1]

        img = Image.new('RGB', (size, size), (248, 250, 252))
        draw = ImageDraw.Draw(img)

        for i in sorted_idx:
            f = faces[i]
            b = brightness[i]

            if b >= 0:
                t = float(b)
                color = tuple(np.clip(base_color * t + light_color * (1 - t), 0, 255).astype(np.uint8))
            else:
                t = float(-b)
                color = tuple(np.clip(base_color * (1 - t) + dark_color * t, 0, 255).astype(np.uint8))

            tri_pts = [(int(px[f[0]]), int(py[f[0]])),
                       (int(px[f[1]]), int(py[f[1]])),
                       (int(px[f[2]]), int(py[f[2]]))]

            if len(set(tri_pts)) < 3:
                continue

            try:
                draw.polygon(tri_pts, fill=color, outline=color)
            except (ValueError, TypeError):
                continue

        buf = io.BytesIO()
        img.save(buf, format='PNG', optimize=True)
        return buf.getvalue()

    return await asyncio.to_thread(_render)


async def _render_orthographic_drawing(stl_path: str, step_filename: str = "", canvas_size: int = 1000) -> bytes:
    """阶段 4：渲染正交多视图 2D 工程图（前/顶/右/等轴测 四视图布局）。

    布局：
      ┌──────────┬──────────┐
      │  主视图   │  右视图   │
      │  (front) │ (right)  │
      ├──────────┼──────────┤
      │  俯视图   │  等轴测   │
      │  (top)   │ (iso)    │
      └──────────┴──────────┘
    """

    def _render():
        import trimesh
        import io
        import json as _json

        mesh = trimesh.load(stl_path)
        if isinstance(mesh, trimesh.Scene):
            mesh = mesh.dump(concatenate=True)

        verts = mesh.vertices.copy()
        faces = mesh.faces

        center = (mesh.bounds[0] + mesh.bounds[1]) / 2
        verts = verts - center
        max_extent = max(mesh.extents)
        view_size = canvas_size // 2

        # 四个视图的投影矩阵（正交投影，观察方向）
        views = {
            "front": {"R": np.eye(3), "label": "主视图 FRONT"},
            "right": {"R": np.array([[0, 0, -1], [0, 1, 0], [1, 0, 0]]), "label": "右视图 RIGHT"},
            "top":   {"R": np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]]), "label": "俯视图 TOP"},
            "iso":   {"R": None, "label": "等轴测 ISO"},
        }

        # 等轴测旋转矩阵
        theta_y = np.radians(45)
        theta_x = np.radians(35.264)
        Ry = np.array([
            [np.cos(theta_y), 0, np.sin(theta_y)],
            [0, 1, 0],
            [-np.sin(theta_y), 0, np.cos(theta_y)],
        ])
        Rx = np.array([
            [1, 0, 0],
            [0, np.cos(theta_x), -np.sin(theta_x)],
            [0, np.sin(theta_x), np.cos(theta_x)],
        ])
        views["iso"]["R"] = Rx @ Ry

        # 光照
        light_dir = np.array([0.577, 0.577, 0.577])
        face_normals = mesh.face_normals

        # 色板：工业蓝灰
        base_color = np.array([75, 85, 99])
        dark_color = np.array([45, 50, 60])
        light_color = np.array([180, 190, 200])

        img = Image.new('RGB', (canvas_size, canvas_size), (255, 255, 255))
        draw = ImageDraw.Draw(img)

        view_positions = {
            "front": (0, 0),
            "right": (view_size, 0),
            "top": (0, view_size),
            "iso": (view_size, view_size),
        }

        for view_key, view_cfg in views.items():
            ox, oy = view_positions[view_key]
            R_view = view_cfg["R"]

            # 正交投影（忽略 Z 深度）
            projected = verts @ R_view.T
            scale = view_size * 0.42 / max_extent
            vx = (projected[:, 0] * scale + view_size / 2).astype(int) + ox
            vy = (-projected[:, 1] * scale + view_size / 2).astype(int) + oy
            vz = projected[:, 2]

            # 光照计算
            normal_light = face_normals @ light_dir
            normal_light = np.clip(normal_light, -1, 1)

            # 深度排序
            face_depths = np.mean(vz[faces], axis=1)
            sorted_idx = np.argsort(face_depths)[::-1]

            for i in sorted_idx:
                f = faces[i]
                b = normal_light[i]

                if b >= 0:
                    t = float(b)
                    color = tuple(np.clip(base_color * t + light_color * (1 - t), 0, 255).astype(np.uint8))
                else:
                    t = float(-b)
                    color = tuple(np.clip(base_color * (1 - t) + dark_color * t, 0, 255).astype(np.uint8))

                tri_pts = [(int(vx[f[0]]), int(vy[f[0]])),
                           (int(vx[f[1]]), int(vy[f[1]])),
                           (int(vx[f[2]]), int(vy[f[2]]))]

                if len(set(tri_pts)) < 3:
                    continue

                try:
                    draw.polygon(tri_pts, fill=color, outline=color)
                except (ValueError, TypeError):
                    continue

            # 边框
            draw.rectangle([ox, oy, ox + view_size - 1, oy + view_size - 1], outline=(180, 185, 195), width=2)
            # 标签
            draw.text((ox + 8, oy + 6), view_cfg["label"], fill=(120, 128, 140))

        # 标题栏
        title_bar_y = canvas_size - 28
        draw.rectangle([0, title_bar_y, canvas_size, canvas_size], fill=(245, 247, 250))
        draw.line([(0, title_bar_y), (canvas_size, title_bar_y)], fill=(200, 205, 210), width=1)
        product_name = Path(step_filename).stem if step_filename else "产品工程图"
        draw.text((12, title_bar_y + 7), product_name, fill=(60, 65, 75))
        draw.text((canvas_size - 160, title_bar_y + 7), "单位: mm | 比例: 1:5", fill=(140, 145, 155))

        buf = io.BytesIO()
        img.save(buf, format='PNG', optimize=True)
        return buf.getvalue()

    return await asyncio.to_thread(_render)


async def _generate_exploded_views(
    work_dir: str, manifest: list[dict], step_filename: str, factor: float = 0.5,
) -> tuple[bytes | None, bytes | None]:
    """从逐零件 STL 生成 3D 爆炸 GLB 和 2D 爆炸工程图。"""

    def _build():
        import trimesh

        meshes = []
        centers = []
        for entry in manifest:
            stl_path = os.path.join(work_dir, entry["stl_file"])
            if not os.path.exists(stl_path):
                continue
            mesh = trimesh.load(stl_path)
            if isinstance(mesh, trimesh.Scene):
                mesh = mesh.dump(concatenate=True)
            if mesh is None or len(mesh.vertices) == 0:
                continue
            center = (mesh.bounds[0] + mesh.bounds[1]) / 2.0
            meshes.append(mesh)
            centers.append(center)

        if len(meshes) < 2:
            return None, None

        centers_arr = np.array(centers)
        centroid = centers_arr.mean(axis=0)

        combined_all = trimesh.util.concatenate(meshes)
        max_dim = combined_all.bounding_box.extents.max()

        exploded = []
        for mesh, center in zip(meshes, centers):
            direction = center - centroid
            dist = np.linalg.norm(direction)
            if dist > 0.001:
                direction = direction / dist
            else:
                direction = np.array([0.0, 0.0, 0.0])
            offset = direction * factor * max_dim
            displaced = mesh.copy()
            displaced.apply_translation(offset)
            exploded.append(displaced)

        exploded_mesh = trimesh.util.concatenate(exploded)
        exploded_mesh.fix_normals()
        _ = exploded_mesh.vertex_normals
        glb_bytes = exploded_mesh.export(file_type='glb')

        exploded_stl = os.path.join(work_dir, "_exploded.stl")
        exploded_mesh.export(exploded_stl)
        return glb_bytes, exploded_stl

    result = await asyncio.to_thread(_build)
    if result is None or result[0] is None:
        return None, None

    glb_bytes, exploded_stl = result
    drawing_bytes = await _render_orthographic_drawing(exploded_stl, f"{step_filename}")
    return glb_bytes, drawing_bytes


async def convert_step_assembly(
    step_data: bytes,
    step_filename: str = "",
) -> tuple[bytes, bytes, bytes, list[dict]]:
    """将 .step 字节流转换为整体资产 + 爆炸视图 + 逐零件资产。

    Returns:
        (glb_data, thumbnail_data, drawing_data, exploded_glb_data, exploded_drawing_data, parts_list)
    """
    work_dir = os.path.join(tempfile.gettempdir(), f"steel_asm_{uuid.uuid4().hex[:8]}")
    os.makedirs(work_dir, exist_ok=True)

    step_name = Path(step_filename).stem if step_filename else "model"
    step_path = os.path.join(work_dir, f"{step_name}.step")

    try:
        with open(step_path, 'wb') as f:
            f.write(step_data)

        # 阶段 1：FreeCAD STEP→STL（装配体模式）
        logger.info("FreeCAD 装配体转换开始: %s（%.1f KB）", step_filename, len(step_data) / 1024)
        stl_path = await _run_freecad_step_to_stl(step_path, work_dir, assembly=True)
        logger.info("FreeCAD STL 导出完成: %s", stl_path)

        # 阶段 2-4：整体资产
        logger.info("整体资产转换开始: %s", step_filename)
        glb_data = await _stl_to_glb(stl_path)
        thumbnail_data = await _render_thumbnail(stl_path)
        drawing_data = await _render_orthographic_drawing(stl_path, step_filename)

        # 阶段 5：逐零件资产（如果 manifest 存在）
        parts_list: list[dict] = []
        manifest_path = os.path.join(work_dir, "manifest.json")
        if os.path.exists(manifest_path):
            with open(manifest_path, 'r', encoding='utf-8') as f:
                manifest = json.load(f)

            logger.info("发现 %d 个零件，开始逐零件转换", len(manifest))

            async def _convert_part(entry: dict) -> dict | None:
                part_stl = os.path.join(work_dir, entry["stl_file"])
                if not os.path.exists(part_stl):
                    return None
                part_glb = await _stl_to_glb(part_stl)
                part_thumb = await _render_thumbnail(part_stl, size=300)
                part_drawing = await _render_orthographic_drawing(part_stl, entry["label"], canvas_size=800)
                return {
                    "label": entry["label"],
                    "qty": entry.get("qty", 1),
                    "glb_data": part_glb,
                    "thumbnail_data": part_thumb,
                    "drawing_data": part_drawing,
                }

            results = await asyncio.gather(
                *[_convert_part(entry) for entry in manifest],
                return_exceptions=True,
            )
            for r in results:
                if isinstance(r, dict) and r is not None:
                    parts_list.append(r)
                elif isinstance(r, Exception):
                    logger.warning("零件转换失败: %s", r)

        # 阶段 6：爆炸视图（3D GLB + 2D 工程图）
        exploded_glb_data = None
        exploded_drawing_data = None
        if os.path.exists(manifest_path) and len(manifest) >= 2:
            logger.info("爆炸视图生成开始: %d 个零件", len(manifest))
            exploded_glb_data, exploded_drawing_data = await _generate_exploded_views(
                work_dir, manifest, step_filename,
            )
            if exploded_glb_data:
                logger.info(
                    "爆炸视图生成完成: 3D %.0f KB, 2D %.0f KB",
                    len(exploded_glb_data) / 1024,
                    len(exploded_drawing_data) / 1024 if exploded_drawing_data else 0,
                )

        logger.info(
            "装配体转换完成: %s → GLB %.0f KB, PNG %.0f KB, 2D %.0f KB, 零件 %d 个",
            step_filename,
            len(glb_data) / 1024,
            len(thumbnail_data) / 1024,
            len(drawing_data) / 1024,
            len(parts_list),
        )
        return glb_data, thumbnail_data, drawing_data, exploded_glb_data, exploded_drawing_data, parts_list

    finally:
        for fn in os.listdir(work_dir):
            try:
                os.unlink(os.path.join(work_dir, fn))
            except OSError:
                pass
        try:
            os.rmdir(work_dir)
        except OSError:
            pass
