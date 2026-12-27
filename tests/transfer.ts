// Run with the staged Bun and pass the staged build as argv[2].
import assert from "node:assert/strict"
import { mkdtempSync, readFileSync, rmSync, statSync } from "node:fs"
import { tmpdir } from "node:os"
import { resolve } from "node:path"
const {beginTransfer,compactTransfer,isLocalHandoffCompaction} = await import(resolve(process.argv[2],"core-2.6.6/packages/core/src/transfer.ts"))
const root = mkdtempSync(tmpdir()+"/transfer-")
process.env.OPENCODE_AGY_ROOT = root
const user = (id:string,text:string) => ({id,text,type:"user"})
const reply = (id:string,text:string) => ({id,type:"assistant",finish:"stop",content:[
  {type:"tool",name:"read",state:{status:"completed",output:"PRIVATE_RESULT"}},
  {type:"text",text},
]})
const begin = (items:unknown[],model="native",thread="one",workspace="here") =>
  beginTransfer(items,thread,root,workspace,"build",model)
try {
  const a = user("a","Repair the amber receipt")
  const b = reply("b","Verified 4 tests passed.\nNext: check the reference.")
  begin([a]).finish([a,b],"answered")
  const c = user("c","Continue")
  assert.equal(begin([a,b,c],"agy","two").background,"")
  assert.equal(begin([a,b,c],"agy","one","other").background,"")
  const turn = begin([a,b,{id:"idle",type:"idle"},c],"agy")
  assert.match(turn.background,/amber receipt/)
  assert.match(turn.background,/Next: check the reference/)
  assert.match(turn.background,/4 tests passed/)
  assert.doesNotMatch(turn.background,/PRIVATE_RESULT/)
  const native = turn.native([a,b,c])
  assert.equal(native[0],a)
  assert.equal(native[1],b)
  assert.match(native[2].text,/amber receipt/)
  const checkpointLine = native[2].text.split("\n")[0].split("): ")[1]
  assert.deepEqual(JSON.parse(checkpointLine), JSON.parse(turn.background))
  assert.equal(Object.hasOwn(JSON.parse(turn.background), "blocker"), false)
  assert.ok(native[2].text.endsWith("\nContinue"))
  assert.equal(c.text,"Continue")
  const d = reply("d","Never reuse unfinished output")
  turn.finish([a,b,c,d],"interrupted")
  const e = user("e","Continue")
  const resumed = begin([a,b,c,d,e],"agy")
  assert.match(resumed.background,/interrupted/)
  assert.match(resumed.background,/amber receipt/)
  assert.doesNotMatch(resumed.background,/unfinished output/)
  resumed.finish([a,b,c,d,e],"failed")
  const f = user("f","Resume")
  assert.doesNotMatch(begin([a,b,c,d,e,f]).background,/amber receipt/)
  for (const summary of ["Compacted.", "Compacted. **Next:** verify the receipt.", "Remaining work:\n1. verify the receipt."]) {
    const answer = reply("b",'"'.repeat(700)+"\nNext: verify the receipt.")
    begin([a]).finish([a,answer],"answered")
    const compact = user("i","Compact")
    const done = reply("j",summary)
    begin([a,answer,compact]).finish([a,answer,compact,done],"answered")
    const checkpoint = JSON.parse(begin([a,answer,compact,done,c],"agy").background)
    assert.equal(checkpoint.objective,a.text)
    assert.match(checkpoint.next,/verify the receipt/)
  }
  const noisy = reply("b",'"'.repeat(700)+"\nNext: "+'\\'.repeat(400))
  begin([a]).finish([a,noisy],"answered")
  const bounded = begin([a,noisy,c],"agy").background
  assert.ok(bounded.length<=2200)
  assert.equal(JSON.parse(bounded).objective,a.text)
  const marker = {id:"k",type:"compaction",status:"completed",summary:"No task here"}
  begin([a]).finish([a,b],"answered")
  compactTransfer([a,b],[marker],"one",root,"here","build")
  assert.equal(JSON.parse(begin([marker,c],"agy").background).objective,a.text)
  begin([a]).finish([marker,b],"answered")
  assert.equal(JSON.parse(begin([marker,b,c],"agy").background).objective,a.text)
  begin([a]).finish([a,b],"answered")
  assert.equal(JSON.parse(begin([a,b,{id:"sw",type:"model-switched"},c],"agy").background).objective,a.text)
  begin([a]).finish([a,b,{id:"sw2",type:"agent-switched"}],"answered")
  assert.equal(JSON.parse(begin([a,b,{id:"sw3",type:"location-switched"},c],"agy").background).objective,a.text)
  begin([a]).finish([a,b],"answered")
  compactTransfer([a,d],[marker],"one",root,"here","build")
  assert.equal(begin([marker,c],"agy").background,"")
  for (const command of ["/compact","Compact Antigravity context","Please compress the chat.","Compact context?"]) {
    assert.equal(isLocalHandoffCompaction(command), true)
    const control = user("control",command)
    for (const receipt of [
      "Antigravity handoff is already compact. No Google call.",
      "No local Antigravity handoff was shortened. The hosted conversation was not compacted. No Google call.",
    ]) {
      begin([a]).finish([a,b],"answered")
      const ack = reply("ack",receipt)
      begin([a,b,control],"agy").finish([a,b,control,ack],"answered")
      assert.equal(JSON.parse(begin([a,b,control,ack,c],"agy").background).objective,a.text)
    }
  }
  for (const prose of ['"Compact the chat"', "Do not compact the chat.", "Explain how to compact the chat.", "Compact the chat and check the tests."]) {
    assert.equal(isLocalHandoffCompaction(prose), false)
  }
  const exchange = (id:string,input:string,output:string,prior:unknown[]=[]) => {
    const ask = user(id,input), response = reply(id+"-reply",output)
    const turn = begin([...prior,ask])
    turn.finish([...prior,ask,response],"answered")
    return {turn,items:[ask,response]}
  }
  const goal = exchange("goal","Overall goal: Ship the receipt editor\nTask: Build preview","Done: initial draft.")
  const choice = exchange("choice","Decision: Keep it offline","Understood.",goal.items)
  const task = exchange("task","Subtask: Check rendering","Done: rendered sample.",choice.items)
  const fix = exchange("fix","Actually, use amber instead of cyan","Completed: amber rendering.\nVerified preview.\nBlocked on: sample approval.\nNext: inspect borders.",task.items)
  const aside = exchange("aside","Quick question: what is a pixel?","Done: unrelated.\nNext: explain vectors.",fix.items)
  const short = exchange("short","Compact","Compacted.",aside.items)
  const handoff = JSON.parse(begin([...short.items,user("resume","Alright continue")],"agy").background)
  assert.equal(handoff.goal,"Ship the receipt editor")
  assert.equal(handoff.objective,"Check rendering")
  assert.match(handoff.correction,/amber instead of cyan/)
  assert.match(handoff.decision,/offline/)
  assert.match(handoff.completed,/amber rendering/)
  assert.match(handoff.blocker,/sample approval/)
  assert.match(handoff.next,/inspect borders/)
  assert.match(handoff.verification,/Verified preview/)
  assert.doesNotMatch(JSON.stringify(handoff),/vectors|unrelated/)
  for (const wording of [
    "Please continue with the integration.",
    "Could you pick up where we left off?",
    "All right, from that point continue with the goals we listed.",
    "Okay, please resume the work.",
  ]) {
    begin([a]).finish([a,b],"answered")
    const resumed = exchange("polite",wording,"Done: checked the reference.\nNext: verify the result.",[a,b])
    assert.equal(JSON.parse(resumed.turn.background).objective,a.text)
    const checkpoint = JSON.parse(begin([...resumed.items,c],"agy").background)
    assert.equal(checkpoint.objective,a.text)
    assert.match(checkpoint.next,/verify the result/)
  }
  for (const wording of ["Please document the integration.", "Okay, test the new renderer."]) {
    begin([a]).finish([a,b],"answered")
    const independent = exchange("independent",wording,"Done: independent request.",[a,b])
    assert.equal(independent.turn.background,"")
    assert.equal(JSON.parse(begin([...independent.items,c],"agy").background).objective,wording)
  }
  begin([a]).finish([a,b],"answered")
  const statedTask = exchange("stated","Please continue.\nTask: Verify the new renderer","Done: checked rendering.",[a,b])
  assert.equal(JSON.parse(begin([...statedTask.items,c],"agy").background).objective,"Verify the new renderer")
  const fresh = exchange("fresh","New goal: Publish a guide","Next: write chapter one.")
  const replacement = exchange("change","New goal: Design a poster","Done: selected font.",fresh.items)
  assert.equal(replacement.turn.background,"")
  assert.doesNotMatch(begin([...replacement.items,c],"agy").background,/guide|chapter/)
  const note = user("g","Project note: Decision: keep cyan")
  const saved = reply("h","Project note saved locally")
  begin([note]).finish([note,saved],"answered")
  assert.equal(begin([note,saved,e]).background,"")
  const files = [...new Bun.Glob("**/*.md").scanSync({cwd:root+"/.transfers",absolute:true})]
  assert.equal(files.filter(f => f.endsWith("HANDOFF.md")).length,3)
  assert.equal(files.filter(f => readFileSync(f,"utf8").includes("keep cyan")).length,1)
  for (const f of files) {
    assert.equal(statSync(f).mode & 0o777,0o600)
    assert.doesNotMatch(readFileSync(f,"utf8"),/PRIVATE_RESULT/)
  }
} finally { rmSync(root,{recursive:true,force:true}) }
