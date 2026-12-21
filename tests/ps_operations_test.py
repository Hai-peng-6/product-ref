"""Photoshop recipe boundaries and protocol. Does not launch an application."""
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch,Mock
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'plugins/product-ref/mcp'))
import server, photoshop as ps

COMPOSE='studio_ps_compose'
INSPECT='studio_ps_inspect'


class PsCases(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        work=patch.dict(os.environ,WENCHUANG_PS_ROOT=str(self.root))
        work.start()
        self.addCleanup(work.stop)
        self.job=dict(output='样稿',width=16,height=8,layers=[
            dict(source='原图.jpg',name='A',rect=[0,0,8,8]),
            dict(source='原图.jpg',name='B',polygon=[[8,0],[16,0],[16,8],[8,8]])],
            coverage=dict(layers=['A','B'],rect=[0,0,16,8]))

    def test_protocol(self):
        self.assertIn(COMPOSE,[t['name'] for t in server.TOOLS])
        self.assertIn(INSPECT,[t['name'] for t in server.TOOLS])
        a=server.Adapter('Photoshop')
        self.assertEqual(a.photoshop_job(COMPOSE,self.job)['state'],'offline')
        a.proc=Mock()
        a.proc.poll.return_value=None
        with patch.object(a,'once',return_value={'state':'timeout'}) as submit:
            self.assertEqual(a.photoshop_job(COMPOSE,self.job)['state'],'timeout')
            submit.assert_called_once()

    def test_no_code_injection(self):
        for bad in [dict(script='foo'),dict(output='../任意位置'),dict(output='CON'),dict(output='A:B')]:
            with self.assertRaises(ValueError):
                ps.validate(COMPOSE,{**self.job,**bad})
        for key in ('jsx','method','command'):
            j=copy.deepcopy(self.job)
            j['layers'][0][key]='test'
            with self.assertRaises(ValueError):
                ps.validate(COMPOSE,j)

    def test_invalid_geometry(self):
        for bad in [dict(rect=[8,1,3,2]),dict(rect=[0,0,16,9]),dict(polygon=[[1,1],[8,7],[1,6],[7,1]]),
                    dict(visible='yes'),dict(name='B'),dict(opacity=0)]:
            j=copy.deepcopy(self.job)
            if 'polygon' in bad:
                j['layers'][0].pop('rect')
            j['layers'][0].update(bad)
            with self.assertRaises(ValueError):
                ps.validate(COMPOSE,j)

    def test_no_traversal(self):
        for bad in ['../bad.jpg','/x.jpg','C:/img.jpg','A\\x.png','设计资源库/x.jpg','NUL.jpg']:
            with self.assertRaises(ValueError):
                ps.inside(self.root,bad)

    def test_jpeg_single_frame(self):
        Image.new('RGB',(16,8),'blue').save(self.root/'原图.jpg')
        with tempfile.TemporaryDirectory() as tmp:
            plan=ps.prepare(self.root,Path(tmp),self.job)
            self.assertEqual(len(plan['layers']),2)
            self.assertEqual(plan['layers'][0]['sha256'],ps.sha(self.root/'原图.jpg'))
            self.assertEqual(plan['layers'][0]['polygon'][2],[8,8])

    def test_wrong_magic(self):
        (self.root/'原图.jpg').write_bytes(b'invalid')
        with self.assertRaises(OSError),tempfile.TemporaryDirectory() as tmp:
            ps.prepare(self.root,Path(tmp),self.job)

    def test_existing_output(self):
        (self.root/'样稿').mkdir()
        app=Mock()
        with self.assertRaisesRegex(ValueError,'已存在'):
            ps.operate(app,COMPOSE,self.job)
        app.DoJavaScript.assert_not_called()

    def test_manifest_edited(self):
        folder=self.root/'样稿'
        folder.mkdir()
        hashes={n:'wrong' for n in ['project.psd','preview.png','part_1.png','part_2.png']}
        (folder/'verification.json').write_text(json.dumps(dict(job=self.job,files=hashes)))
        (folder/'project.psd').write_text('changed')
        app=Mock()
        with self.assertRaisesRegex(ValueError,'已变更'):
            ps.operate(app,INSPECT,dict(output='样稿'))
        app.DoJavaScript.assert_not_called()

    def test_coverage(self):
        for edge in (8,9,7):
            for i in (1,2):
                img=Image.new('RGBA',(16,8))
                img.putdata([(0,0,0,255 if (x<8 if i==1 else x>=edge) else 0) for y in range(8) for x in range(16)])
                img.save(self.root/f'part_{i}.png')
            if edge==8:
                self.assertEqual(ps.verify_coverage(self.job,self.root),dict(pixels=128,gaps=0,overlap=0))
            else:
                with self.assertRaisesRegex(ValueError,'8 个'):
                    ps.verify_coverage(self.job,self.root)

    def test_reject_nonexistent_coverage_layer(self):
        self.job['coverage']['layers']=['A','Z']
        with self.assertRaises(ValueError):
            ps.validate(COMPOSE,self.job)

