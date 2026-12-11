import tempfile
import threading
import unittest
from pathlib import Path
from PIL import Image
from wallace_video_tools import borders,scenes,segments,run,uniform_edges,moving_content_rect
from wallace_editor import Editor,crop_settings,filters,probe
from wallace_web import create_app

class VideoToolsTests(unittest.TestCase):
    def test_segments_cover_timeline_and_bound_length(self):
        for total in (3,10,61,121,188):
            result=segments(total,[12,23,45,67,102],60,5)
            self.assertEqual(result[0]['start'],0)
            self.assertEqual(result[-1]['end'],total)
            self.assertTrue(all(0<r['duration']<=60 for r in result))
            for a,b in zip(result,result[1:]):self.assertEqual(a['end'],b['start'])
        with self.assertRaises(ValueError):segments(100,[],float('nan'),5)
        self.assertIsNone(uniform_edges(Image.new('RGB',(100,100),'black')))

    def test_detects_center_video_rectangle_and_preserves_template_canvas(self):
        frames=[];width,height=320,568
        for phase in range(5):
            frame=Image.new('RGB',(width,height),'white');pixels=frame.load()
            for y in range(0,165):
                for x in range(width):pixels[x,y]=(35,35,35)
            for y in range(489,height):
                for x in range(width):pixels[x,y]=(45,45,45)
            # A changing image fills only the central video rectangle; the
            # decorative bars above and below remain still across frames.
            for y in range(165,489):
                for x in range(width):
                    pixels[x,y]=((x*3+phase*31)%256,(y+phase*23)%256,(x+y+phase*17)%256)
            frames.append(frame)
        result=moving_content_rect(frames)
        self.assertIsNotNone(result)
        self.assertGreater(result['confidence'],.76)
        self.assertGreater(result['top'],27)
        self.assertLess(result['top'],31)
        self.assertGreater(result['bottom'],12)
        self.assertLess(result['bottom'],16)
        self.assertEqual(result['left'],0)
        self.assertEqual(result['right'],0)
        self.assertEqual(crop_settings({})['fit'],'contain')
        self.assertIn('pad=1080:1370:(ow-iw)/2:0:color=white',filters(crop_settings({}),dark=False,slot_top=550,slot_height=1370))
        self.assertIn('pad=1080:1370:(ow-iw)/2:0:color=black',filters(crop_settings({}),dark=True,slot_top=550,slot_height=1370))
        self.assertIn('pad=1080:1920:0:550:color=white',filters(crop_settings({}),dark=False))
        self.assertIn('pad=1080:1920:0:550:color=black',filters(crop_settings({}),dark=True))

    def test_detects_landscape_square_and_portrait_boxes_without_cropping_fullscreen(self):
        width,height=320,568
        boxes={
            'landscape':(0,194,320,374),
            'square':(0,124,320,444),
            'portrait':(70,35,250,533),
        }
        for label,bounds in boxes.items():
            with self.subTest(format=label):
                x0,y0,x1,y1=bounds;frames=[]
                for phase in range(5):
                    frame=Image.new('RGB',(width,height),(42,42,42));pixels=frame.load()
                    # Still decoration surrounds a moving video rectangle.
                    for y in range(y0,y1):
                        for x in range(x0,x1):
                            pixels[x,y]=((x*5+phase*29)%256,(y*3+phase*21)%256,(x+y+phase*11)%256)
                    frames.append(frame)
                result=moving_content_rect(frames)
                self.assertIsNotNone(result)
                if label=='portrait':
                    self.assertGreater(result['left'],20)
                    self.assertGreater(result['right'],20)
                else:
                    self.assertEqual(result['left'],0)
                    self.assertEqual(result['right'],0)
                    self.assertGreater(result['top'],15)
                    self.assertGreater(result['bottom'],15)

        fullscreen=[]
        for phase in range(5):
            frame=Image.new('RGB',(width,height));pixels=frame.load()
            for y in range(height):
                for x in range(width):pixels[x,y]=((x*5+phase*29)%256,(y*3+phase*21)%256,(x+y+phase*11)%256)
            fullscreen.append(frame)
        self.assertIsNone(moving_content_rect(fullscreen))

    def test_separates_moving_scene_from_blurred_padding_and_static_caption(self):
        width,height=320,568;frames=[]
        for phase in range(5):
            frame=Image.new('RGB',(width,height));pixels=frame.load()
            # Moving blurred-fill above and below the real scene. It has
            # temporal change but almost no horizontal detail.
            for y in range(height):
                if y<180 or y>=430:
                    color=((phase*37+y*2)%220,(phase*53+y)%210,(phase*71+y*3)%200)
                    for x in range(width):pixels[x,y]=color
                else:
                    for x in range(width):
                        pixels[x,y]=((x*7+y*3+phase*43)%256,
                                     (x*5+y*11+phase*61)%256,
                                     (x*13+y*2+phase*29)%256)
            # A high-contrast but static headline band must not be mistaken
            # for the scene just because its letters have sharp edges.
            for y in range(105,180):
                for x in range(width):pixels[x,y]=(248,248,248)
            for y in (122,124,130,132,142,144,153,155,165,167):
                for x in range(38,282):
                    if ((x//3+y)%7)<2:pixels[x,y]=(20,20,20)
            frames.append(frame)
        result=moving_content_rect(frames)
        self.assertIsNotNone(result)
        self.assertEqual(result['method'],'motion-detail-rectangle')
        self.assertGreaterEqual(result['confidence'],.76)
        self.assertGreater(result['top'],29)
        self.assertLess(result['top'],34)
        self.assertGreater(result['bottom'],22)
        self.assertLess(result['bottom'],27)

    def test_real_detection_and_clip_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);cancel=threading.Event();original=root/'input.mp4'
            run(['-v','error','-y','-f','lavfi','-i','color=red:s=240x160:r=25:d=2','-f','lavfi','-i','color=blue:s=240x160:r=25:d=2',
                 '-f','lavfi','-i','sine=frequency=440:duration=4','-filter_complex','[0:v][1:v]concat=n=2:v=1:a=0,pad=320:240:40:40:black[v]',
                 '-map','[v]','-map','2:a','-c:v','libx264','-c:a','aac',str(original)],cancel)
            e=Editor(root);e.add([str(original)],cancel);source=next(iter(e.sources.values()))
            self.assertEqual(source.get('auto_clean'),'applied');self.assertGreater(source.get('auto_crop_top',0),14)
            detected=borders(source,cancel)['crop'];self.assertGreater(detected['top'],14);self.assertGreater(detected['left'],10)
            crop=crop_settings(dict(top=source.get('auto_crop_top',0),bottom=source.get('auto_crop_bottom',0),
                                    left=source.get('auto_crop_left',0),right=source.get('auto_crop_right',0),fit='contain'))
            self.assertGreater(crop['top'],14)
            found=scenes(source,cancel,maximum=3,minimum=1,sensitivity=.15)
            self.assertGreaterEqual(found['cuts'],1);self.assertAlmostEqual(found['segments'][0]['end'],2,delta=.21)
            p=e.save(dict(name='Teste',handle='teste',theme='white',headlines=['Teste']))
            clip=dict(source,start=2,duration=1)
            e.render(p,clip,crop_settings({}),'Teste',root/'clip.mp4',cancel)
            self.assertAlmostEqual(probe(root/'clip.mp4')['duration'],1,delta=.15)
            e.render(p,clip,crop_settings({}),'Teste',root/'preview.png',cancel,True)
            with Image.open(root/'preview.png') as im:
                rgb=im.convert('RGB')
                self.assertEqual(rgb.size,(360,640))
                self.assertGreater(min(rgb.getpixel((20,80))),240)
                self.assertLess(min(rgb.getpixel((180,320))),100)

    def test_clip_ids_stable_and_invalid_ranges_atomic(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app(tmp,'test');c=app.test_client();c.get('/?launch=test')
            app.editor.sources['original']=dict(id='original',name='Original',duration=100,start=0)
            def call(ranges):return c.post('/api/editor/create-clips',json=dict(id='original',ranges=ranges),headers={'X-Wallace-App':'1'})
            first=call([dict(start=0,end=10),dict(start=10,end=20)])
            self.assertEqual(first.status_code,200)
            self.assertEqual(first.json['ids'],call([dict(start=0,end=10),dict(start=10,end=20)]).json['ids'])
            self.assertNotEqual(*first.json['ids'])
            self.assertEqual(call([dict(start=25,end=30),dict(start=90,end=101)]).status_code,400)
            self.assertEqual(len(app.editor.sources),3)
