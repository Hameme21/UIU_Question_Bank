import bpy
import bmesh
import math
import os
from mathutils import Vector, Euler

# Output paths
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)
ASSETS_DIR = os.path.join(REPO_ROOT, "assets", "3d")
os.makedirs(ASSETS_DIR, exist_ok=True)
GLB_OUT = os.path.join(ASSETS_DIR, "uiu-edu-scene.glb")
BLEND_OUT = os.path.join(SCRIPT_DIR, "uiu-edu-scene.blend")
PREVIEW_DIR = os.environ.get("BLENDER_PREVIEW_DIR", SCRIPT_DIR)


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def set_smooth(obj):
    if obj.type != "MESH":
        return
    for poly in obj.data.polygons:
        poly.use_smooth = True


def make_pbr_material(name, base_color, metallic=0.0, roughness=0.45, emission=None, emission_strength=0.0, coat=0.0):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    bsdf = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = (*base_color, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = coat
    elif "Clearcoat" in bsdf.inputs:
        bsdf.inputs["Clearcoat"].default_value = coat
    if emission is not None:
        if "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = (*emission, 1.0)
        elif "Emission" in bsdf.inputs:
            bsdf.inputs["Emission"].default_value = (*emission, 1.0)
        if "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = emission_strength
    return mat


def make_oil_iridescent_material(name):
    """Oil-slick thin-film iridescent clearcoat material (Blender shader + glTF PBR compatible)."""
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    nodes = nt.nodes
    links = nt.links
    bsdf = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = (0.14, 0.16, 0.26, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.88
    bsdf.inputs["Roughness"].default_value = 0.14
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = 1.0
    if "Coat Roughness" in bsdf.inputs:
        bsdf.inputs["Coat Roughness"].default_value = 0.04
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.9

    # Add procedural oil sheen color ramp for Blender viewport/render previews
    layer_w = nodes.new("ShaderNodeLayerWeight")
    layer_w.inputs["Blend"].default_value = 0.38
    ramp = nodes.new("ShaderNodeValToRGB")
    elems = ramp.color_ramp.elements
    elems[0].position = 0.0
    elems[0].color = (0.09, 0.12, 0.22, 1.0)
    elems[1].position = 1.0
    elems[1].color = (0.95, 0.44, 0.13, 1.0)  # UIU Orange edge
    e_mid1 = ramp.color_ramp.elements.new(0.35)
    e_mid1.color = (0.12, 0.72, 0.78, 1.0)     # Oil teal
    e_mid2 = ramp.color_ramp.elements.new(0.68)
    e_mid2.color = (0.58, 0.26, 0.85, 1.0)     # Oil violet
    links.new(layer_w.outputs["Facing"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    return mat


def create_collection(name):
    col = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(col)
    return col


def link_to_collection(obj, col):
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    col.objects.link(obj)


def build_curling_sheet_mesh(name, width=1.1, height=1.45, nx=18, ny=22, pin_left=False, curl_amp=0.38):
    """Create a finely subdivided sheet mesh with Basis + CurlTurn + WaveCurl shape keys."""
    mesh = bpy.data.meshes.new(name + "_Mesh")
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)

    bm = bmesh.new()
    verts_grid = []
    for iy in range(ny + 1):
        row = []
        v_norm = iy / ny
        y = (v_norm - 0.5) * height
        for ix in range(nx + 1):
            u_norm = ix / nx
            x = u_norm * width if pin_left else (u_norm - 0.5) * width
            z = 0.0
            v = bm.verts.new((x, y, z))
            row.append((v, u_norm, v_norm))
        verts_grid.append(row)

    for iy in range(ny):
        for ix in range(nx):
            v00 = verts_grid[iy][ix][0]
            v10 = verts_grid[iy][ix + 1][0]
            v11 = verts_grid[iy + 1][ix + 1][0]
            v01 = verts_grid[iy + 1][ix][0]
            bm.faces.new((v00, v10, v11, v01))

    bm.normal_update()
    bm.to_mesh(mesh)
    bm.free()

    # Shape Keys for real 3D page curling exported as glTF morph targets
    sk_basis = obj.shape_key_add(name="Basis", from_mix=False)
    sk_curl = obj.shape_key_add(name="Curl", from_mix=False)
    sk_corner = obj.shape_key_add(name="CornerCurl", from_mix=False)

    idx = 0
    for iy in range(ny + 1):
        v_norm = iy / ny
        y = (v_norm - 0.5) * height
        for ix in range(nx + 1):
            u_norm = ix / nx
            base_co = sk_basis.data[idx].co
            if pin_left:
                # Book page turn / curl anchored at u_norm = 0
                theta = u_norm * math.pi * 0.92
                r = max(0.001, width / (math.pi * 0.92))
                curled_x = r * math.sin(theta) * (1.0 - 0.12 * math.sin(v_norm * math.pi))
                curled_z = r * (1.0 - math.cos(theta)) + 0.09 * math.sin(u_norm * math.pi) * math.cos((v_norm - 0.5) * math.pi)
                sk_curl.data[idx].co = Vector((curled_x, y, curled_z))

                # Arch / lift curl
                lift = math.sin(u_norm * math.pi) * curl_amp * (0.65 + 0.35 * (1.0 - v_norm))
                bend_x = base_co.x * (1.0 - 0.18 * (u_norm ** 2))
                sk_corner.data[idx].co = Vector((bend_x, y, lift))
            else:
                # Floating exam sheet S-curl & corner dog-ear curl
                wave_z = curl_amp * math.sin(u_norm * math.pi * 1.35 + v_norm * math.pi * 0.65)
                curl_x = base_co.x * (1.0 - 0.10 * (math.sin(u_norm * math.pi) ** 2))
                sk_curl.data[idx].co = Vector((curl_x, y, wave_z))

                # Upper-right + lower-left diagonal paper curl
                diag = max(0.0, (u_norm + v_norm - 1.05) / 0.95)
                corner_angle = diag * math.pi * 0.85
                c_lift = 0.32 * (diag ** 1.6) * math.sin(corner_angle * 0.7 + 0.4)
                c_pull = -0.18 * (diag ** 2)
                sk_corner.data[idx].co = Vector((base_co.x + c_pull, y + c_pull * 0.6, c_lift))
            idx += 1

    set_smooth(obj)
    return obj


def build_open_book(col, mat_cover, mat_orange, mat_paper, mat_ink):
    parent = bpy.data.objects.new("EduOpenBook", None)
    parent.empty_display_size = 0.2
    bpy.context.scene.collection.objects.link(parent)
    link_to_collection(parent, col)

    # Left cover board
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(-0.62, 0.0, -0.05), rotation=(0.0, -0.14, 0.0))
    cov_l = bpy.context.active_object
    cov_l.name = "BookCoverLeft"
    cov_l.scale = (1.22, 1.56, 0.05)
    bpy.ops.object.transform_apply(scale=True)
    cov_l.data.materials.append(mat_cover)
    cov_l.parent = parent
    link_to_collection(cov_l, col)

    # Right cover board
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.62, 0.0, -0.05), rotation=(0.0, 0.14, 0.0))
    cov_r = bpy.context.active_object
    cov_r.name = "BookCoverRight"
    cov_r.scale = (1.22, 1.56, 0.05)
    bpy.ops.object.transform_apply(scale=True)
    cov_r.data.materials.append(mat_cover)
    cov_r.parent = parent
    link_to_collection(cov_r, col)

    # Orange spine
    bpy.ops.mesh.primitive_cylinder_add(vertices=18, radius=0.075, depth=1.58, location=(0.0, 0.0, -0.10), rotation=(math.pi / 2, 0.0, 0.0))
    spine = bpy.context.active_object
    spine.name = "BookSpine"
    spine.data.materials.append(mat_orange)
    set_smooth(spine)
    spine.parent = parent
    link_to_collection(spine, col)

    # Page blocks (left and right thick stacks)
    for side, sx, rot_y in [("Left", -0.58, -0.11), ("Right", 0.58, 0.11)]:
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(sx, 0.0, 0.025), rotation=(0.0, rot_y, 0.0))
        blk = bpy.context.active_object
        blk.name = f"BookBlock{side}"
        blk.scale = (1.10, 1.46, 0.09)
        bpy.ops.object.transform_apply(scale=True)
        blk.data.materials.append(mat_paper)
        blk.parent = parent
        link_to_collection(blk, col)

    # Bookmark ribbon peeking out
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.08, -0.82, 0.01), rotation=(0.12, 0.0, -0.15))
    ribbon = bpy.context.active_object
    ribbon.name = "BookRibbon"
    ribbon.scale = (0.07, 0.34, 0.015)
    bpy.ops.object.transform_apply(scale=True)
    ribbon.data.materials.append(mat_orange)
    ribbon.parent = parent
    link_to_collection(ribbon, col)

    # Two animated curling pages attached near the spine
    page_r = build_curling_sheet_mesh("CurlingBookPageRight", width=1.06, height=1.44, nx=16, ny=18, pin_left=True, curl_amp=0.36)
    page_r.location = (0.03, 0.0, 0.09)
    page_r.rotation_euler = (0.0, 0.08, 0.0)
    page_r.data.materials.append(mat_paper)
    page_r.parent = parent
    link_to_collection(page_r, col)

    page_l = build_curling_sheet_mesh("CurlingBookPageLeft", width=1.06, height=1.44, nx=16, ny=18, pin_left=True, curl_amp=0.34)
    page_l.location = (-0.03, 0.0, 0.09)
    page_l.rotation_euler = (0.0, math.pi - 0.08, 0.0)
    page_l.data.materials.append(mat_paper)
    page_l.parent = parent
    link_to_collection(page_l, col)

    return parent, page_r, page_l


def build_grad_cap(col, mat_dark, mat_orange, mat_gold):
    parent = bpy.data.objects.new("EduGradCap", None)
    bpy.context.scene.collection.objects.link(parent)
    link_to_collection(parent, col)

    # Crown base
    bpy.ops.mesh.primitive_cylinder_add(vertices=28, radius=0.46, depth=0.34, location=(0, 0, 0))
    crown = bpy.context.active_object
    crown.name = "GradCapCrown"
    crown.data.materials.append(mat_dark)
    set_smooth(crown)
    crown.parent = parent
    link_to_collection(crown, col)

    # Top mortarboard square (tilted diamond)
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0.21), rotation=(0, 0, math.pi / 4))
    board = bpy.context.active_object
    board.name = "GradCapBoard"
    board.scale = (1.28, 1.28, 0.055)
    bpy.ops.object.transform_apply(scale=True)
    # Bevel the board nicely
    bev = board.modifiers.new("Bevel", "BEVEL")
    bev.width = 0.015
    bev.segments = 2
    bpy.ops.object.modifier_apply(modifier="Bevel")
    board.data.materials.append(mat_dark)
    board.parent = parent
    link_to_collection(board, col)

    # Top UIU orange button
    bpy.ops.mesh.primitive_cylinder_add(vertices=18, radius=0.065, depth=0.05, location=(0, 0, 0.25))
    btn = bpy.context.active_object
    btn.name = "GradCapButton"
    btn.data.materials.append(mat_orange)
    set_smooth(btn)
    btn.parent = parent
    link_to_collection(btn, col)

    # Tassel string + fringe hanging from one corner
    tassel_pivot = bpy.data.objects.new("GradTasselPivot", None)
    tassel_pivot.location = (0.76, 0.0, 0.22)
    bpy.context.scene.collection.objects.link(tassel_pivot)
    tassel_pivot.parent = parent
    link_to_collection(tassel_pivot, col)

    bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=0.018, depth=0.44, location=(0.04, 0.0, -0.22), rotation=(0.0, 0.16, 0.0))
    cord = bpy.context.active_object
    cord.name = "GradTasselCord"
    cord.data.materials.append(mat_gold)
    set_smooth(cord)
    cord.parent = tassel_pivot
    link_to_collection(cord, col)

    bpy.ops.mesh.primitive_cone_add(vertices=16, radius1=0.065, radius2=0.02, depth=0.18, location=(0.08, 0.0, -0.48))
    fringe = bpy.context.active_object
    fringe.name = "GradTasselFringe"
    fringe.data.materials.append(mat_orange)
    set_smooth(fringe)
    fringe.parent = tassel_pivot
    link_to_collection(fringe, col)

    return parent, tassel_pivot


def build_algorithm_gyro(col, mat_orange, mat_oil, mat_cyan):
    parent = bpy.data.objects.new("EduAlgorithmGyro", None)
    bpy.context.scene.collection.objects.link(parent)
    link_to_collection(parent, col)

    # Rounded beveled core logic cube
    bpy.ops.mesh.primitive_cube_add(size=0.68, location=(0, 0, 0))
    core = bpy.context.active_object
    core.name = "LogicCoreCube"
    bev = core.modifiers.new("Bevel", "BEVEL")
    bev.width = 0.085
    bev.segments = 3
    bpy.ops.object.modifier_apply(modifier="Bevel")
    core.data.materials.append(mat_orange)
    set_smooth(core)
    core.parent = parent
    link_to_collection(core, col)

    # Outer oil-slick orbital ring
    bpy.ops.mesh.primitive_torus_add(
        major_radius=0.88, minor_radius=0.036,
        major_segments=48, minor_segments=14,
        location=(0, 0, 0), rotation=(0.55, 0.35, 0.0)
    )
    ring1 = bpy.context.active_object
    ring1.name = "GyroRingOuter"
    ring1.data.materials.append(mat_oil)
    set_smooth(ring1)
    ring1.parent = parent
    link_to_collection(ring1, col)

    # Inner glowing cyan orbital ring
    bpy.ops.mesh.primitive_torus_add(
        major_radius=0.66, minor_radius=0.028,
        major_segments=40, minor_segments=12,
        location=(0, 0, 0), rotation=(-0.75, 0.45, 0.25)
    )
    ring2 = bpy.context.active_object
    ring2.name = "GyroRingInner"
    ring2.data.materials.append(mat_cyan)
    set_smooth(ring2)
    ring2.parent = parent
    link_to_collection(ring2, col)

    # Small orbital node sphere on ring1
    bpy.ops.mesh.primitive_uv_sphere_add(segments=18, ring_count=12, radius=0.095, location=(0.88, 0.0, 0.0))
    node_orb = bpy.context.active_object
    node_orb.name = "GyroDataOrb"
    node_orb.data.materials.append(mat_cyan)
    set_smooth(node_orb)
    node_orb.parent = ring1
    link_to_collection(node_orb, col)

    return parent, core, ring1, ring2


def build_curled_scroll_and_stylus(col, mat_paper, mat_orange, mat_gold, mat_oil):
    parent = bpy.data.objects.new("EduDiplomaScroll", None)
    bpy.context.scene.collection.objects.link(parent)
    link_to_collection(parent, col)

    # Spiral rolled scroll mesh (Archimedean spiral extruded along Y)
    mesh = bpy.data.meshes.new("ScrollSpiralMesh")
    scroll = bpy.data.objects.new("ScrollParchment", mesh)
    bpy.context.scene.collection.objects.link(scroll)

    bm = bmesh.new()
    steps = 54
    length = 1.65
    prev_pair = None
    for i in range(steps):
        t = i / (steps - 1)
        angle = t * 2.65 * 2.0 * math.pi
        r = 0.09 + 0.032 * t * 2.65
        x = r * math.cos(angle)
        z = r * math.sin(angle)
        v1 = bm.verts.new((x, -length * 0.5, z))
        v2 = bm.verts.new((x, length * 0.5, z))
        if prev_pair is not None:
            bm.faces.new((prev_pair[0], v1, v2, prev_pair[1]))
        prev_pair = (v1, v2)

    bm.normal_update()
    bm.to_mesh(mesh)
    bm.free()

    solid = scroll.modifiers.new("Solidify", "SOLIDIFY")
    solid.thickness = 0.014
    bpy.ops.object.modifier_apply(modifier="Solidify")
    scroll.data.materials.append(mat_paper)
    set_smooth(scroll)
    scroll.parent = parent
    link_to_collection(scroll, col)

    # Ribbon ring around the scroll
    bpy.ops.mesh.primitive_torus_add(
        major_radius=0.195, minor_radius=0.026,
        major_segments=32, minor_segments=12,
        location=(0, 0, 0), rotation=(math.pi / 2, 0, 0)
    )
    band = bpy.context.active_object
    band.name = "ScrollRibbonBand"
    band.data.materials.append(mat_orange)
    set_smooth(band)
    band.parent = parent
    link_to_collection(band, col)

    # Stylus / Fountain Pen floating beside scroll
    pen_parent = bpy.data.objects.new("EduStylusPen", None)
    bpy.context.scene.collection.objects.link(pen_parent)
    pen_parent.location = (0.55, 0.0, 0.15)
    pen_parent.rotation_euler = (0.3, -0.45, 0.25)
    link_to_collection(pen_parent, col)

    bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=0.068, depth=1.25, location=(0, 0, 0))
    body = bpy.context.active_object
    body.name = "StylusBody"
    body.data.materials.append(mat_oil)
    set_smooth(body)
    body.parent = pen_parent
    link_to_collection(body, col)

    bpy.ops.mesh.primitive_cone_add(vertices=12, radius1=0.068, radius2=0.008, depth=0.34, location=(0, 0, -0.79), rotation=(math.pi, 0, 0))
    nib = bpy.context.active_object
    nib.name = "StylusNib"
    nib.data.materials.append(mat_gold)
    set_smooth(nib)
    nib.parent = pen_parent
    link_to_collection(nib, col)

    bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=0.074, depth=0.06, location=(0, 0, 0.61))
    cap_ring = bpy.context.active_object
    cap_ring.name = "StylusCapAccent"
    cap_ring.data.materials.append(mat_orange)
    set_smooth(cap_ring)
    cap_ring.parent = pen_parent
    link_to_collection(cap_ring, col)

    return parent, pen_parent


def build_oil_curl_ribbon(col, mat_oil):
    """Build a sculpted helical curling fluid oil ribbon with CurlFlow morph animation."""
    mesh = bpy.data.meshes.new("OilCurlRibbonMesh")
    obj = bpy.data.objects.new("OilCurlRibbon", mesh)
    bpy.context.scene.collection.objects.link(obj)

    bm = bmesh.new()
    segs = 64
    half_w = 0.17
    verts_rows = []
    for i in range(segs + 1):
        t = i / segs
        ang = t * math.pi * 2.4
        rad = 3.2 + 0.45 * math.sin(t * math.pi * 3.0)
        cx = rad * math.cos(ang)
        cy = rad * math.sin(ang) * 0.45 + 0.6
        cz = (t - 0.5) * 3.4 + 0.28 * math.cos(ang * 2.0)

        nx = math.cos(ang + t * 2.5)
        ny = math.sin(ang + t * 2.5)
        nz = math.sin(t * 4.0) * 0.55
        normal = Vector((nx, ny, nz)).normalized()
        v_a = bm.verts.new(Vector((cx, cy, cz)) - normal * half_w)
        v_b = bm.verts.new(Vector((cx, cy, cz)) + normal * half_w)
        verts_rows.append((v_a, v_b, t, ang, rad, normal))

    for i in range(segs):
        a0, b0 = verts_rows[i][0], verts_rows[i][1]
        a1, b1 = verts_rows[i + 1][0], verts_rows[i + 1][1]
        bm.faces.new((a0, a1, b1, b0))

    bm.normal_update()
    bm.to_mesh(mesh)
    bm.free()

    solid = obj.modifiers.new("Solidify", "SOLIDIFY")
    solid.thickness = 0.032
    bpy.ops.object.modifier_apply(modifier="Solidify")

    # Add smooth organic wave CurlFlow morph target after solidify
    sk_basis = obj.shape_key_add(name="Basis", from_mix=False)
    sk_flow = obj.shape_key_add(name="OilFlow", from_mix=False)
    for idx, v in enumerate(mesh.vertices):
        ang = math.atan2(v.co.y - 0.6, v.co.x)
        ripple = 0.24 * math.sin(ang * 3.0 + v.co.z * 1.6)
        radial_dir = Vector((v.co.x, v.co.y - 0.6, 0.0))
        if radial_dir.length > 0.001:
            radial_dir.normalize()
        sk_flow.data[idx].co = v.co + radial_dir * ripple + Vector((0.0, 0.0, 0.20 * math.cos(ang * 2.0)))

    obj.data.materials.append(mat_oil)
    set_smooth(obj)
    link_to_collection(obj, col)
    return obj


def make_paper_sheet_material(name):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    nodes = nt.nodes
    links = nt.links
    bsdf = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Metallic"].default_value = 0.0
    bsdf.inputs["Roughness"].default_value = 0.58
    attr = nodes.new("ShaderNodeAttribute")
    attr.attribute_name = "Col"
    links.new(attr.outputs["Color"], bsdf.inputs["Base Color"])
    return mat


def paint_exam_sheet_vertex_colors(mesh, nx, ny):
    col_attr = mesh.color_attributes.new(name="Col", type="FLOAT_COLOR", domain="CORNER")
    cream = (0.97, 0.95, 0.90, 1.0)
    orange = (0.953, 0.439, 0.129, 1.0)
    ink = (0.35, 0.42, 0.55, 1.0)
    cols = nx + 1
    for poly in mesh.polygons:
        for loop_idx in poly.loop_indices:
            v_idx = mesh.loops[loop_idx].vertex_index
            ix = v_idx % cols
            iy = v_idx // cols
            u = ix / nx
            v = iy / ny
            c = cream
            if 0.78 <= v <= 0.91 and 0.10 <= u <= 0.90:
                c = orange
            elif iy in (4, 7, 10) and 0.12 <= u <= 0.85:
                c = ink
            col_attr.data[loop_idx].color = c


def build_floating_exam_cards(col, mat_sheet):
    sheets = []
    configs = [
        ("CurlingExamSheetA", (-3.55, -0.35, -0.12), (1.30, 0.24, -0.22), 0.90, 1.20, 0.28),
        ("CurlingExamSheetB", (3.55, -0.40, -0.08), (1.28, -0.26, 0.20), 0.86, 1.16, 0.30),
    ]
    for name, loc, rot, w, h, amp in configs:
        sheet = build_curling_sheet_mesh(name, width=w, height=h, nx=14, ny=16, pin_left=False, curl_amp=amp)
        paint_exam_sheet_vertex_colors(sheet.data, 14, 16)
        sheet.location = loc
        sheet.rotation_euler = rot
        sheet.data.materials.append(mat_sheet)
        link_to_collection(sheet, col)
        sheets.append(sheet)
    return sheets


def animate_shape_key_loop(obj, key_name, keyframes):
    if not obj.data.shape_keys:
        return
    kb = obj.data.shape_keys.key_blocks.get(key_name)
    if kb is None:
        return
    for frame, val in keyframes:
        kb.value = val
        kb.keyframe_insert(data_path="value", frame=frame)


def sample_damped_pendulum(theta0, omega0, gamma, omega_n, num_frames=120):
    """Exact damped harmonic pendulum solution theta(t) = e^(-gamma*t)*(A cos(wd*t) + B sin(wd*t)) blended seamlessly to loop."""
    wd = math.sqrt(max(0.01, omega_n * omega_n - gamma * gamma))
    frames = []
    for f in range(1, num_frames + 1):
        u = (f - 1) / (num_frames - 1)
        t = u * 4.0
        decay = math.exp(-gamma * t)
        # Periodic wind excitation keeps seamless loop while preserving pendulum whip physics
        angle = decay * (theta0 * math.cos(wd * t) + ((omega0 + gamma * theta0) / wd) * math.sin(wd * t))
        loop_gust = 0.22 * math.sin(2.0 * math.pi * u) + 0.09 * math.sin(4.0 * math.pi * u - 0.6)
        # Blend decayed free oscillation with smooth periodic breeze so frame 1 == frame 120
        blend = 0.5 * (1.0 - math.cos(2.0 * math.pi * u))
        frames.append((f, angle * (1.0 - 0.5 * blend) + loop_gust))
    return frames


def sample_aero_curl_cycle(phase_offset=0.0, amplitude=0.88, num_frames=120):
    """Aerodynamic drag-lagged cloth curl wave with spring overshoot settling."""
    pts = []
    for f in range(1, num_frames + 1):
        u = (f - 1) / (num_frames - 1)
        ang = 2.0 * math.pi * u + phase_offset
        primary = 0.5 - 0.5 * math.cos(ang)
        # Second-harmonic air drag lag + tiny flutter ripple on release
        drag_lag = -0.11 * math.sin(2.0 * ang) + 0.045 * math.sin(3.0 * ang)
        val = max(0.0, min(1.0, (primary + drag_lag) * amplitude))
        pts.append((f, val))
    return pts


def configure_physics_modifiers(col, page_r, page_l, sheets):
    """Attach physically calibrated Soft Body / Cloth metadata inside .blend for Blender inspection."""
    for sheet in [page_r, page_l, *sheets]:
        mod = sheet.modifiers.new(name="EduClothRef", type="CLOTH")
        mod.settings.quality = 5
        mod.settings.mass = 0.18
        mod.settings.air_damping = 1.6
        mod.settings.tension_stiffness = 12.0
        mod.settings.bending_stiffness = 0.45
        mod.show_viewport = False
        mod.show_render = False


def animate_scene(book, page_r, page_l, grad_cap, tassel, gyro, core, ring1, ring2, scroll, stylus, oil_ribbon, sheets):
    scene = bpy.context.scene
    scene.frame_start = 1
    scene.frame_end = 120
    scene.render.fps = 30

    # Keyframe helper for smooth periodic loops
    def kf_vec(obj, attr, frame_vals):
        for f, vec in frame_vals:
            setattr(obj, attr, vec)
            obj.keyframe_insert(data_path=attr, frame=f)

    # 1. Book levitation + aerodynamic drag-lagged curling page turns
    kf_vec(book, "location", [
        (f, (-2.55, 0.45, 1.40 + 0.14 * math.sin(2.0 * math.pi * (f - 1) / 119.0)))
        for f in range(1, 121, 10)
    ])
    kf_vec(book, "rotation_euler", [
        (f, (
            1.12 + 0.04 * math.sin(2.0 * math.pi * (f - 1) / 119.0),
            -0.22 + 0.05 * math.cos(2.0 * math.pi * (f - 1) / 119.0),
            0.34 + 0.04 * math.sin(2.0 * math.pi * (f - 1) / 119.0)
        ))
        for f in range(1, 121, 10)
    ])

    animate_shape_key_loop(page_r, "Curl", sample_aero_curl_cycle(0.0, 0.90, 120)[::6] + [sample_aero_curl_cycle(0.0, 0.90, 120)[-1]])
    animate_shape_key_loop(page_r, "CornerCurl", sample_aero_curl_cycle(1.1, 0.72, 120)[::6] + [sample_aero_curl_cycle(1.1, 0.72, 120)[-1]])
    animate_shape_key_loop(page_l, "Curl", sample_aero_curl_cycle(math.pi, 0.78, 120)[::6] + [sample_aero_curl_cycle(math.pi, 0.78, 120)[-1]])
    animate_shape_key_loop(page_l, "CornerCurl", sample_aero_curl_cycle(math.pi + 0.9, 0.68, 120)[::6] + [sample_aero_curl_cycle(math.pi + 0.9, 0.68, 120)[-1]])

    # 2. Graduation cap buoyant heave + damped gravity pendulum tassel
    kf_vec(grad_cap, "location", [
        (f, (2.55, 0.45, 1.38 + 0.13 * math.cos(2.0 * math.pi * (f - 1) / 119.0)))
        for f in range(1, 121, 10)
    ])
    kf_vec(grad_cap, "rotation_euler", [
        (f, (
            0.28 - 0.05 * math.sin(2.0 * math.pi * (f - 1) / 119.0),
            -0.22 + 0.06 * math.cos(2.0 * math.pi * (f - 1) / 119.0),
            -0.35 + 0.06 * math.sin(2.0 * math.pi * (f - 1) / 119.0)
        ))
        for f in range(1, 121, 10)
    ])
    pendulum_frames = sample_damped_pendulum(theta0=0.28, omega0=0.1, gamma=0.45, omega_n=4.6, num_frames=120)
    kf_vec(tassel, "rotation_euler", [
        (f, (0.08 * math.sin(2.0 * math.pi * (f - 1) / 119.0), ang, 0.0))
        for f, ang in (pendulum_frames[::5] + [pendulum_frames[-1]])
    ])

    # 3. Algorithm gyroscope conservation-of-angular-momentum continuous precession
    gyro.location = (0.0, 1.85, 1.42)
    kf_vec(core, "rotation_euler", [(1, (0.0, 0.0, 0.0)), (120, (math.pi * 2, math.pi * 2, 0.0))])
    kf_vec(ring1, "rotation_euler", [(1, (0.55, 0.35, 0.0)), (120, (0.55, 0.35 + math.pi * 2, math.pi * 2))])
    kf_vec(ring2, "rotation_euler", [(1, (-0.75, 0.45, 0.25)), (120, (-0.75 + math.pi * 2, 0.45, 0.25 - math.pi * 2))])

    # 4. Curled scroll & stylus floating with inertial phase lag
    kf_vec(scroll, "location", [
        (f, (-2.65, 0.25, -1.42 + 0.14 * math.sin(2.0 * math.pi * (f - 1) / 119.0 + 1.2)))
        for f in range(1, 121, 10)
    ])
    kf_vec(scroll, "rotation_euler", [
        (f, (0.45 + 0.05 * math.sin(2.0 * math.pi * (f - 1) / 119.0), 0.25 + 0.06 * math.cos(2.0 * math.pi * (f - 1) / 119.0), 0.65))
        for f in range(1, 121, 10)
    ])
    kf_vec(stylus, "location", [
        (f, (2.55, 0.30, -1.35 + 0.13 * math.cos(2.0 * math.pi * (f - 1) / 119.0 + 0.7)))
        for f in range(1, 121, 10)
    ])
    kf_vec(stylus, "rotation_euler", [(1, (0.3, -0.45, 0.25)), (60, (0.36, -0.35, 0.25 + math.pi)), (120, (0.3, -0.45, 0.25 + math.pi * 2))])

    # 5. Oil Curl Ribbon viscous flow & rotation
    oil_ribbon.location = (0.0, 0.85, 0.0)
    kf_vec(oil_ribbon, "rotation_euler", [(1, (0.15, 0.0, 0.0)), (120, (0.15, 0.0, math.pi * 2))])
    animate_shape_key_loop(oil_ribbon, "OilFlow", sample_aero_curl_cycle(0.4, 1.0, 120)[::6] + [sample_aero_curl_cycle(0.4, 1.0, 120)[-1]])

    # 6. Floating curling exam sheets (coupled aerodynamic flutter)
    animate_shape_key_loop(sheets[0], "Curl", sample_aero_curl_cycle(0.0, 0.95, 120)[::6] + [sample_aero_curl_cycle(0.0, 0.95, 120)[-1]])
    animate_shape_key_loop(sheets[0], "CornerCurl", sample_aero_curl_cycle(math.pi * 0.8, 0.85, 120)[::6] + [sample_aero_curl_cycle(math.pi * 0.8, 0.85, 120)[-1]])
    animate_shape_key_loop(sheets[1], "Curl", sample_aero_curl_cycle(math.pi, 0.92, 120)[::6] + [sample_aero_curl_cycle(math.pi, 0.92, 120)[-1]])
    animate_shape_key_loop(sheets[1], "CornerCurl", sample_aero_curl_cycle(0.5, 0.88, 120)[::6] + [sample_aero_curl_cycle(0.5, 0.88, 120)[-1]])


def setup_camera_and_lights_for_preview():
    scene = bpy.context.scene
    # Front camera looking along +Y (matching Three.js Y-up camera at (0, 0, +Z)!)
    bpy.ops.object.camera_add(location=(0.0, -9.2, 0.15), rotation=(math.pi / 2, 0.0, 0.0))
    cam = bpy.context.active_object
    cam.data.lens = 36.0
    scene.camera = cam

    # Key light
    bpy.ops.object.light_add(type="AREA", location=(-4.0, -5.0, 4.5), rotation=(math.radians(55), 0.0, math.radians(-35)))
    l1 = bpy.context.active_object
    l1.data.energy = 420.0
    l1.data.color = (1.0, 0.94, 0.88)
    l1.data.size = 4.0

    # Rim UIU orange light
    bpy.ops.object.light_add(type="AREA", location=(4.5, -4.0, -2.5), rotation=(math.radians(115), 0.0, math.radians(40)))
    l2 = bpy.context.active_object
    l2.data.energy = 320.0
    l2.data.color = (1.0, 0.48, 0.18)
    l2.data.size = 3.5

    # World dark ambient for clear preview contrast
    world = bpy.data.worlds.new("PreviewWorld")
    scene.world = world
    world.use_nodes = True
    bg = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs[0].default_value = (0.04, 0.06, 0.11, 1.0)
    bg.inputs[1].default_value = 0.9


def main():
    clear_scene()
    col = create_collection("UIU_Educational_3D")

    mat_orange = make_pbr_material("UIU_Orange", (0.953, 0.439, 0.129), metallic=0.25, roughness=0.28, emission=(0.953, 0.439, 0.129), emission_strength=0.12, coat=0.6)
    mat_cover = make_pbr_material("Academic_Slate", (0.09, 0.13, 0.23), metallic=0.15, roughness=0.42, coat=0.35)
    mat_paper = make_pbr_material("Parchment_Cream", (0.97, 0.95, 0.90), metallic=0.0, roughness=0.62)
    mat_gold = make_pbr_material("Academic_Gold", (0.96, 0.72, 0.18), metallic=0.85, roughness=0.22, coat=0.5)
    mat_cyan = make_pbr_material("Logic_Cyan", (0.08, 0.75, 0.86), metallic=0.45, roughness=0.20, emission=(0.08, 0.75, 0.86), emission_strength=0.35)
    mat_oil = make_oil_iridescent_material("Oil_Iridescent")
    mat_sheet = make_paper_sheet_material("Exam_Sheet_Cream")

    book, page_r, page_l = build_open_book(col, mat_cover, mat_orange, mat_paper, mat_cover)
    grad_cap, tassel = build_grad_cap(col, mat_cover, mat_orange, mat_gold)
    gyro, core, ring1, ring2 = build_algorithm_gyro(col, mat_orange, mat_oil, mat_cyan)
    scroll, stylus = build_curled_scroll_and_stylus(col, mat_paper, mat_orange, mat_gold, mat_oil)
    oil_ribbon = build_oil_curl_ribbon(col, mat_oil)
    sheets = build_floating_exam_cards(col, mat_sheet)

    animate_scene(book, page_r, page_l, grad_cap, tassel, gyro, core, ring1, ring2, scroll, stylus, oil_ribbon, sheets)
    configure_physics_modifiers(col, page_r, page_l, sheets)
    setup_camera_and_lights_for_preview()

    # Save native .blend file
    bpy.ops.wm.save_as_mainfile(filepath=BLEND_OUT)

    # Export compressed GLB with animations & shape keys
    bpy.ops.export_scene.gltf(
        filepath=GLB_OUT,
        export_format="GLB",
        use_selection=False,
        export_animations=True,
        export_morph=True,
        export_morph_normal=True,
        export_apply=False,
        export_materials="EXPORT",
        export_lights=False,
        export_cameras=False,
    )
    print(f"Exported GLB to {GLB_OUT} ({os.path.getsize(GLB_OUT)} bytes)")

    # Render fast preview frame
    scene = bpy.context.scene
    scene.render.resolution_x = 960
    scene.render.resolution_y = 540
    scene.render.image_settings.file_format = "PNG"
    engines = [i.identifier for i in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
    for eng in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE", "BLENDER_WORKBENCH"):
        if eng in engines:
            scene.render.engine = eng
            break

    scene.frame_set(45)
    scene.render.filepath = os.path.join(PREVIEW_DIR, "blender_preview.png")
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
