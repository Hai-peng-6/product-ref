"""On demand only. Exercise recovery of a dedicated worker, never shut down a desktop app."""
import argparse
import json
import sys
import os
from pathlib import Path

cli=argparse.ArgumentParser()
cli.add_argument('directory',type=Path)
cli.add_argument('--report',type=Path,required=True)
args=cli.parse_args()
sys.path.insert(0,str(args.directory.resolve()))
import server

results=[]
names=['Photoshop','Illustrator','PowerPoint','CorelDRAW']
if os.environ.get('WENCHUANG_BLENDER'):
    names.append('Blender')
for name in names:
    connection=server.Adapter(name)
    try:
        first=connection.call('connect')
        if first['state']!='connected':
            raise RuntimeError(str(first))
        # Only our private worker. The application may already be in use by another client.
        connection.proc.stdin.close()
        connection.proc.wait(timeout=8)
        next_result=connection.call('connect')
        doc=connection.call('document')
        meta=doc.pop('active',{})
        doc['count']=meta.get('objects' if name=='Blender' else 'documents')
        result={'app':name,'initial':first,'after_worker_exit':next_result,'readback':doc}
        print(json.dumps(result,ensure_ascii=True),flush=True)
        results.append(result)
    finally:
        connection.stop()

with args.report.open('x',encoding='utf8') as out:
    json.dump(results,out,ensure_ascii=False,indent=2)
if any(not r['after_worker_exit'].get('recovered') or
       r['after_worker_exit']['session']<=r['initial']['session'] or
       r['readback']['state']!='connected' or r['readback']['count'] is None for r in results):
    sys.exit(2)
