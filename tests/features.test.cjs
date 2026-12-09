const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const load = require('./qml-js.cjs')
const features = load('Features.js')
const security = load('Security.js')
test('offers detect codes and meeting links without mistaking origins or build numbers for actions',()=>{
 assert.equal(features.offers({app:'Chat',summary:'Verification code: 482 913',body:''}).code,'482913')
 assert.equal(features.offers({app:'Chat',summary:'VS Code build 481234',body:'412 passed'}).code,'')
 assert.equal(features.offers({app:'Vivaldi',summary:'Hello',body:'<a href="https://teams.microsoft.com">Teams</a>\nMessage'}).link,'')
 assert.equal(features.offers({app:'Vivaldi',summary:'Meeting',body:'<a href="https://teams.microsoft.com">Teams</a>\nJoin https://meet.google.com/abc-defg-hij'}).meeting,true)
 assert.equal(features.offers({app:'Chat',summary:'Verification &lt;b&gt;482913&lt;/b&gt;',body:''}).code,'482913')
 assert.equal(features.offers({app:'Chat',summary:'OTP &#52;&#56;&#50;&#57;&#49;&#51;',body:''}).code,'482913')
 // A product name, a build number and a year are not codes; an alphanumeric code is.
 assert.equal(features.offers({app:'Terminal',summary:'Claude Code finished',body:'Build 4821 passed'}).code,'')
 assert.equal(features.offers({app:'Chat',summary:'Verification code',body:'Valid until 2026'}).code,'')
 assert.equal(features.offers({app:'Chat',summary:'Use code A9F3K2',body:''}).code,'A9F3K2')
 // A plain link drops the sentence's period; a link with credentials is not offered.
 const link=features.offers({app:'Mail',summary:'Review',body:'See https://example.com/pr/1.'})
 assert.equal(link.link,'https://example.com/pr/1');assert.equal(link.meeting,false)
 assert.equal(features.offers({app:'Mail',summary:'Review',body:'See https://user:pw@example.com/'}).link,'')
 // Firefox sends the page's own body: a link on its first line belongs to the message.
 const firefox=features.offers({app:'Firefox',desktopEntry:'firefox',summary:'Standup',body:'https://meet.google.com/abc-defg-hij\nJoin now'})
 assert.equal(firefox.link,'https://meet.google.com/abc-defg-hij');assert.equal(firefox.meeting,true)
 // Anchor-tag meeting links use the same host set as plain-text links (including whereby.com and meet.jit.si).
 for(const url of ['https://whereby.com/room','https://meet.jit.si/standup','https://us02web.zoom.us/j/123']) {
  const hit=features.offers({app:'Mail',summary:'Standup',body:`<a href="${url}">Join</a>`})
  assert.equal(hit.link,url);assert.equal(hit.meeting,true,url)
 }
 const nonMeetingAnchor=features.offers({app:'Mail',summary:'Review',body:'<a href="https://example.com/pr/1">Open</a>'})
 assert.equal(nonMeetingAnchor.link,'https://example.com/pr/1');assert.equal(nonMeetingAnchor.meeting,false)
})
test('a code that straddles the edge of its keyword context is read whole, for copy and redaction',()=>{
 // The code starts one character before the context after "code" ends (72
 // characters on): cut there, it read as "4" and offered nothing.
 const late={app:'Mail',summary:'Account',body:'Your sign-in code is below. Enter it on the device that asked, within 10 short minutes: 482913'}
 const offered=features.offers(late)
 assert.equal(offered.code,'482913');assert.equal(offered.codes,'482913')
 const saved=features.redact(late)
 assert.equal(saved.body,'Code hidden from history');assert.doesNotMatch(JSON.stringify(saved),/482913/)
 // An order number that starts before the context (24 characters before the
 // keyword) is not a code: cut there, its tail "91374" was offered for copy.
 assert.equal(features.offers({app:'Shop',summary:'Shop',body:'Order 48291374 has shipped; your verification code follows'}).codes,'')
})
test('a code crossing the left edge is hidden in storage without offering its suffix',()=>{
 const row={app:'Mail',summary:'Account',body:'48291374 is what you type. Code expires soon'}
 assert.equal(features.offers(row).code,'')
 assert.doesNotMatch(JSON.stringify(features.redact(row)),/48291374/)
})
test('a browser origin cannot move an offered verification code outside redaction',()=>{
 const row={app:'Chromium',summary:'Your verification code',body:'https://accounts.example.org\nEnter these digits on the device you used to sign in within a minute: 482913'}
 assert.equal(features.offers(row).code,'482913')
 assert.doesNotMatch(JSON.stringify(features.redact(row)),/482913/)
})
test('redaction keeps identity but removes secrets from every persisted string and image hint',()=>{
 const row={timestamp:123,originalId:2,app:'482913',appIcon:'/tmp/482913.png',summary:'Your verification code',body:'482913',execArgv:'["open","482913"]',image:'/tmp/482913.png',actionsJson:'[]'}
 row.actionRevision='fixture.1'
 const saved=features.redact(row,'fixture.1')
 assert.equal(saved.actionRevision,'fixture.1')
 assert.equal(features.redact(row,'fixture.2').actionRevision,undefined)
 assert.equal(features.redact({...row,actionRevision:'482913'}).actionRevision,undefined)
 assert.equal(saved.timestamp,123);assert.equal(saved.originalId,2)
 assert.doesNotMatch(JSON.stringify(saved),/482913/)
 assert.equal(saved.summary,'Verification code')
 assert.equal(row.body,'482913')
 assert.equal(features.redact({summary:'Build 482913',body:'Complete'}).body,'Complete')
})
test('external destinations reject command schemes, credentials, controls and encoded ambiguities',()=>{
 for(const value of ['file:///tmp/file','javascript:alert(1)','https://user:password@example.test','https://127.0.0.1','https://example.test/%250a','https://example.test/\nsecret','https://example.test/\\evil']) assert.equal(security.safeHttpUrl(value),'')
 assert.equal(security.safeHttpUrl('https://example.test/path?a=b'),'https://example.test/path?a=b')
})
test('snoozes expire and are bounded; source names come from leading browser identity only',()=>{
 assert.equal(features.source({app:'Vivaldi',body:'https://teams.microsoft.com\nHello'}),'web:teams.microsoft.com')
 assert.equal(features.source({app:'Chat',body:'https://teams.microsoft.com'}),'app:Chat')
 assert.equal(features.source({app:'Firefox',desktopEntry:'firefox',body:'status.example.com\nis down'}),'app:Firefox')
 assert.deepEqual(JSON.parse(JSON.stringify(features.quietState({'*':2000,'app:Chat':3000,'app:Expired':999,'../escape':2000,'app:Far':100000000},1000))),{'*':2000,'app:Chat':3000})
 const future=Object.fromEntries(Array.from({length:128},(_,i)=>["future:"+i,3000]))
 assert.equal(features.quietState({...future,"app:Chat":3000},1000)["app:Chat"],3000)
 assert.equal(features.isSharing({'media.class':'Video/Source','media.name':'xdph-streaming-1'}),true)
 assert.equal(features.isSharing({'media.class':'Video/Source','media.name':'Camera'}),false)
})
test('source snooze archives matching cards and preserves unrelated cards and DND bypass',()=>{
 const source=fs.readFileSync(path.join(__dirname,'../Service.qml'),'utf8')
 const rows=[{app:'Chat',timestamp:1,originalId:1},{app:'Mail',timestamp:2,originalId:2}],hidden=[]
 const state=vm.createContext({Features:features,NotificationLogic:require('../NotificationLogic.js'),NotificationUrgency:{Critical:2},preferences:{dndSilenceCritical:false},doNotDisturb:false,snoozes:{},busyKeys:{},popupModel:{get:i=>rows[i],count:2},dismissPopup:i=>hidden.push(i),settingsWriter:{stage(){}},pluginDir:"/plugin",settingsState:{phase:"writable",revision:"loaded"},Date})
 state.settingsLoading=false
 state.service=state
 for(const name of ['isQuiet','shouldArchiveSilenced','snoozeSource','shouldBypassDnd','resumeSnoozes','stageSettings']) {
  const start=source.indexOf('  function '+name+'(');vm.runInContext(source.slice(start,source.indexOf('\n  }',start)+4),state)
 }
 assert.equal(state.snoozeSource('app:Chat',30),'ok');assert.deepEqual(hidden,[0])
 assert.equal(state.isQuiet(rows[0]),true);assert.equal(state.isQuiet(rows[1]),false)
 assert.equal(state.isQuiet({app:'omarchy-action',urgency:2}),false)
 state.resumeSnoozes();assert.equal(state.isQuiet(rows[0]),false)
 assert.equal(state.snoozeSource('app:Chat',-1),'invalid')
 // At most 128 snoozed sources: a new one is refused, an existing one renews.
 state.snoozes={}
 for(let i=0;i<128;i++) state.snoozes['app:App'+i]=Date.now()+60000
 assert.equal(state.snoozeSource('app:New',30),'full')
 assert.equal(state.snoozeSource('app:App0',30),'ok')
 // A card with an action in progress is not hidden by a snooze.
 state.snoozes={};hidden.length=0;state.busyKeys={'1-1':true}
 assert.equal(state.snoozeSource('app:Chat',15),'ok');assert.deepEqual(hidden,[])
})
test('clipboardProc uses pluginDir path and settles once on both failed start and normal exit',()=>{
 const source=fs.readFileSync(path.join(__dirname,'../Service.qml'),'utf8')
 const finished=[],errors=[]
 const proc={inFlight:false,entryKey:'',value:'',mode:'copy',stdinEnabled:true,running:false}
 const FoamyNative=require('../kit/node-loader.cjs').load('FoamyNative')
 const qtUrl=p=>'file:///tmp/foamy%20path/foamy.notifications/'+(p==='.'?'':p)
 const ctx=vm.createContext({
  Features:features,Security:security,NotificationLogic:require('../NotificationLogic.js'),FoamyNative,
  Qt:{resolvedUrl:qtUrl},
  pluginDir:FoamyNative.localPath(qtUrl('.')),displayGroups:[{key:'1-1',summary:'Your code is 482913',body:''}],
  busyKeys:{},clipboardSecret:'',clipboardCopiedKey:'',
  clipboardExpiry:{restarts:0,restart(){this.restarts++}},clipboardProc:proc,
  finishAction:(key,err)=>finished.push([key,err]),reportPersistenceError:msg=>errors.push(msg)
 })
 ctx.service=ctx
 for(const name of ['featureAction','startClipboard','finishClipboard']) {
  const start=source.indexOf('  function '+name+'(')
  assert.notEqual(start,-1,`missing ${name}`)
  vm.runInContext(source.slice(start,source.indexOf('\n  }',start)+4),ctx)
 }
 const block=source.slice(source.indexOf('    id: clipboardProc'),source.indexOf('\n  }',source.indexOf('    id: clipboardProc')))
 const cmdExpr=block.match(/command:\s*(\[[^\n]+\])/)[1]
 assert.deepEqual(Array.from(vm.runInContext(cmdExpr,Object.assign(vm.createContext({service:ctx,Qt:{resolvedUrl:qtUrl}}),proc))),['bash','/tmp/foamy path/foamy.notifications/bin/notification-clipboard','copy'])
 // Failed start (running -> false with no onExited): clears secret value and settles the card error once.
 ctx.featureAction({key:'1-1'},'code','482913')
 assert.equal(proc.running,true);assert.equal(proc.value,'482913')
 proc.running=false;ctx.finishClipboard(127,0);ctx.finishClipboard(127,0)
 assert.deepEqual(finished,[['1-1','Could not copy the code. Check wl-copy and try again.']])
 assert.equal(proc.value,'');assert.equal(ctx.clipboardSecret,'')
 // Normal exit (onExited(0,0), followed by onRunningChanged(!running)): stores secret once.
 finished.length=0
 ctx.featureAction({key:'1-1'},'code','482913')
 proc.running=false;ctx.finishClipboard(0,0);ctx.finishClipboard(127,0)
 assert.deepEqual(finished,[['1-1','']])
 assert.equal(ctx.clipboardSecret,'482913');assert.equal(ctx.clipboardCopiedKey,'1-1');assert.equal(ctx.clipboardExpiry.restarts,1)
 // Clear failure on expiry reports persistence error and drops retained secret once.
 ctx.startClipboard('clear','',ctx.clipboardSecret)
 proc.running=false;ctx.finishClipboard(127,0);ctx.finishClipboard(127,0)
 assert.equal(errors.length,1);assert.equal(ctx.clipboardSecret,'');assert.equal(ctx.clipboardCopiedKey,'')
})
