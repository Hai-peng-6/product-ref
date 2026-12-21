"""Standalone stdio client for local Illustrator jobs; never replay writes."""
import argparse
import json
from pathlib import Path
import subprocess
import sys


def main():
    cli=argparse.ArgumentParser()
    op=cli.add_mutually_exclusive_group(required=True)
    op.add_argument('--compose',type=Path,help='JSON job')
    op.add_argument('--inspect',help='Name of a previous output folder')
    cli.add_argument('--report',type=Path)
    a=cli.parse_args()
    if a.report and (a.report.exists() or a.report.suffix.lower()!='.json'):
        cli.error('choose a new report.json')
    job=json.loads(a.compose.read_text('utf-8-sig')) if a.compose else {'output':a.inspect}
    seq=0
    server=Path(__file__).resolve().with_name('server.py')
    proc=subprocess.Popen([sys.executable,'-I','-B',str(server)],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
    def send(method,params,notify=False):
        nonlocal seq
        seq+=1
        msg={'jsonrpc':'2.0','method':method,'params':params}
        if not notify:
            msg['id']=seq
        proc.stdin.write(json.dumps(msg,ensure_ascii=True,allow_nan=False).encode()+b'\n')
        proc.stdin.flush()
        if notify:return
        line=proc.stdout.readline()
        if not line:raise RuntimeError('MCP server closed')
        result=json.loads(line)
        if result.get('id')!=seq or 'error' in result:
            raise RuntimeError(str(result.get('error','wrong id')))
        return result['result']
    def invoke(tool,args):
        r=send('tools/call',{'name':tool,'arguments':args})
        data=json.loads(r['content'][0]['text'])
        if r.get('isError'):
            raise RuntimeError(json.dumps(data,ensure_ascii=False))
        return data
    try:
        init=send('initialize',{'protocolVersion':'2025-11-25','clientInfo':{'name':'AI job','version':'1'},'capabilities':{}})
        send('notifications/initialized',{},True)
        result={'server':init['serverInfo'],'connect':invoke('studio_connect',{'app':'Illustrator'})}
        if a.compose:
            result['compose']=invoke('studio_ai_compose',job)
        result['inspect']=invoke('studio_ai_inspect',{'output':job['output']})
        result['after']=invoke('studio_document',{'app':'Illustrator'}).get('active',{}).get('documents')
        if result['after']!=result['connect']['count']:
            raise RuntimeError('Illustrator 文档数量变化，请核对')
        if a.report:
            with a.report.open('x',encoding='utf8') as f:
                json.dump(result,f,indent=2,ensure_ascii=False)
        print(json.dumps(result['inspect'],ensure_ascii=False))
    finally:
        proc.stdin.close()
        proc.wait(timeout=12)


if __name__=='__main__':
    try:
        main()
    except (OSError,ValueError,RuntimeError,KeyError) as exc:
        sys.exit('AI 工作单未完成 '+str(exc))
