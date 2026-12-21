import sys,unittest,tempfile,json
from pathlib import Path
skill=Path(__file__).resolve().parents[1]/'plugins/product-ref/skills/wenchuang-design'
sys.path.insert(0,str(skill/'scripts'))
import scope
class Cases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db=scope.library()
    def run_scope(self,product,**args):
        p={k:{'值':v,'状态':'用户明确'} for k,v in dict(产品=product,**args).items()}
        return scope.compare({'参数':p},db=self.db)
    def test_library(self):
        names={f.name for f in scope.LIB.iterdir()}
        self.assertTrue(names==set(scope.FILES) or names<=scope.IGNORED_META,names)
        self.assertEqual(len(self.db[1]),19)
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaisesRegex(ValueError,'缺少原件'):scope.library(Path(t))
            (Path(t)/next(iter(scope.FILES))).write_text('edited')
            with self.assertRaisesRegex(ValueError,'版本已变化'):scope.library(Path(t))
    def test_products(self):
        for product,page in [('金属冰箱贴',6),('亚克力冰箱贴',7),('亚克力钥匙扣',8),('毛绒挂件',10),('木制冰箱贴',12),('商务胸针',13),('晴雨伞',15),('文创折扇',16),('丝巾',17),('竹木拼图',19)]:
            r=self.run_scope(product)
            self.assertTrue(any(x['位置']==f'PPT 第{page}页' for x in r['证据']),product)
            self.assertTrue(all(x['类别']=='案例参考' for x in r['制作项'] if x['依据'].startswith('PPT')))
    def test_unknown(self):
        r=self.run_scope('冰箱贴',工艺='不要烫金')
        self.assertFalse(r['有专项示意'])
        self.assertNotIn('独立工艺版',str(r))
        self.assertIn('材质',str(r['参数核对']))
        self.assertFalse(self.run_scope('手表')['有专项示意'])
    def test_fan(self):
        r=self.run_scope('单面小折扇',出血='3 mm')
        self.assertTrue(any(x['结果']=='差异' for x in r['参数核对']))
        self.assertNotIn('常规印刷四边',str(r))
    def test_boundaries(self):
        for name,key,good,bad in [('纸雕明信片','尺寸',[165,105],[106,165]),('纸雕明信片','最窄刀线','0.6mm','0.59 mm'),('挂钩盒','挂钩高度','8cm','81mm'),('九宫格胶片明信片','刀线间隔','5mm','4mm'),('名片','工艺线宽','0.21mm','0.2 mm'),('无纺布袋','印色数','2色','3色')]:
            for n,b in [(good,False),(bad,True)]:
                r=self.run_scope(name,工艺='丝印' if name=='无纺布袋' else '烫金',**{key:n})
                self.assertEqual(any(x['结果']=='冲突' for x in r['参数核对']),b,(name,key,n))
    def test_selected(self):
        d=json.loads((skill/'references/方案示例.json').read_text('utf8'))
        a=scope.summaries(d,'A');c=scope.summaries(d,'C')
        self.assertEqual(list(a),['A'])
        self.assertNotIn('折页与对位',str(a))
        self.assertIn('折页与对位',str(c))
        self.assertIn('106 × 156',str(c))
        self.assertIn('卡头刀版',str(c))
        self.assertNotIn('烫金版',str(c))
if __name__=='__main__':unittest.main()
