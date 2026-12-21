import sys,unittest,tempfile,json,copy
from pathlib import Path
skill=Path(__file__).resolve().parents[1]/'plugins/product-ref/skills/wenchuang-design'
sys.path.insert(0,str(skill/'scripts'))
from design import *
class Cases(unittest.TestCase):
    def setUp(self):
        self.d=json.loads((skill/'references/方案示例.json').read_text('utf-8'))
    def test_extract(self):
        d=draft(self.d['原文'])
        self.assertIn([100,150],[v['值'] for v in d['线索']])
        self.assertEqual(d['风格']['禁用'],['烫金','卡通'])
        self.assertEqual(d['参数']['零售价']['状态'],'待确认')
        self.assertTrue(any('金额' in x for x in d['问题']))
        self.assertEqual(d['方案数'],3)
    def test_mixed(self):
        a=draft('亚克力钥匙扣，成品5cm×68mm×0.3cm，包装盒 8×12cm。不要烫金改为UV印刷。给两套方案。')
        self.assertEqual(a['方案数'],2)
        self.assertEqual([x['值'] for x in a['线索'] if x['字段']=='尺寸'],[[50,68,3]])
        self.assertEqual([x['值'] for x in a['线索'] if x['字段']=='包装尺寸'],[[80,120]])
        self.assertNotIn('UV印刷',a['风格']['禁用'])
    def test_unknown(self):
        d=draft('冰箱贴 50x60，另一个尺寸 4x7cm。')
        self.assertTrue(any('单位' in i for i in d['问题']))
        self.assertTrue(any('多个值' in i for i in d['问题']))
        self.assertEqual(d['参数']['尺寸']['值'],'')
    def test_reject(self):
        for path,value in [(('方案',0,'工艺'),'烫金'),(('方案',1,'用色'),['#FF0000']), (('方案',0,'采用'),[]),
                       (('元素',1,'来源'),'S9'),(('元素',0,'属性'),'已核实'),(('元素',0,'属性'),'待核实'),
                       (('参数','产品','依据'),'伪造的委托原文'),(('方案数',),4),(('方案',0,'构图'),self.d['方案'][1]['构图'])]:
            d=copy.deepcopy(self.d)
            t=d
            for key in path[:-1]:t=t[key]
            t[path[-1]]=value
            with self.assertRaises(ValueError,msg=str(path)):check(d)
    def test_select(self):
        self.assertIsNone(handoff(self.d)['选定编号'])
        with self.assertRaises(ValueError):handoff(self.d,'X')
        chosen=handoff(self.d,'C')
        self.assertEqual(list(chosen['创作指令']),['C'])
        self.assertIn('金额口径',chosen['待核参数'])
        self.assertTrue(any('106 × 156' in x for x in chosen['工艺提醒']))
    def test_risks(self):
        self.d['参数']['尺寸']['值']=[108,200]
        self.assertTrue(any('冲突' in x for x in notes(self.d)))
        self.d['参数']['产品']['值']='金属冰箱贴'
        self.d['参数']['包装']['值']='9cm 悬浮盒'
        self.assertTrue(any('净空' in x for x in notes(self.d)))
    def test_io(self):
        with tempfile.TemporaryDirectory() as td:
            dest=Path(td)/'提案'
            self.d['项目']='</script><script>alert(1)</script>'
            build(self.d,dest)
            self.assertNotIn('<script>alert(1)',(dest/'评审.html').read_text('utf8'))
            with self.assertRaises(FileExistsError):build(self.d,dest)
if __name__=='__main__':unittest.main()
