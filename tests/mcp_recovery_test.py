"""Fault injection without opening any desktop applications."""
import importlib.util
from pathlib import Path
from unittest import TestCase, mock
import tempfile

def module(name):
    path=Path(__file__).resolve().parents[1]/'plugins/product-ref/mcp'/(name+'.py')
    spec=importlib.util.spec_from_file_location('ws_'+name,path)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

server=module('server')
worker=module('worker')
CONNECTED={'state':'connected','version':'1','count':0}
STALE={'state':'unavailable','hresult':'0x800706BA'}
IDLE={'state':'idle'}


class Recovery(TestCase):
    def setUp(self):
        timer=mock.patch.object(server.time,'sleep')
        timer.start()
        self.addCleanup(timer.stop)
        self.adapter=server.Adapter('Photoshop')

    def simulate(self,op,*sequence):
        with mock.patch.object(self.adapter,'once',side_effect=[dict(v) for v in sequence]) as fn:
            result=self.adapter.call(op)
        return result,[c.args[0] for c in fn.call_args_list]

    def test_stale_document_rebind_without_start(self):
        result,calls=self.simulate('document',STALE,CONNECTED)
        self.assertTrue(result['recovered'])
        self.assertEqual(calls,['document','document'])

    def test_status_never_launches(self):
        result,calls=self.simulate('probe',STALE,IDLE)
        self.assertEqual(calls,['probe','probe'])
        self.assertFalse(result['recovered'])
        self.assertEqual(result['category'],'disconnected')

    def test_cold_start_timeout_only_attaches(self):
        for error in [{'state':'timeout'},{'state':'unavailable','hresult':'0x80080005'},STALE]:
            result,calls=self.simulate('connect',error,CONNECTED)
            self.assertEqual(calls,['connect','validate'])
            self.assertTrue(result['recovered'])

    def test_warm_connect_stale_session(self):
        self.adapter.proc=mock.Mock()
        self.adapter.proc.poll.return_value=None
        result,calls=self.simulate('connect',STALE,CONNECTED)
        self.assertEqual(calls,['connect','connect'])
        self.assertTrue(result['recovered'])

    def test_no_busy_loop(self):
        busy=dict(state='unavailable',hresult='0x8001010A')
        result,calls=self.simulate('connect',busy,busy)
        self.assertEqual(calls,['connect','validate'])
        self.assertEqual(result['category'],'busy')
        self.assertFalse(result['recovered'])

    def test_errors_do_not_retry(self):
        for hr,why in [('0x80040154','missing'),('0x80070005','access_denied'),('0x80040112','license_required')]:
            result,calls=self.simulate('connect',dict(state='unavailable',hresult=hr))
            self.assertEqual(result['category'],why)
            self.assertIn('hint',result)
            self.assertEqual(calls,['connect'])

    def test_worker_exited(self):
        self.adapter.proc=mock.Mock()
        self.adapter.proc.poll.return_value=1
        result,calls=self.simulate('document',CONNECTED)
        self.assertEqual(calls,['document'])
        self.assertEqual(result['events'],['worker_exited'])

    def test_blender_idle_does_not_create_scene(self):
        adapter=server.Adapter('Blender')
        with tempfile.TemporaryDirectory() as td:
            exe=Path(td)/'blender.exe'
            exe.touch()
            with mock.patch.dict(server.os.environ,WENCHUANG_BLENDER=str(exe)),mock.patch.object(server.sp,'Popen') as popen:
                self.assertEqual(adapter.call('document')['state'],'idle')
                popen.assert_not_called()

    def test_argument_validation(self):
        for app in ('Unknown','Photoshop'):
            with self.assertRaises(ValueError):
                server.call('studio_connect',dict(app=app,script='test'))
        with self.assertRaises(ValueError):
            self.adapter.call('launch')

    def test_executable_filter(self):
        with tempfile.TemporaryDirectory() as td:
            exe=Path(td)/'a b'/'Photoshop.exe'
            exe.parent.mkdir()
            exe.touch()
            if server.os.name=='nt':
                self.assertEqual(worker.adobe_path(str(exe)+' /Automation','Photoshop.exe'),exe)
                self.assertEqual(worker.adobe_path('"'+str(exe)+'" /Automation','Photoshop.exe'),exe)
            for raw in [str(exe)+' /script test','Photoshop.exe','"fake.exe" /Automation',str(exe)+' & other.exe']:
                self.assertIsNone(worker.adobe_path(raw,'Photoshop.exe'))
            self.assertIsNone(worker.adobe_path(str(exe),'Illustrator.exe'))

    def test_running_app_waits_without_starting_copy(self):
        if server.os.name!='nt':
            self.skipTest('Windows COM only')
        with mock.patch.object(worker,'active_object',return_value=None),mock.patch.object(worker,'running',return_value=True),mock.patch.object(worker,'wait_ready',return_value='ready'),mock.patch.object(worker.subprocess,'Popen') as spawn:
            self.assertEqual(worker.start_or_attach('test'),('ready','attached'))
            spawn.assert_not_called()

    def test_corel_hidden_session_uses_com(self):
        if server.os.name!='nt':
            self.skipTest('Windows COM only')
        import pythoncom
        with mock.patch.object(worker,'APP','CorelDRAW'),mock.patch.object(worker,'active_object',return_value=None),mock.patch.object(worker,'running',return_value=True),mock.patch.object(pythoncom,'CoCreateInstance',return_value='ready') as factory:
            self.assertEqual(worker.start_or_attach('test'),('ready','automation'))
            factory.assert_called_once()

    def test_corel_oem_validate_attaches_only_when_running(self):
        if server.os.name!='nt':
            self.skipTest('Windows COM only')
        fake_disp=mock.Mock()
        fake_disp.Version='26.0'
        fake_disp.Documents.Count=0
        with mock.patch.object(worker,'APP','CorelDRAW'),mock.patch.object(worker,'app',None),mock.patch.object(worker,'_resolve_clsid',return_value='clsid'),mock.patch.object(worker,'active_object',return_value=None),mock.patch.object(worker,'start_or_attach',return_value=(fake_disp,'automation')) as attach_fn,mock.patch('win32com.client.dynamic.Dispatch',return_value=fake_disp):
            # When CorelDRW.exe is NOT running, probe and validate must stay idle without launching
            with mock.patch.object(worker,'running',return_value=False):
                self.assertEqual(worker.run('probe')['state'],'idle')
                self.assertEqual(worker.run('validate')['state'],'idle')
                attach_fn.assert_not_called()
            # When CorelDRW.exe IS running (e.g. OEM without ROT), probe stays idle, validate attaches
            with mock.patch.object(worker,'running',return_value=True):
                self.assertEqual(worker.run('probe')['state'],'idle')
                attach_fn.assert_not_called()
                res=worker.run('validate')
                self.assertEqual(res['state'],'connected')
                attach_fn.assert_called_once_with('clsid')

    def test_connection_calls_document_count(self):
        app=mock.Mock()
        app.Documents.Count=0
        with mock.patch.object(worker,'APP','Photoshop'),mock.patch.object(worker,'app',app),mock.patch.object(worker,'attach',return_value={'version':'1'}):
            result=worker.run('connect')
            self.assertEqual(result['count'],0)
            app.Documents.Count=None
            self.assertNotEqual(worker.run('connect')['state'],'connected')

