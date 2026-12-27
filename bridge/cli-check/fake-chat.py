import sys,json,pathlib,uuid
sid=uuid.uuid4().hex
def send(**fields): print(json.dumps(dict(jsonrpc='2.0',**fields)),flush=True)
def update(kind,**fields): send(method='session/update',params=dict(sessionId=sid,update=dict(sessionUpdate=kind,**fields)))
for line in sys.stdin:
    m=json.loads(line); a=m['params']; method=m['method']; result={}
    if method=='initialize': result=dict(protocolVersion=1)
    elif method=='session/new':
        rows=json.loads(pathlib.Path(__file__).with_name('selector.json').read_text())
        result=dict(sessionId=sid,models=dict(availableModels=[dict(modelId=r['id']) for r in rows]))
    elif method=='session/set_model':
        model=a['modelId']; family,effort=model.rsplit('-',1)
        update('config_option_update',configOptions=[dict(id='model',currentValue=family),dict(id='thought_level',currentValue=effort)])
    elif method=='session/prompt':
        assert a['sessionId']==sid and len(a['prompt'])==1
        text=a['prompt'][0]['text']
        if text=='Test mismatch': sid='wrong'
        for chunk in ['Offline ACP · '+model+' · ','**Ne','on','** ',text]: update('agent_message_chunk',content=dict(type='text',text=chunk))
        result=dict(stopReason='end_turn')
    else: raise ValueError()
    send(id=m['id'],result=result)
