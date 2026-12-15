"""Engine-neutral residue callouts for saved PLIP report figures."""

from ..figure_drawing import gap, image_font, pixels, pymol_color, stroke as line_width, text
from ..figure_theme import Common, Contact, Scene


def round_contact_label_backgrounds(rendered, unlabeled, callouts, *, paired_palette=False):
    """Replace ray-traced rectangular callouts with foreground rounded badges.

    Draw foreground leaders and badges on the clean molecular render so
    native label pixels cannot show through around a badge.
    """
    from pathlib import Path
    from PIL import Image, ImageDraw, PngImagePlugin

    with Image.open(rendered) as original, Image.open(unlabeled) as base:
        mode, dpi = original.mode, original.info.get('dpi')
        if original.size != base.size:
            raise ValueError('Label-free render does not match the labeled image')
        picture = base.convert('RGBA')
    width, height = picture.size
    font = image_font(Contact.label_size, bold=True)
    px, py = map(gap, Contact.badge_padding)
    draw = ImageDraw.Draw(picture)
    badges = []
    for row in callouts:
        x, y = row['screen_point'][:2]
        cx, cy = (x + 1) * width / 2, (1 - y) * height / 2
        label = row['label']
        text_box = draw.textbbox((0, 0), label, font=font)
        glyphs = Image.new('L', (text_box[2] - text_box[0], text_box[3] - text_box[1]))
        ImageDraw.Draw(glyphs).text((-text_box[0], -text_box[1]), label, font=font, fill=255)
        ink = glyphs.getbbox()
        if ink is not None:
            glyphs = glyphs.crop(ink)
        text_width, text_height = glyphs.size
        left = round(cx - (text_width - 1) / 2) - px
        top = round(cy - (text_height - 1) / 2) - py
        rect = (left, top, left + text_width + 2 * px - 1, top + text_height + 2 * py - 1)
        # Balance the text by its visible ink. Descenders can extend the
        # measured bounds below the main body without adding much visual weight.
        row_weights = glyphs.resize((1, text_height), Image.Resampling.BOX).tobytes()
        ink_weight = sum(row_weights)
        vertical_adjustment = 0
        if ink_weight:
            ink_center = sum(y * weight for y, weight in enumerate(row_weights)) / ink_weight
            vertical_adjustment = round((text_height - 1) / 2 - ink_center)
            vertical_adjustment = max(-4, min(4, vertical_adjustment))
        badges.append((row, cx, cy, rect, glyphs, vertical_adjustment))
    if any(row.get('anchor_screen_point') is not None for row, *_ in badges):
        # Supersample the overlay alone, leaving the ray-traced scene untouched.
        scale = 3
        leaders = Image.new('RGBA', (width * scale, height * scale))
        leader_draw = ImageDraw.Draw(leaders)
        stroke = pixels(max(2, width * Contact.leader_width)) * scale
        for row, cx, cy, *_ in badges:
            anchor = row.get('anchor_screen_point')
            if anchor is None:
                continue
            ax = (anchor[0] + 1) * width * scale / 2
            ay = (1 - anchor[1]) * height * scale / 2
            points = [(cx * scale, cy * scale), (ax, ay)]
            leader_draw.line(points, fill=Common.background, width=stroke + max(2 * scale, stroke // 2))
            leader_draw.line(points, fill=Contact.leader, width=stroke)
        picture.alpha_composite(leaders.resize(picture.size, Image.Resampling.LANCZOS))
    for _, _, _, rect, glyphs, vertical_adjustment in badges:
        draw.rounded_rectangle(rect, radius=Contact.badge_radius, fill=Common.background, outline=Common.outline, width=pixels(2))
        origin = (rect[0] + px, rect[1] + py + vertical_adjustment)
        picture.paste(Common.ink, origin, glyphs)
    options = {'dpi': dpi} if dpi else {}
    if paired_palette:
        from ..pose_visuals import PAIRED_CONTACT_PALETTE
        from ..report_figure_style import renderer_fingerprint
        info = PngImagePlugin.PngInfo()
        info.add_text('du_contact_palette', PAIRED_CONTACT_PALETTE)
        info.add_text('du_renderer_sha256', renderer_fingerprint("contact_scene"))
        options['pnginfo'] = info
    picture.convert('RGBA' if mode == 'RGBA' else 'RGB').save(Path(rendered), **options)


def label_contact_residues(cmd, *, size=None, viewport=None):
    """Label one anchor per retained PLIP-contacting residue, without moving atoms.

    Screen-relative placement is intentional: float_labels alone has no effect
    in PyMOL ray tracing. The negative depth keeps callouts in front in the
    ray-traced report views; custom scene exports opt into this style.
    """
    import math

    import numpy as np
    selections=[n for n in cmd.get_names('selections') if n.startswith('plip_contact_residues_chain_')]
    if not selections:return []
    rows=[]
    cmd.iterate('('+' or '.join(selections)+') and polymer.protein',
        "rows.append({'model':model,'index':index,'name':name,'resn':resn,'resi':resi,'chain':chain,'segi':segi})",
        space={'rows':rows})
    residues={}
    for row in rows:
        key=(row['model'],row['segi'],row['chain'],row['resi'])
        if key not in residues or (row['name']=='CA' and residues[key]['name']!='CA'):residues[key]=row
    view=cmd.get_view();rotation=np.asarray(view[:9]).reshape(3,3);origin=np.asarray(view[12:15])
    anchors = {}
    if viewport:
        width, height = viewport
        tangent = math.tan(math.radians(cmd.get_setting_float('field_of_view') / 2))
        orthoscopic = cmd.get_setting_int('orthoscopic')
    projected=[]
    for key,row in residues.items():
        selection=f"model {row['model']} and index {row['index']}"
        xyz = (np.asarray(cmd.get_atom_coords(selection)) - origin) @ rotation
        projected.append((float(xyz[0]),float(xyz[1]),key))
        if viewport:
            camera = xyz + view[9:12]
            depth = -view[11] if orthoscopic else -camera[2]
            if depth > 0:
                half_height = depth * tangent
                x = float(camera[0] / (half_height * width / height))
                y = float(camera[1] / half_height)
                if abs(x) <= 1 and abs(y) <= 1:
                    anchors[key] = [x, y]
    projected.sort();split=(len(projected)+1)//2;placements={}
    for side,group in ((-1,projected[:split]),(1,projected[split:])):
        for i,(_,_,key) in enumerate(sorted(group,key=lambda r:r[1])):
            y=-.58+i*1.16/(len(group)-1) if len(group)>1 else 0.
            placements[key]=[side*.68,y,-1.]
    cmd.hide('labels','all')
    if size is None:
        size = round(text(Contact.label_size))
    for name,value in {'label_color':pymol_color(Common.ink),'label_outline_color':pymol_color(Common.background),'label_font_id':Scene.label_font,
        'label_size':size,'float_labels':1,'label_shadow_mode':0,'label_connector':0 if viewport else 1,
        'label_connector_color':pymol_color(Contact.leader),'label_connector_width':line_width(Contact.connector_width),'label_position':[0,0,0],
        'label_bg_color':pymol_color(Common.background),'label_bg_transparency':0.}.items():cmd.set(name,value)
    result=[]
    for key,row in sorted(residues.items()):
        selection=f"model {row['model']} and index {row['index']}"
        label=f"{row['resn'].capitalize()}{row['resi']}{row['chain']}"
        cmd.label(selection,repr(label));cmd.set('label_relative_mode',1,selection)
        cmd.set('label_screen_point',placements[key],selection)
        result.append({**row,'label':label,'screen_point':placements[key],
                       'anchor_screen_point':anchors.get(key)})
    cmd.deselect()
    return result
