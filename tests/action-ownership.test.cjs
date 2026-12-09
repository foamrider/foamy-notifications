const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const {execFileSync} = require('node:child_process')
const {fixture, observe, retainedFixture, commandFixture, loadService} = require('./action-fixture.cjs')
const plain = value => JSON.parse(JSON.stringify(value))
const outlook = {app:'Vivaldi',desktopEntry:'vivaldi-stable',body:'outlook.office.com\nTest notification'}

function queuedActions(s) {
 const sent=[]
 Object.assign(s,{lastError:"",runningJob:null,helperStopping:false,helperUnavailable:false,nextJobId:0,
  popupQueueLimit:128,popupWriteLimit:64,popupQueueByteLimit:1048576,popupWriteByteLimit:786432,popupPayloadLimit:131072,
  helperJobDeadline:{restart(){},stop(){}},helperProc:{running:true,write(line){sent.push(JSON.parse(line))}},
  acceptNormalizedImages(){},Features:require('./qml-js.cjs')('Features.js'),imagesDir:'/private/images',
  FoamyNative:{UNAVAILABLE_TEXT:'unavailable'}})
 loadService(s,['timestampForReplacement','separateHandlingReplacement','writeSilenced','enqueuePopupJob','enqueueHelperJob','rejectPopupFileJob','reportPersistenceError','runNextPopupFileJob','helperReplied','writeHistoryFile'])
 return {sent,reply(ok=true,out=''){s.helperReplied(JSON.stringify({id:s.runningJob.id,ok,out}))}}
}

test('an empty Center probe waits for a popup action on a row without a live default',()=>{
 const {state:s,row,events,jobs}=fixture()
 s.popupModel={count:0}
 const member='10-2',other={...row,key:'11-3',keys:['11-3',member]}
 s.activateGroup({...row,keys:[row.key,member]},'default')
 s.activateGroup(other,'default')
 assert.equal(jobs.length,2)
 assert.equal(s.invokeCenterDefault(member,''),'busy')
 assert.equal(jobs[0].command,'focus')
 assert.equal(s.invokeCenterDefault(row.key,''),'busy')
 jobs.shift().done(false)
 assert.equal(s.invokeCenterDefault(member,''),'busy','the second group still owns this member')
 jobs.shift().done(false)
 assert.equal(s.invokeCenterDefault(member,''),'unavailable')
 assert.equal(s.invokeCenterDefault(row.key,''),'unavailable')
 assert.deepEqual(events,[])
})

test('a refused command reports failure and can be accepted once the helper recovers',()=>{
 const {state:s,events,row,ref,launched}=commandFixture()
 const revision=observe(s,row,ref),q=queuedActions(s)
 s.helperUnavailable=true
 assert.equal(s.invokeCenterAction('10-1','0',revision),'failed')
 assert.deepEqual(events,[]);assert.equal(s.busyKeys['10-1'],undefined)
 s.helperUnavailable=false
 assert.equal(s.invokeCenterAction('10-1','0',revision),'invoked')
 assert.equal(q.sent.length,1);q.reply()
 assert.equal(launched.length,1)
})

test('a queued site fallback checks the original offer before writing to the helper',()=>{
 const {state:s,events,row,ref}=retainedFixture()
 Object.assign(row,outlook);ref.actions=[]
 const revision=observe(s,row,ref),q=queuedActions(s)
 s.enqueueHelperJob('read',{})
 assert.equal(s.invokeCenterDefault('10-1',revision),'invoked')
 s.processes[0].done(false)
 assert.equal(s.popupFileQueue.length,1)
 ref.summary='Replacement'
 s.enqueueHelperJob('sweep',{})
 q.reply()
 assert.deepEqual(q.sent.map(job=>job.op),['read','sweep'],'the obsolete focus never reached the worker')
 assert.equal(s.busyKeys['10-1'],undefined)
 q.reply()
 s.refreshPopup(ref,1,10)
 assert.equal(s.invokeCenterDefault('10-1',s.centerActionList()['10-1'].revision),'invoked')
 s.processes[1].done(false)
 assert.equal(q.sent.at(-1).op,'focus','a fresh click can use the fallback')
 q.reply(true,'focused');q.reply()
 assert.deepEqual(events,['center','remove','closed'])
})

for(const firstWritePending of [true,false]) test(
 'the newest replacement survives a restarting command when its predecessor is '+(firstWritePending?'queued':'acknowledged before refresh'), t=>{
 const {state:s,row,ref,launched}=commandFixture(),q=queuedActions(s)
 const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'foamy-handling-'))
 t.after(()=>fs.rmSync(tmp,{recursive:true,force:true}))
 const helper=path.join(__dirname,'../bin',os.machine(),'foamy-notifications-helper')
 const run=(op,data)=>{
  const request=path.join(tmp,'request')
  fs.writeFileSync(request,JSON.stringify(data))
  const fd=fs.openSync(request,'r')
  try {
   return execFileSync(helper,[op],{stdio:[fd,'pipe','pipe'],encoding:'utf8',
    env:{HOME:tmp,XDG_STATE_HOME:tmp,PATH:''},timeout:5000})
  } finally {fs.closeSync(fd)}
 }
 const complete=()=>{const {op,data}=q.sent.at(-1);q.reply(true,run(op,data))}
 const pending=new Set(),notified=[]
 s.Qt.callLater=fn=>pending.add(fn)
 const flush=()=>{const callbacks=[...pending];pending.clear();callbacks.forEach(fn=>fn())}
 s.notifyCenter=keys=>notified.push(...keys)
 s.updateSignals=['hintsChanged']
 ref.actionsChanged={connect(){}}
 let changed
 ref.hintsChanged={connect(fn){changed=fn}}
 const oldKey='10-1',revision=observe(s,row,ref)
 s.watchForUpdates(ref,row)
 s.retainHistoryAction(row,ref);s.writeHistoryFile(row);complete()
 assert.equal(s.invokeCenterAction(oldKey,'0',revision),'invoked')
 const forget=q.sent.at(-1)
 assert.equal(forget.op,'forget')
 const diskReply=run(forget.op,forget.data)
 ref.hints={'omarchy-exec-argv':'["fixture","fresh"]'}
 changed()
 // Deliver the acknowledgement before Qt flushes the grouped property updates.
 q.reply(true,diskReply)
 flush()
 const freshKey=s.liveKeys[1]
 assert.ok(freshKey && freshKey!==oldKey,'the accepted operation must leave a live replacement')
 assert.equal(ref.tracked,true)
 assert.equal(s.busyKeys[oldKey],undefined)
 assert.deepEqual(notified,[oldKey])
 assert.deepEqual(launched,[],'a shell-restarting command must wait for the replacement file')
 assert.equal(q.sent.at(-1).op,'write')
 // The sender updates the replacement again before its first disk acknowledgement.
 ref.summary='Second update'
 ref.hints={'omarchy-exec-argv':'["fixture","latest"]'}
 changed()
 if(firstWritePending)flush()
 complete()
 assert.deepEqual(launched,[],'the command must wait for the latest observed update')
 flush()
 assert.equal(q.sent.at(-1).op,'write')
 complete()
 assert.deepEqual(plain(launched),[['omarchy-shell','-q','foamy.zendesk','viewInZendesk','4821:5']])
 const restored=JSON.parse(run('read',{history:true}))
 assert.equal(s.NotificationLogic.imageStem(restored),freshKey)
 assert.equal(restored.summary,'Second update')
 assert.equal(restored.actionRevision,s.centerActionList()[freshKey].revision)
 assert.deepEqual(fs.readFileSync(path.join(tmp,'foamy-notifications','handled'),'utf8').trim().split('\n'),[oldKey])
 assert.equal(s.invokeCenterDefault(oldKey,revision),'stale')
 assert.equal(s.invokeCenterDefault(freshKey,restored.actionRevision),'invoked')
 complete()
 assert.deepEqual(plain(launched.at(-1)),['fixture','latest'])
})

test('an old popup completion leaves a newer click busy and its popup write queued', ()=>{
 for(const forgetSucceeded of [true,false]) {
  const {state:s,row,ref,launched}=commandFixture(), q=queuedActions(s)
  const revision=observe(s,row,ref),rows=[{...row}]
  Object.assign(s,{
   popupModel:{get count(){return rows.length},get:i=>rows[i],remove:i=>rows.splice(i,1),
    setProperty(i,role,value){rows[i][role]=value}},
   popupQueue:{retire(){}},normalizedImages:{},imageWriteVersions:{},nextImageWriteVersion:0,
   waitingKeys:{},shownDeadlines:{},replayKeys:{},durationFor:()=>5000,restartLifetime(){},
   updateSignals:['hintsChanged']
  })
  loadService(s,['removeKeys','removePopup','persistPopupFile','forgetNormalizedImages'])
  let changed
  ref.actionsChanged={connect(){}}
  ref.hintsChanged={connect(fn){changed=fn}}
  s.watchForUpdates(ref,row)
  s.enqueueHelperJob('read',{})
  assert.equal(s.invokeCenterDefault('10-1',revision),'invoked')
  ref.hints={'omarchy-exec-argv':'["fixture","intermediate"]'}
  changed()
  ref.hints={'omarchy-exec-argv':'["fixture","replacement"]'}
  changed()
  const freshKey=s.liveKeys[1], fresh=s.centerActionList()[freshKey]
  assert.notEqual(freshKey,'10-1','a forget waiting behind another job still owns its key')
  assert.equal(s.invokeCenterDefault(freshKey,fresh.revision),'invoked')
  q.reply()
  assert.equal(q.sent.at(-1).op,'forget')
  q.reply(forgetSucceeded)
  assert.equal(s.busyKeys[freshKey],true,'the old completion released the new click')
  assert.equal(s.busyKeys['10-1'],undefined)
  assert.equal(s.popupModel.count,1)
  assert.equal(ref.tracked,true)
  assert.deepEqual(launched,[])
  const write=q.sent.at(-1)
  assert.equal(write.op,'write','old completion cancelled the replacement write')
  assert.equal(s.NotificationLogic.imageStem(write.data.entry),freshKey)
  q.reply(true,'{}')
  assert.deepEqual(launched,[],'acknowledging an intermediate popup write must not start the old command')
  assert.equal(q.sent.at(-1).op,'write')
  assert.equal(q.sent.at(-1).data.entry.execArgv, '["fixture","replacement"]')
  q.reply(true,'{}')
  assert.deepEqual(Object.keys(s.replacementWrites),[])
  assert.equal(launched.length,forgetSucceeded?1:0,'a failed forget must never launch the old command')
  assert.deepEqual(q.sent.at(-1).data.keys,[freshKey])
  q.reply()
  assert.deepEqual(plain(launched.at(-1)),['fixture','replacement'])
  assert.deepEqual(Object.keys(s.busyKeys),[])
  assert.equal(s.popupModel.count,0)
 }
})
