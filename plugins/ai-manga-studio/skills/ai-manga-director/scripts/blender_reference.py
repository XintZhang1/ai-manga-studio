"""Run inside Blender: inspect a source or render a still without saving over it."""
import argparse
import json
import math
import sys
from pathlib import Path
import bpy
from mathutils import Vector

def inspection():
    data={'source':bpy.data.filepath,'blender_version':bpy.app.version_string,
          'units':bpy.context.scene.unit_settings.system,'scale_length':bpy.context.scene.unit_settings.scale_length,
          'objects':[],'images':[],'camera':bpy.context.scene.camera.name if bpy.context.scene.camera else None}
    for ob in bpy.context.scene.objects:
        row={'name':ob.name,'type':ob.type,'dimensions':list(ob.dimensions),
             'collections':[c.name for c in ob.users_collection], 'hidden_render':ob.hide_render}
        if ob.type=='ARMATURE':
            row['bone_count']=len(ob.data.bones)
        if ob.type=='MESH':
            row['vertices']=len(ob.data.vertices)
            row['shape_keys']=list(ob.data.shape_keys.key_blocks.keys()) if ob.data.shape_keys else []
            row['armatures']=[m.object.name if m.object else None for m in ob.modifiers if m.type=='ARMATURE']
        data['objects'].append(row)
    for im in bpy.data.images:
        p=bpy.path.abspath(im.filepath)
        data['images'].append({'name':im.name,'packed':bool(im.packed_file),'source':im.source,
                              'size':list(im.size),'path':p,'exists':Path(p).is_file() if p else False})
    data['rig_motion_verified']=False
    return data

def aim(ob,target):
    ob.rotation_euler=(Vector(target)-ob.location).to_track_quat('-Z','Y').to_euler()

def main():
    p=argparse.ArgumentParser()
    p.add_argument('mode',choices=['inspect','render'])
    p.add_argument('--out',required=True)
    p.add_argument('--target',help='Mesh used for world-space framing, required for automatic portrait camera')
    p.add_argument('--camera',help='Use an existing camera without reframing')
    p.add_argument('--view',choices=['front','side','back','face'],default='front')
    p.add_argument('--style',choices=['material','clay'],default='material')
    p.add_argument('--hide-collection',action='append',default=[])
    p.add_argument('--width',type=int,default=512)
    p.add_argument('--height',type=int,default=768)
    p.add_argument('--frame',type=int,default=1)
    args=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    out=Path(args.out).resolve()
    if out.exists():
        raise ValueError('Use a new output filename; existing images/reports are never overwritten.')
    out.parent.mkdir(parents=True,exist_ok=True)
    if args.mode=='inspect':
        out.write_text(json.dumps(inspection(),ensure_ascii=False,indent=2),encoding='utf-8')
        return
    scene=bpy.context.scene
    scene.frame_set(args.frame)
    for name in args.hide_collection:
        if name not in bpy.data.collections:
            raise ValueError(f'Missing collection {name}')
        bpy.data.collections[name].hide_render=True
    scene.render.resolution_x=args.width
    scene.render.resolution_y=args.height
    scene.render.resolution_percentage=100
    scene.render.image_settings.file_format='PNG'
    scene.render.filepath=str(out)
    scene.render.film_transparent=False
    scene.view_settings.view_transform='Standard'
    scene.view_settings.look='None'
    scene.view_settings.exposure=0
    if args.camera:
        camera=bpy.data.objects[args.camera]
        if camera.type!='CAMERA':
            raise ValueError('Requested object is not a camera')
    else:
        if not args.target:
            raise ValueError('Choose --target MESH or --camera CAMERA after inspecting the source.')
        target=bpy.data.objects[args.target]
        points=[target.matrix_world@Vector(v) for v in target.bound_box]
        lo=Vector([min(v[i] for v in points) for i in range(3)])
        hi=Vector([max(v[i] for v in points) for i in range(3)])
        center=(lo+hi)/2
        height=hi.z-lo.z
        if height<=0:
            raise ValueError('Target has no usable vertical extent. Check source axes.')
        if args.view=='face':
            center.z=lo.z+height*0.91
        data=bpy.data.cameras.new('MangaReferenceCamera')
        camera=bpy.data.objects.new('MangaReferenceCamera',data)
        scene.collection.objects.link(camera)
        direction={'front':Vector((0,-1,0)), 'back':Vector((0,1,0)),
                   'side':Vector((1,0,0)), 'face':Vector((0,-1,0))}[args.view]
        camera.location=center+direction*height*2.5
        aim(camera,center)
        data.type='ORTHO'
        data.ortho_scale=height*(0.30 if args.view=='face' else 1.2)
        data.clip_end=max(100,height*20)
        if args.style=='material':
            for ob in scene.objects:
                if ob.type=='LIGHT':
                    ob.hide_render=True
            for name,offset,energy,size in [('Key',(-2,-3,4),500,3),('Fill',(2,-1,2),220,3),('Rim',(0,2,3),350,2)]:
                light=bpy.data.lights.new('Manga'+name,'AREA')
                light.energy=energy
                light.shape='DISK';light.size=size
                ob=bpy.data.objects.new('Manga'+name,light)
                scene.collection.objects.link(ob)
                ob.location=center+Vector(offset)
                aim(ob,center)
            scene.world=bpy.data.worlds.new('MangaStudioWorld')
            scene.world.use_nodes=True
            scene.world.node_tree.nodes['Background'].inputs['Color'].default_value=(0.12,0.12,0.12,1)
            scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value=0.5
    scene.camera=camera
    if args.style=='clay':
        scene.render.engine='BLENDER_WORKBENCH'
        scene.display.shading.light='STUDIO'
        scene.display.shading.color_type='SINGLE'
        scene.display.shading.single_color=(0.6,0.6,0.6)
        scene.display.shading.show_shadows=True
        scene.display.shading.show_cavity=True
    else:
        scene.render.engine='CYCLES'
        scene.cycles.device='CPU'
        scene.cycles.samples=16
        scene.cycles.use_denoising=True
    bpy.ops.render.render(write_still=True)
    if not out.is_file():
        raise RuntimeError('Blender returned without creating the image')
    out.with_suffix('.render.json').write_text(json.dumps({'source':bpy.data.filepath,
        'view':args.view,'camera':camera.name,'frame':args.frame,'style':args.style,
        'width':args.width,'height':args.height,'orientation_convention':'Z up, front -Y; verify visually',
        'status':'rendered_needs_visual_review','source_saved':False},ensure_ascii=False,indent=2),encoding='utf-8')

if __name__=='__main__':
    main()
