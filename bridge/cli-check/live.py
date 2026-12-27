import hashlib, json, os, pathlib, signal, subprocess, sys, re
base = pathlib.Path(__file__).resolve().parent
# Python -I omits the script directory. Load only from this installed directory.
sys.path.insert(0, str(base))
from studio import EXPECTED_DIGEST, grant_path
if (not __debug__ or len(sys.argv)!=6 or sys.argv[1:3]!=['gemini-4-hydrogen-medium','--bridge']
        or not re.fullmatch("[a-f0-9]{32}",sys.argv[3])
        or sys.argv[4:]!=['--phone-window','--studio']):
    raise SystemExit("Expected an approved picker tile request")
model = sys.argv[1]
filename='tile.png'
work=base/("synthetic-"+sys.argv[3])
work.mkdir(mode=0o700)
grant = grant_path(work)
trace = work.with_suffix(".methods")
home = str(base/"scratch")
evidence = {"model":model,"workspace":work.name,"permissions":[],"tools":[]}
reply = []
def send(data):
    print(json.dumps(data),file=p.stdin,flush=True)
def rpc(i,method,**params):
    send(dict(jsonrpc="2.0",id=i,method=method,params=params))
    while True:
        line=p.stdout.readline(262145)
        if not line.endswith('\n') or len(line)>262144: raise RuntimeError("Invalid ACP frame")
        m=json.loads(line)
        if m.get("jsonrpc")!="2.0": raise RuntimeError("Invalid ACP version")
        if "method" in m:
            args=m.get("params",{})
            if "id" not in m and (m["method"]!="session/update" or not sid or args.get("sessionId")!=sid):
                raise RuntimeError("Unexpected ACP session")
            u=args.get("update",{})
            if "id" in m:
                assert m["method"]=="session/request_permission" and args["sessionId"]==sid
                call=args["toolCall"]
                raw=call.get("rawInput",{})
                title=call.get("title","")
                allowed=(not evidence["permissions"] and title=="MCP Tool sprite" and
                         raw=={"Arguments":{"path":filename},"ServerName":"fixture","ToolName":"sprite"} and
                         evidence.get("selection")=={"model":model.rsplit("-",1)[0],"thought_level":model.rsplit("-",1)[1]})
                if allowed:
                    signal.alarm(300)
                    print(json.dumps(dict(request="fixture.sprite",target=str(work/filename),model=model)),flush=True)
                    allowed=sys.stdin.readline()=="once\n"
                result={"outcome":"cancelled"}
                for opt in args["options"]:
                    if opt["kind"]==("allow_once" if allowed else "reject_once"):
                        if allowed: grant.mkdir(mode=0o700)
                        result={"outcome":"selected","optionId":opt["optionId"]}
                        break
                evidence["permissions"].append([title[:65],list(raw or {}),allowed])
                send(dict(jsonrpc="2.0",id=m["id"],result=dict(outcome=result)))
            elif u.get("sessionUpdate")=="agent_message_chunk":
                reply.append(u.get("content",{}).get("text",""))
            elif u.get("sessionUpdate") in ("tool_call","tool_call_update"):
                evidence["tools"].append([u.get("title","")[:65],u.get("status")])
            elif u.get("sessionUpdate")=="config_option_update":
                evidence["selection"]={x["id"]:x.get("currentValue") for x in u["configOptions"] if x["id"] in ("model","thought_level")}
            continue
        assert m["id"]==i
        if "error" in m:
            error=m["error"]
            raise RuntimeError((method,error["code"],re.sub(r'https?://\S+|[\w.-]+@[\w.-]+','[redacted]',error["message"])[:180]))
        return m["result"]
def deadline(*args):
    raise TimeoutError("ACP deadline")
def stop_worker(worker):
    worker.stdin.close()
    try:
        worker.wait(4)
    except subprocess.TimeoutExpired:
        for sig, timeout in ((signal.SIGTERM, 5), (signal.SIGKILL, 5)):
            try:
                os.killpg(worker.pid, sig)
            except ProcessLookupError:
                pass
            try:
                worker.wait(timeout)
                break
            except subprocess.TimeoutExpired:
                if sig == signal.SIGKILL:
                    raise
p=subprocess.Popen([str(base/"agy"),"acp","--sandbox","--disable-telemetry","--include-default-customizations=false"],
    env=dict(HOME=home,TMPDIR=home,PATH="/usr/bin:/bin"),cwd=work,start_new_session=True,
    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
try:
    signal.signal(signal.SIGALRM,deadline)
    signal.signal(signal.SIGTERM,deadline)
    signal.alarm(120)
    sid=None
    assert rpc(1,"initialize",protocolVersion=1,clientCapabilities={})['protocolVersion']==1
    server=dict(name="fixture",command="/usr/bin/python3",args=['-I',str(base/'studio.py'),str(work)],env=[])
    s=rpc(2,"session/new",cwd=str(work),mcpServers=[server])
    sid=s["sessionId"]
    evidence["meta"]=list(s.get("_meta",{}))
    import time
    for _ in range(50):
        if trace.exists() and "tools/list" in trace.read_text(): break
        time.sleep(.1)
    assert trace.exists() and "tools/list" in trace.read_text().splitlines()
    assert model in [x["modelId"] for x in s["models"]["availableModels"]]
    rpc(3,"session/set_model",sessionId=sid,modelId=model)
    family,effort=model.rsplit("-",1)
    if "selection" not in evidence:
        state=rpc(5,"session/set_config_option",sessionId=sid,configId="thought_level",value=effort)
        evidence["selection"]={o["id"]:o["currentValue"] for o in state["configOptions"] if o["id"] in ("model","thought_level")}
    assert evidence["selection"]==dict(model=family,thought_level=effort)
    evidence["accepted"]=True
    prompt="Synthetic test only. Discover the fixture MCP sprite tool using tool search if needed. Call it exactly once with path "+filename+". No other tools, commands, reads or edits. If unavailable or denied, stop and reply BLOCKED with a short reason. On success return just the SHA256 from the tool."
    r=rpc(4,"session/prompt",sessionId=sid,prompt=[dict(type="text",text=prompt)])
    evidence["stop"]=r["stopReason"]
    text="".join(reply)
    evidence["blocked"]="BLOCKED" in text
    evidence["warnings"]=re.findall(r'\b(?:quota|billing|credits|policy|unauthorized|limit|authentication)\b',text,re.I)
    tile=work/filename
    if evidence["warnings"] or r["stopReason"] != "end_turn":
        raise RuntimeError("ACP turn did not complete cleanly")
    if len(evidence["permissions"])==1 and not evidence["permissions"][0][-1]:
        assert not list(work.iterdir()) and "tools/call" not in trace.read_text()
        evidence["denied"]=True
        sys.exit(0)
    if set(work.iterdir()) != {tile} or tile.is_symlink():
        raise RuntimeError("Expected one regular synthetic artifact after approval")
    data=tile.read_bytes()
    digest=hashlib.sha256(data).hexdigest()
    if digest != EXPECTED_DIGEST:
        raise RuntimeError("Synthetic artifact checksum mismatch")
    if digest not in text or evidence["blocked"] or not evidence["permissions"][0][-1]:
        raise RuntimeError("Agent did not confirm the approved checksum")
    if trace.read_text().splitlines().count("tools/call") != 1:
        raise RuntimeError("Expected exactly one MCP call")
    evidence["verified"]=digest
finally:
    signal.alarm(0)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    try:
        try:
            grant.rmdir()
        except FileNotFoundError:
            pass
    finally:
        stop_worker(p)
    evidence["methods"] = trace.read_text().splitlines() if trace.exists() else []
    print(json.dumps(evidence)[:1200])
    (base/(work.name+".json")).write_text(json.dumps(evidence,indent=2))
