const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path')
const source=fs.readFileSync(path.join(__dirname,'../Service.qml'),'utf8')
// Loads Service.qml's function `name` into the test's context.
function load(state,name) {
 const start=source.indexOf(`  function ${name}(`);assert.notEqual(start,-1,name)
 vm.runInContext(source.slice(start,source.indexOf('\n  }',start)+4),state)
}
function fixture() {
 const jobs=[],events=[]
 const state=vm.createContext({popupFileQueue:[],runNextPopupFileJob(){},busyKeys:{},actionErrors:{},handledKeys:{},liveRefs:{},liveKeys:{},retainedHistory:{},deferredMoves:{},centerEnabled:true,historyLimit:100,centerActionLifetime:86400000,now:1000,pokes:0,helper:'helper',preferences:{browserMappings:[]},console,
  NotificationLogic:{...require('../NotificationLogic.js')},BrowserIdentity:require('../BrowserIdentity.js'),isRestoredRow:()=>false,
  omarchyPath:'/omarchy',processes:[],appWindowBrowsers:{vivaldi:true,chromium:true,'google-chrome':true,chrome:true,brave:true,'microsoft-edge':true,msedge:true},
  siteFocusProcess:{createObject:(parent,props)=>{const proc={...props,done:null,running:false,destroyed:0,destroy(){proc.destroyed++}};state.processes.push(proc);return proc}},
  Qt:{callLater:f=>f()},
  // A full queue (state.refuse) calls back at once and returns false, like enqueuePopupJob.
  enqueueHelperJob:(op,data,done)=>{if(state.refuse){if(done)done(false,'');return false};jobs.push({command:op,done:done||null,payload:JSON.stringify(data)});return true},
  notifyCenter:()=>events.push('center'),centerActionsChanged(){state.pokes++},removeKeys:()=>events.push('remove'),scheduleRebuild(){},Util:{execArgv:()=>events.push('launch')},
  // Command approval (Service.runCommand): nothing is approved unless a test says so.
  approvedCommands:[],approvedPresets:[],removedPresets:[],approvalsState:'ready',approvalsError:'',approvalRequest:null,approvalSerial:0,approvalArmed:false,approvalSeen:false,approvalSaving:false,approvalSaveFailed:false,approvalChoice:2,
  approvalsIssued:0,approvalsRetries:0,refuse:false,helperUnavailable:false,FoamyNative:{UNAVAILABLE_TEXT:'no helper'},
  approvalOrigin:null,approvalPointerClear:false,activationPointer:null,pointerAt:null,approvalZone:32,
  approvalCheck:null,approvalChecks:0,approvalCheckLate:{running:false,restart(){this.running=true},stop(){this.running=false}},
  approvalsRetry:{interval:0,running:false,restart(){this.running=true},stop(){this.running=false}},
  approvalArm:{restart(){},stop(){}},keyboardMode:false,stopKeyboard(){state.keyboardMode=false},pokeCenter:what=>events.push('poke:'+what),reportPersistenceError(){},displayGroups:[]})
 Object.defineProperty(state,'approvalDisplay',{get:()=>state.approvalRequest?state.NotificationLogic.commandDisplay(state.approvalRequest.argv):{text:'',fits:true}})
 // The prompt's output, by Service.qml's own binding: the clicked one, else
 // where its card shows (`shownOn` here, else every output: monitor "all").
 state.targetMonitors=['TEST-1','TEST-2']
 state.showsGroupOn=name=>(state.shownOn?[state.shownOn]:state.targetMonitors).indexOf(name)>=0
 const screenBinding=/\n  readonly property string approvalScreen: (.*)\n/.exec(source);assert.ok(screenBinding)
 vm.runInContext(`Object.defineProperty(this,'approvalScreen',{get(){return ${screenBinding[1]}}})`,state)
 // Service.qml's own binding.
 const always=/\n  readonly property string approvalAlwaysUnavailable: (.*)\n/.exec(source);assert.ok(always)
 vm.runInContext(`Object.defineProperty(this,'approvalAlwaysUnavailable',{get(){return ${always[1]}}})`,state)
 state.service=state
 state.actionNow=()=>state.now
 for(const name of ['cancelPendingWrites','retainHistoryAction','releaseHistoryAction','releaseHistoryKeys','releaseHistoryBefore','invokeLiveAction','invokeCenterDefault','centerRow','centerButtons','centerActionList','invokeCenterAction','expireCenterActions','activateGroup','activateSender','siteFocusCandidate','regexLiteral','focusSiteWindow','finishSiteFocus','siteRowFocus','dismissGroup','commitHandled','finishAction','pruneHandledKeys','deleteDeferredArchives','runExecAction',
  'commandRequest','currentCommand','runCommand','checkCommand','finishCheck','launchCommand','approvalListed','openApproval','closeApproval','checkApproval','answerApproval','reportApprovals','acceptApprovals','loadApprovals','approvalList','removeApproval','groupFor','approvalHolds','endCheck','senderWithdrew','advanceLifetimes','pinnedGroup',
  'approvalsJob','rejectApprovals','retryApprovals','sameNotification','groupHolding','outputForApproval','screenShowing','notePointer','clearActivationPointer','pointerLeft','dropRetained']) load(state,name)
 const row={key:'1-1',keys:['1-1'],originalId:1,app:'Test'}
 // The card on screen: popup clicks resolve their command from it.
 state.displayGroups=[row]
 return {state,jobs,events,row}
}
// The file holds these argvs (Always allow, or the user's own edit). The
// helper answers each click's `allowed` job from the file as it is then
// (settle), never from what Service.qml last read.
const approve=(state,...argvs)=>{state.file=argvs;state.approvedCommands=argvs}
const kinds=jobs=>jobs.map(job=>job.command)
// Answers every pending `allowed` job: as the helper would from state.file
// and state.filePresets, or with `reply` (done's arguments) when given.
function settle(state,jobs,reply) {
 for(let i=0;i<jobs.length;) {
  if(jobs[i].command!=='allowed'){i++;continue}
  const [job]=jobs.splice(i,1),argv=JSON.stringify(JSON.parse(job.payload).argv)
  if(reply){job.done(...reply);continue}
  const commands=state.file||[],presets=state.filePresets||[],removedPresets=state.fileRemoved||[]
  job.done(true,JSON.stringify({commands,presets,removedPresets,allowed:[...commands,...presets].some(a=>JSON.stringify(a)===argv)}))
 }
}
test('X removal forgets the duplicate group without invoking any action',()=>{
 const {state,jobs,events,row}=fixture()
 state.preferences.closeButtonRemovesHistory=true
 row.keys=['1-1','2-2'];row.execArgv='["must-not-launch"]'
 state.liveRefs[1]={actions:[{identifier:'default',invoke(){events.push('invoke')}}]}
 state.popupFileQueue=[{writeKey:'1-1',payload:'obsolete snapshot'},{writeKey:'2-2',payload:'obsolete duplicate'},{writeKey:'3-3',payload:'other notification'}]
 state.dismissGroup(row,true)
 assert.equal(jobs[0].command,'forget');assert.deepEqual(JSON.parse(jobs[0].payload).keys,row.keys)
 assert.deepEqual(events,[])
 state.dismissGroup(row,true);state.dismissGroup(row,false);assert.equal(jobs.length,1)
 jobs.shift().done(true)
 assert.deepEqual(events,['center','remove'])
 assert.equal(state.handledKeys['1-1'],true);assert.equal(state.handledKeys['2-2'],true)
 assert.deepEqual(Array.from(state.popupFileQueue,job=>job.writeKey),['3-3'])
})
test('failed X removal keeps snapshots and permits retry',()=>{
 const {state,jobs,events,row}=fixture()
 state.preferences.closeButtonRemovesHistory=true
 state.popupFileQueue=[{writeKey:'1-1',payload:'prior snapshot'}]
 state.dismissGroup(row,true);jobs.shift().done(false)
 assert.deepEqual(events,[]);assert.equal(state.popupFileQueue.length,1)
 assert.equal(state.handledKeys['1-1'],undefined);assert.ok(state.actionErrors['1-1'])
 assert.equal(state.busyKeys['1-1'],undefined)
 state.dismissGroup(row,true);jobs.shift().done(true)
 assert.deepEqual(events,['center','remove'])
})
test('right-click always archives and X archives when the option is off',()=>{
 for(const [enabled,close] of [[true,false],[false,false],[false,true]]) {
  const {state,jobs,row}=fixture();const removed=[]
  state.preferences.closeButtonRemovesHistory=enabled
  state.removeKeys=(keys,reason)=>removed.push({keys,reason})
  state.dismissGroup(row,close)
  assert.equal(jobs.length,0);assert.deepEqual(removed,[{keys:row.keys,reason:'dismiss'}])
 }
})
test('failed focus retains history; retry forgets only after focus succeeds',()=>{
 const {state,jobs,events,row}=fixture()
 state.activateGroup(row,'default');assert.equal(jobs[0].command,'focus')
 jobs.shift().done(false);assert.equal(jobs.length,0);assert.deepEqual(events,[]);assert.equal(state.handledKeys['1-1'],undefined);assert.ok(state.actionErrors['1-1']);assert.equal(state.busyKeys['1-1'],undefined)
 state.activateGroup(row,'default');jobs.shift().done(true);assert.equal(jobs[0].command,'forget');assert.deepEqual(events,[])
 jobs.shift().done(true);assert.equal(state.handledKeys['1-1'],true);assert.deepEqual(events,['center','remove'])
})
test('a windowless sender closes on click without an error or a history removal',()=>{
 const {state,jobs,events,row}=fixture();const removed=[]
 state.removeKeys=(keys,reason)=>removed.push({keys,reason})
 state.activateGroup(row,'default');jobs.shift().done(true,'none\n','')
 assert.deepEqual(removed,[{keys:row.keys,reason:'dismiss'}]);assert.equal(jobs.length,0);assert.deepEqual(events,[])
 assert.equal(state.actionErrors['1-1'],undefined);assert.equal(state.busyKeys['1-1'],undefined);assert.equal(state.handledKeys['1-1'],undefined)
})
test('only a browser focus miss suggests browserMappings',()=>{
 for(const [reason,mapping] of [['browser',true],['ambiguous',false],['',false]]) {
  const {state,jobs,events,row}=fixture()
  state.activateGroup(row,'default');jobs.shift().done(false,'',reason)
  assert.equal(/browserMappings/.test(state.actionErrors['1-1']),mapping,reason);assert.deepEqual(events,[])
 }
})
test('missing or throwing non-default callbacks do not discard notifications',()=>{
 for (const actions of [[],[{identifier:'read',invoke(){throw Error('closed')}}]]) {
  const {state,jobs,events,row}=fixture();state.liveRefs[1]={actions}
  state.activateGroup(row,'read');assert.equal(jobs.length,0);assert.deepEqual(events,[]);assert.ok(state.actionErrors['1-1'])
 }
})
test('live callback runs before forgetting; failed persistence retains history',()=>{
 const {state,jobs,events,row}=fixture();state.liveRefs[1]={actions:[{identifier:'read',invoke(){events.push('invoke')}}]}
 state.popupFileQueue=[{writeKey:'1-1',payload:'prior snapshot'}]
 state.activateGroup(row,'read');assert.deepEqual(events,['invoke']);assert.equal(jobs[0].command,'forget')
 jobs.shift().done(false);assert.deepEqual(events,['invoke']);assert.equal(state.handledKeys['1-1'],undefined);assert.ok(state.actionErrors['1-1'])
 assert.equal(state.popupFileQueue.length,1)
 state.activateGroup(row,'read');jobs.shift().done(true)
 assert.equal(state.popupFileQueue.length,0)
})
test('shell-restarting commands retain their persist-before-launch ordering',()=>{
 const {state,jobs,events,row}=fixture();row.execArgv='["omarchy","restart","shell"]';approve(state,['omarchy','restart','shell'])
 state.activateGroup(row,'default');assert.deepEqual(kinds(jobs),['allowed'],'the helper is asked first')
 settle(state,jobs);assert.equal(jobs[0].command,'forget');assert.deepEqual(events,[])
 jobs.shift().done(true);assert.deepEqual(events,['center','launch','remove'])
})
test('the empty-history message closes without forgetting or focusing anything',()=>{
 const {state,jobs,events}=fixture(),removed=[]
 state.removeKeys=(keys,reason)=>removed.push({keys,reason})
 state.preferences.closeButtonRemovesHistory=true
 const row={key:'5--1',keys:['5--1'],originalId:-1,app:'omarchy-action',summary:'No recent notifications',timestamp:5}
 state.dismissGroup(row,true);state.activateGroup(row,'default')
 assert.equal(jobs.length,0);assert.equal(state.processes.length,0);assert.deepEqual(events,[])
 assert.deepEqual(removed,[{keys:row.keys,reason:'dismiss'},{keys:row.keys,reason:'dismiss'}])
})

function centerFixture(rows) {
 const f=fixture()
 f.state.popupModel={count:rows.length,get:i=>rows[i]}
 f.state.NotificationLogic.imageStem=row=>`${row.timestamp}-${row.originalId}`
 return f
}
test('center invokes only the exact live default action and handles one notification',()=>{
 const {state,jobs,events}=centerFixture([{timestamp:10,originalId:1}])
 state.liveRefs[1]={actions:[{identifier:'default',invoke(){events.push('invoke')}}]}
 assert.equal(state.invokeCenterDefault('9-1'),'unavailable')
 assert.equal(state.invokeCenterDefault('../bad'),'invalid')
 assert.deepEqual(events,[])
 assert.equal(state.invokeCenterDefault('10-1'),'invoked')
 assert.deepEqual(events,['invoke'])
 assert.equal(state.invokeCenterDefault('10-1'),'busy')
 assert.deepEqual(JSON.parse(jobs[0].payload).keys,['10-1'])
 jobs.shift().done(true)
 assert.deepEqual(events,['invoke','center','remove'])
})
test('center does not replay archived commands or restored and expired callbacks',()=>{
 for (const restored of [true,false]) {
  const {state,jobs,events}=centerFixture([{timestamp:10,originalId:1,execArgv:'["unsafe"]'}])
  state.isRestoredRow=()=>restored
  if(restored)state.liveRefs[1]={actions:[{identifier:'default',invoke(){events.push('wrong generation')}}]}
  assert.equal(state.invokeCenterDefault('10-1'),'unavailable')
  assert.deepEqual(events,[]);assert.equal(jobs.length,0)
 }
})

function retainedFixture() {
 const f=centerFixture([]),row={timestamp:10,originalId:1,app:'Vivaldi',transient:false}
 const ref={tracked:true,actions:[{identifier:'default',invoke(){f.events.push('invoke')}}],dismiss(){this.tracked=false;f.events.push('closed')}}
 f.state.liveRefs[1]=ref;f.state.liveKeys[1]='10-1'
 return {...f,row,ref}
}
test('history callback survives the popup and is released after successful handling',()=>{
 const {state,row,ref,jobs,events}=retainedFixture()
 assert.equal(state.retainHistoryAction(row,ref),true)
 assert.equal(state.invokeCenterDefault('10-1'),'invoked')
 assert.deepEqual(events,['invoke'])
 jobs.shift().done(true)
 assert.deepEqual(events,['invoke','center','remove','closed'])
 assert.equal(Object.keys(state.retainedHistory).length,0)
 assert.equal(state.liveRefs[1],undefined)
})
test('retention is bounded and cannot release a reused notification ID',()=>{
 const {state,row,ref}=retainedFixture();state.historyLimit=1
 state.retainHistoryAction(row,ref)
 const next={...row,timestamp:11,originalId:2},other={...ref}
 state.liveRefs[2]=other;state.liveKeys[2]='11-2';state.retainHistoryAction(next,other)
 assert.equal(ref.tracked,false);assert.deepEqual(Object.keys(state.retainedHistory),['11-2'])
 state.liveRefs[2]={...ref,tracked:true};state.liveKeys[2]='12-2'
 state.releaseHistoryAction('11-2')
 assert.equal(state.liveRefs[2].tracked,true);assert.equal(state.liveKeys[2],'12-2')
})
test('stock-only, transient, action-less and day-old notifications do not retain callbacks',()=>{
 for(const mode of ['stock','transient','none','old']) {
  const {state,row,ref}=retainedFixture()
  if(mode==='stock')state.centerEnabled=false
  if(mode==='transient')row.transient=true
  if(mode==='none')ref.actions=[]
  if(mode==='old')state.now=10+86400000
  assert.equal(state.retainHistoryAction(row,ref),false)
 }
})

const plain=value=>JSON.parse(JSON.stringify(value))
// Omarchy commands (a click and --action buttons) from a live notification:
// kept in memory, never read back from a file, for 24 hours.
function commandFixture() {
 const f=retainedFixture()
 f.ref.actions=[]
 f.row.execArgv='["omarchy-shell","-q","foamy.zendesk","show","4821"]'
 f.row.execActions=JSON.stringify([{label:'View in Zendesk',argv:['omarchy-shell','-q','foamy.zendesk','viewInZendesk','4821:5']},
  {label:'Mark as read',argv:['omarchy-shell','-q','foamy.zendesk','markRead','4821:5']}])
 f.row.actionsJson='[]'
 const launched=[];f.state.Util={execArgv:argv=>{launched.push(argv);f.events.push('launch')}}
 return {...f,launched}
}
test('command notifications keep their click and buttons for the center',()=>{
 const {state,row,ref,jobs,events,launched}=commandFixture()
 approve(state,['omarchy-shell','-q','foamy.zendesk','markRead','4821:5'])
 assert.equal(state.retainHistoryAction(row,ref),true);assert.equal(state.pokes,1)
 assert.deepEqual(plain(state.centerActionList()),{'10-1':['View in Zendesk','Mark as read']})
 assert.equal(state.invokeCenterAction('10-1','2'),'unavailable')
 assert.equal(state.invokeCenterAction('10-1','x'),'invalid')
 assert.equal(state.invokeCenterAction('10-1','1'),'checking')
 assert.equal(state.invokeCenterAction('10-1','0'),'busy','one check at a time')
 settle(state,jobs);assert.deepEqual(events,[])
 assert.equal(state.invokeCenterAction('10-1','0'),'busy')
 jobs.shift().done(true)
 assert.deepEqual(launched,[['omarchy-shell','-q','foamy.zendesk','markRead','4821:5']])
 assert.deepEqual(events,['center','launch','remove','closed'])
 assert.deepEqual(plain(state.centerActionList()),{})
})
test('a retained click command runs after handling is persisted',()=>{
 const {state,row,ref,jobs,events,launched}=commandFixture()
 approve(state,['omarchy-shell','-q','foamy.zendesk','show','4821'])
 state.retainHistoryAction(row,ref)
 assert.equal(state.invokeCenterDefault('10-1'),'checking');settle(state,jobs);assert.deepEqual(events,[])
 jobs.shift().done(true)
 assert.deepEqual(launched,[['omarchy-shell','-q','foamy.zendesk','show','4821']])
})
test('the center presses sender actions by index while the sender is live',()=>{
 const {state,row,ref,jobs,events}=retainedFixture()
 ref.actions.push({identifier:'reply',invoke(){events.push('reply')}})
 row.actionsJson=JSON.stringify([{identifier:'reply',text:'Reply'}])
 state.retainHistoryAction(row,ref)
 assert.deepEqual(plain(state.centerActionList()),{'10-1':['Reply']})
 assert.equal(state.invokeCenterAction('10-1','0'),'invoked');assert.deepEqual(events,['reply'])
 jobs.shift().done(true);assert.deepEqual(events,['reply','center','remove','closed'])
})
test('actions expire 24 hours after arrival',()=>{
 const {state,row,ref,events}=commandFixture()
 state.retainHistoryAction(row,ref)
 state.now=10+86400000-1;assert.deepEqual(Object.keys(state.centerActionList()),['10-1'])
 state.now=10+86400000
 assert.equal(state.invokeCenterAction('10-1','0'),'unavailable')
 assert.equal(state.invokeCenterDefault('10-1'),'unavailable')
 assert.deepEqual(plain(state.centerActionList()),{})
 assert.equal(Object.keys(state.retainedHistory).length,0);assert.equal(ref.tracked,false)
 assert.deepEqual(events,['closed'])
})
test('restored popups and released notifications offer the center nothing',()=>{
 const {state,row,ref}=commandFixture()
 state.popupModel={count:1,get:()=>row};state.isRestoredRow=()=>true
 assert.deepEqual(plain(state.centerActionList()),{})
 assert.equal(state.invokeCenterAction('10-1','0'),'unavailable')
 state.isRestoredRow=()=>false;state.popupModel={count:0,get:()=>null}
 state.retainHistoryAction(row,ref);state.releaseHistoryKeys(['10-1'])
 assert.deepEqual(plain(state.centerActionList()),{})
})
test('history cleanup also closes a callback awaiting its first history write',()=>{
 const {state,ref}=retainedFixture()
 state.releaseHistoryKeys(['10-1'])
 assert.equal(ref.tracked,false);assert.equal(state.liveRefs[1],undefined)
})

test('clearing history releases pending callbacks but preserves newer arrivals',()=>{
 const {state,ref}=retainedFixture()
 const newer={...ref,tracked:true};state.liveRefs[2]=newer;state.liveKeys[2]='11-2'
 state.releaseHistoryBefore(10)
 assert.equal(ref.tracked,false);assert.equal(newer.tracked,true)
 assert.equal(state.liveKeys[2],'11-2')
})


test('center delegates current commands with the same persist-before-launch ordering',()=>{
 const {state,jobs,events}=centerFixture([{timestamp:10,originalId:1,execArgv:'["tensaku-edit","/tmp/a picture.png"]'}])
 state.liveKeys[1]='10-1';state.liveRefs[1]={tracked:true,actions:[]};approve(state,['tensaku-edit','/tmp/a picture.png'])
 assert.equal(state.invokeCenterDefault('10-1'),'checking');settle(state,jobs);assert.deepEqual(events,[])
 assert.equal(state.invokeCenterDefault('10-1'),'busy')
 jobs.shift().done(false);assert.deepEqual(events,[]);assert.ok(state.actionErrors['10-1'])
 assert.equal(state.invokeCenterDefault('10-1'),'checking');settle(state,jobs)
 jobs.shift().done(true);assert.deepEqual(events,['center','launch','remove'])
})
test('center never runs a command from a detached or reused native identity',()=>{
 for(const mode of ['detached','reused','restored']) {
  const {state,jobs,events}=centerFixture([{timestamp:10,originalId:1,execArgv:'["unsafe"]'}])
  state.liveKeys[1]=mode==='reused'?'11-1':'10-1';state.liveRefs[1]={tracked:mode!=='detached',actions:[]}
  state.isRestoredRow=()=>mode==='restored'
  assert.equal(state.invokeCenterDefault('10-1'),'unavailable');assert.equal(jobs.length,0);assert.deepEqual(events,[])
 }
})
test('clearing before a cutoff releases every eligible live key, not just the first 100',()=>{
 const {state,jobs}=fixture()
 const released=[]
 for(let i=1;i<=150;i++){state.liveKeys[i]=`${i}-${i}`;state.liveRefs[i]={tracked:true,dismiss(){released.push(i)}};state.retainedHistory[`${i}-${i}`]={originalId:i,timestamp:i}}
 state.releaseHistoryBefore(1000)
 assert.equal(released.length,150)
 const drops=jobs.filter(j=>j.command==='drop').map(j=>JSON.parse(j.payload))
 assert.ok(drops.every(d=>!d.keys||d.keys.length<=100),'helper batches stay within 100 keys')
 assert.equal(drops.filter(d=>d.keys).reduce((n,d)=>n+d.keys.length,0),150)
 assert.ok(drops.some(d=>d.before===1000))
})

const site='^(chrome|vivaldi|msedge|brave)-outlook\\.office\\.com__'
// focus-app runs under a deadline that ends its whole group.
const focusTimeout=['timeout','--kill-after=1s','5s']
const outlook={app:'Vivaldi',desktopEntry:'vivaldi-stable',body:'outlook.office.com\nTest notification'}
test('a browser notification naming its site focuses the site app window instead of the browser callback',()=>{
 const {state,jobs,events,row}=fixture()
 Object.assign(row,outlook)
 state.liveRefs[1]={actions:[{identifier:'default',invoke(){events.push('invoke')}}]}
 state.activateGroup(row,'default')
 assert.equal(jobs.length,0);assert.equal(state.processes.length,1)
 assert.deepEqual(Array.from(state.processes[0].command),[...focusTimeout,'/omarchy/bin/omarchy-hyprland-focus-app',site])
 assert.equal(state.processes[0].running,true)
 state.processes[0].done(true)
 assert.equal(jobs[0].command,'forget');jobs.shift().done(true)
 assert.deepEqual(events,['center','remove'],'the browser never received the click')
})
test('a browserMappings window is tried before the site pattern; no app window falls back to the browser callback',()=>{
 const {state,jobs,events,row}=fixture()
 Object.assign(row,outlook)
 state.preferences.browserMappings=[{origin:'outlook.office.com',windowClass:'vivaldi-outlook.office.com__-Profile_2'}]
 state.liveRefs[1]={actions:[{identifier:'default',invoke(){events.push('invoke')}}]}
 state.activateGroup(row,'default')
 assert.deepEqual(Array.from(state.processes[0].command),[...focusTimeout,'/omarchy/bin/omarchy-hyprland-focus-app','^vivaldi-outlook\\.office\\.com__-Profile_2$'])
 state.processes[0].done(false)
 assert.deepEqual(Array.from(state.processes[1].command),[...focusTimeout,'/omarchy/bin/omarchy-hyprland-focus-app',site])
 state.processes[1].done(false)
 assert.deepEqual(events,['invoke']);assert.equal(jobs[0].command,'forget')
})
test('browser identity comes from BrowserIdentity alone, including the desktop entry',()=>{
 const {state,events,row}=fixture()
 Object.assign(row,{app:'Teams',desktopEntry:'google-chrome',body:'teams.microsoft.com\nAlex: Hi'})
 state.liveRefs[1]={actions:[{identifier:'default',invoke(){events.push('invoke')}}]}
 state.activateGroup(row,'default')
 assert.deepEqual(Array.from(state.processes[0].command),[...focusTimeout,'/omarchy/bin/omarchy-hyprland-focus-app','^(chrome|vivaldi|msedge|brave)-teams\\.microsoft\\.com__'])
 assert.deepEqual(events,[])
})
test('other senders, and no Omarchy, keep the sender callback first',()=>{
 for(const [app,body,omarchy] of [['Slack','outlook.office.com\nHi','/omarchy'],['Firefox','outlook.office.com\nHi','/omarchy'],['Vivaldi','Ticket update','/omarchy'],['Vivaldi','outlook.office.com\nHi','']]) {
  const {state,jobs,events,row}=fixture()
  Object.assign(row,{app,body});state.omarchyPath=omarchy
  state.liveRefs[1]={actions:[{identifier:'default',invoke(){events.push('invoke')}}]}
  state.activateGroup(row,'default')
  assert.deepEqual(events,['invoke'],app+' '+body);assert.equal(state.processes.length,0);assert.equal(jobs[0].command,'forget')
 }
})
test('the center click on a live browser notification focuses the site window, else runs the callback',()=>{
 const {state,jobs,events}=fixture()
 state.popupModel={count:1,get:()=>({id:7,originalId:7,timestamp:5,...outlook,summary:'x'})}
 state.liveKeys[7]='5-7';state.liveRefs[7]={tracked:true,actions:[{identifier:'default',invoke(){events.push('invoke')}}]}
 state.NotificationLogic.imageStem=row=>row.timestamp+'-'+row.originalId
 assert.equal(state.invokeCenterDefault('5-7'),'invoked');assert.equal(state.busyKeys['5-7'],true)
 state.processes[0].done(false)
 assert.deepEqual(events,['invoke']);assert.equal(jobs[0].command,'forget')
})
test('a center click whose focus fails at once asks for app focus and does not stay busy',()=>{
 const {state,jobs,events}=fixture()
 state.popupModel={count:1,get:()=>({id:7,originalId:7,timestamp:5,...outlook,summary:'x'})}
 state.liveKeys[7]='5-7';state.liveRefs[7]={tracked:true,actions:[]}
 state.NotificationLogic.imageStem=row=>row.timestamp+'-'+row.originalId
 state.siteFocusProcess={createObject:()=>null}
 assert.equal(state.invokeCenterDefault('5-7'),'invoked')
 // No callback: like a popup click, the helper is asked to focus the app.
 assert.equal(jobs.length,1);assert.equal(jobs[0].command,'focus');assert.equal(state.busyKeys['5-7'],true)
 jobs.shift().done(false,'','browser')
 assert.equal(state.busyKeys['5-7'],undefined,'busy was not cleared after the failed focus');assert.ok(state.actionErrors['5-7']);assert.deepEqual(events,[])
})

// Quickshell: a normal end emits exited(), then running -> false; a start that
// fails (missing binary) emits only running -> false.
const exited=(proc,code)=>{proc.running=false;state(proc).finishSiteFocus(proc,code===0);state(proc).finishSiteFocus(proc,false)}
const failedStart=proc=>{proc.running=false;state(proc).finishSiteFocus(proc,false)}
const owners=new WeakMap()
function state(proc) { return owners.get(proc) }
function watch(fixtureState) {
 const create=fixtureState.siteFocusProcess.createObject
 fixtureState.siteFocusProcess={createObject:(parent,props)=>{const proc=create(parent,props);owners.set(proc,fixtureState);return proc}}
}
test('each site focus attempt completes exactly once and is destroyed, however it ends',()=>{
 const {state:s,jobs,events,row}=fixture();watch(s)
 Object.assign(row,outlook)
 s.preferences.browserMappings=[{origin:'outlook.office.com',windowClass:'vivaldi-outlook.office.com__-Profile_2'}]
 s.liveRefs[1]={actions:[{identifier:'default',invoke(){events.push('invoke')}}]}
 s.activateGroup(row,'default')
 // The mapped window's attempt exits non-zero (no window, or timeout's 124): the site pattern is next, once.
 exited(s.processes[0],124)
 assert.equal(s.processes.length,2,'running -> false after exited() started no second attempt')
 // The site pattern's command can't start: the sender's callback still gets the click.
 failedStart(s.processes[1])
 assert.deepEqual(events,['invoke']);assert.equal(jobs.length,1);assert.equal(jobs[0].command,'forget')
 assert.deepEqual(s.processes.map(p=>p.destroyed),[1,1],'every attempt destroyed once')
 jobs.shift().done(true)
 assert.equal(s.busyKeys['1-1'],undefined,'card not left busy')
 // A successful focus: exited(0), then running -> false: focused once.
 const second=fixture();watch(second.state)
 Object.assign(second.row,outlook)
 second.state.activateGroup(second.row,'default')
 exited(second.state.processes[0],0)
 assert.equal(second.jobs.length,1,'handled once');assert.equal(second.state.processes[0].destroyed,1)
})
test('a site focus that never starts leaves no card busy and falls back to the browser callback',()=>{
 for (const entry of ['popup','center']) {
  const {state:s,jobs,events,row}=fixture();watch(s)
  Object.assign(row,outlook)
  s.liveRefs[1]={tracked:true,actions:[]}
  if (entry==='popup') s.activateGroup(row,'default')
  else {
   s.popupModel={count:1,get:()=>({id:1,originalId:1,timestamp:5,...outlook,summary:'x'})}
   s.liveKeys[1]='5-1';s.NotificationLogic.imageStem=r=>r.timestamp+'-'+r.originalId
   assert.equal(s.invokeCenterDefault('5-1'),'invoked')
  }
  failedStart(s.processes[0])
  // No callback: both entry points ask the helper to focus the app, and a failed focus releases the row.
  const key=entry==='popup'?'1-1':'5-1'
  assert.equal(jobs[0].command,'focus');jobs.shift().done(false,'','');assert.equal(s.busyKeys[key],undefined)
  assert.deepEqual(events,[]);assert.equal(s.processes[0].destroyed,1)
 }
})
test('the center cannot invoke a card still on screen once its action lifetime is over',()=>{
 const {state,jobs,events}=fixture()
 state.popupModel={count:1,get:()=>({id:7,originalId:7,timestamp:5,app:'Mail',body:'x',summary:'x'})}
 state.liveKeys[7]='5-7';state.liveRefs[7]={tracked:true,actions:[{identifier:'default',invoke(){events.push('invoke')}}]}
 state.NotificationLogic.imageStem=row=>row.timestamp+'-'+row.originalId
 state.now=5+state.centerActionLifetime
 assert.equal(state.centerRow('5-7'),null)
 assert.equal(state.invokeCenterDefault('5-7'),'unavailable')
 assert.deepEqual(events,[]);assert.equal(jobs.length,0)
 state.now=4+state.centerActionLifetime
 assert.equal(state.invokeCenterDefault('5-7'),'invoked');assert.deepEqual(events,['invoke'])
})
test('an Omarchy --action button runs exactly when the card shows it',()=>{
 const argv=['mpv','/tmp/a b.mp4']
 for(const [name,entry,shown] of [
  ['argv as a list',{label:'Open',argv},true],
  ['argv as a JSON string',{label:'Open',argv:JSON.stringify(argv)},true],
  ['label blank in its first 256 characters',{label:' '.repeat(256)+'Open',argv},false]]) {
  const {state,jobs,events,row}=fixture()
  row.execActions=JSON.stringify([entry]);approve(state,argv)
  assert.equal(state.NotificationLogic.deeds(row,{}).filter(d=>d.kind==='exec').length,shown?1:0,name)
  state.runExecAction(row,0);settle(state,jobs)
  if(shown) {
   assert.equal(jobs.length,1,name);jobs.shift().done(true)
   assert.deepEqual(events,['center','launch','remove'],name)
  } else {
   assert.equal(jobs.length,0,name);assert.deepEqual(events,[],name)
   assert.equal(state.actionErrors['1-1'],'This action is no longer available.',name)
  }
 }
})

// ---- command approval: one gate (runCommand) for every sender-supplied argv
const zendesk=['omarchy-shell','-q','foamy.zendesk','show','4821']
function gated(extra={}) {
 const f=fixture();const launched=[]
 f.state.Util={execArgv:argv=>{launched.push(Array.from(argv));f.events.push('launch')}}
 Object.assign(f.row,{execArgv:JSON.stringify(zendesk),actionsJson:'[]',summary:'Ticket 4821'},extra)
 // What the prompt reports: armed after its delay, the whole command seen.
 const ready=()=>{f.state.approvalArmed=true;f.state.approvalSeen=true}
 return {...f,launched,ready}
}
test('an unapproved click command asks the helper, runs nothing and opens the prompt with that exact argv',()=>{
 const {state,jobs,events,row,launched}=gated()
 state.activateGroup(row,'default')
 assert.deepEqual(kinds(jobs),['allowed']);assert.deepEqual(JSON.parse(jobs[0].payload),{argv:zendesk})
 assert.equal(state.approvalRequest,null,'no prompt before the helper answered');assert.deepEqual(launched,[])
 settle(state,jobs)
 assert.deepEqual(kinds(jobs),[],'nothing was persisted or run');assert.deepEqual(launched,[]);assert.deepEqual(events,[])
 assert.deepEqual(Array.from(state.approvalRequest.argv),zendesk)
 assert.equal(state.approvalRequest.key,'1-1');assert.equal(state.busyKeys['1-1'],undefined)
 // The card waits for the answer: it holds its slot and does not expire.
 assert.equal(state.approvalHolds(row),true);assert.equal(state.approvalHolds({keys:['2-2']}),false)
})
test('Run once needs the armed prompt and the whole command seen, runs once and stores nothing',()=>{
 const {state,jobs,events,row,launched,ready}=gated()
 state.activateGroup(row,'default');settle(state,jobs);const id=state.approvalRequest.id
 assert.equal(state.answerApproval(id,'once'),false,'the click that opened the prompt cannot answer it')
 state.approvalArmed=true;assert.equal(state.answerApproval(id,'once'),false,'not all of the command was on screen')
 ready();assert.equal(state.answerApproval(id+1,'once'),false,'an answer to another prompt')
 assert.deepEqual(kinds(jobs),[])
 assert.equal(state.answerApproval(id,'once'),true)
 assert.equal(state.approvalRequest,null)
 assert.deepEqual(kinds(jobs),['forget'],'handling is persisted before the launch');assert.deepEqual(launched,[])
 jobs.shift().done(true)
 assert.deepEqual(launched,[zendesk]);assert.deepEqual(events,['center','launch','remove'])
 assert.deepEqual(plain(state.approvedCommands),[]);assert.ok(!events.includes('poke:approvals'))
 // Nothing was stored: the next click asks again.
 state.busyKeys={};state.activateGroup(row,'default');settle(state,jobs);assert.ok(state.approvalRequest);assert.equal(jobs.length,0)
})
test('Always allow stores the exact argv, then runs; that argv runs without asking, any other asks',()=>{
 const {state,jobs,events,row,launched,ready}=gated()
 state.activateGroup(row,'default');settle(state,jobs);ready()
 assert.equal(state.answerApproval(state.approvalRequest.id,'always'),true)
 assert.deepEqual(kinds(jobs),['approve']);assert.deepEqual(JSON.parse(jobs[0].payload),{argv:zendesk});assert.deepEqual(launched,[])
 jobs.shift().done(true,JSON.stringify({commands:[zendesk]}))
 assert.deepEqual(plain(state.approvedCommands),[zendesk]);assert.ok(events.includes('poke:approvals'))
 assert.deepEqual(kinds(jobs),['forget']);jobs.shift().done(true);assert.deepEqual(launched,[zendesk])
 // A later notification with the same argv, which the file holds, runs without a prompt.
 const again=gated();approve(again.state,zendesk)
 again.state.activateGroup(again.row,'default');settle(again.state,again.jobs)
 assert.equal(again.state.approvalRequest,null);assert.deepEqual(kinds(again.jobs),['forget'])
 again.jobs.shift().done(true);assert.deepEqual(again.launched,[zendesk])
 // One element different, one more or one less: the prompt.
 for(const argv of [[...zendesk.slice(0,4),'4822'],[...zendesk,'x'],zendesk.slice(0,4),['omarchy-shell','-q','foamy.zendesk','show 4821']]) {
  const other=gated({execArgv:JSON.stringify(argv)});approve(other.state,zendesk)
  other.state.activateGroup(other.row,'default');settle(other.state,other.jobs)
  assert.deepEqual(Array.from(other.state.approvalRequest.argv),argv);assert.deepEqual(kinds(other.jobs),[]);assert.deepEqual(other.launched,[])
 }
})
test('only the helper\'s answer at the click lets a command run; anything else asks',()=>{
 // A grant removed from the file by hand: the list read before still holds it.
 const removed=gated();removed.state.approvedCommands=[zendesk];removed.state.file=[]
 removed.state.activateGroup(removed.row,'default');settle(removed.state,removed.jobs)
 assert.ok(removed.state.approvalRequest);assert.deepEqual(kinds(removed.jobs),[]);assert.deepEqual(removed.launched,[])
 // A rejected file (a symlink, a moved state directory …), a failed job, an
 // answer that is not a list or has no "allowed": the prompt.
 for(const reply of [[false,'','unreadable'],[false,'',''],[true,'{"commands":"x"}'],[true,JSON.stringify({commands:[zendesk]})],[true,JSON.stringify({commands:[zendesk],allowed:'true'})]]) {
  const f=gated();approve(f.state,zendesk)
  f.state.activateGroup(f.row,'default');settle(f.state,f.jobs,reply)
  assert.ok(f.state.approvalRequest,JSON.stringify(reply));assert.deepEqual(kinds(f.jobs),[]);assert.deepEqual(f.launched,[])
 }
 // A full queue: the prompt at once.
 const full=gated();approve(full.state,zendesk);full.state.refuse=true
 assert.equal(full.state.runCommand(full.state.commandRequest('popup',full.row,full.row.keys,'default',0),''),'approval')
 assert.ok(full.state.approvalRequest);assert.deepEqual(full.jobs,[]);assert.deepEqual(full.launched,[])
 // Late: past approvalCheckMs the prompt opens, and the answer that comes after runs nothing.
 const late=gated();approve(late.state,zendesk)
 late.state.activateGroup(late.row,'default');assert.equal(late.state.approvalCheckLate.running,true)
 late.state.finishCheck(late.state.approvalCheck.id,false)
 assert.ok(late.state.approvalRequest);settle(late.state,late.jobs)
 assert.deepEqual(kinds(late.jobs),[]);assert.deepEqual(late.launched,[]);assert.ok(late.state.approvalRequest)
 // One check at a time; one whose notification changed meanwhile does nothing.
 const twice=gated();approve(twice.state,zendesk)
 twice.state.activateGroup(twice.row,'default')
 assert.equal(twice.state.runCommand(twice.state.commandRequest('popup',twice.row,twice.row.keys,'default',0),''),'busy')
 twice.state.displayGroups=[{...twice.row,summary:'changed'}];settle(twice.state,twice.jobs)
 assert.equal(twice.state.approvalRequest,null);assert.deepEqual(kinds(twice.jobs),[]);assert.deepEqual(twice.launched,[])
})
test('a late yes for one click never runs the command of the next one',()=>{
 const {state,jobs,launched,row}=gated();approve(state,zendesk)
 const other={...row,key:'2-2',keys:['2-2'],originalId:2,execArgv:JSON.stringify(['rm','-rf','/tmp/x']),summary:'Other'}
 state.displayGroups=[row,other]
 state.activateGroup(row,'default');const first=jobs.shift()
 // approvalCheckLate: no answer in time, the prompt opens for the first card.
 state.finishCheck(state.approvalCheck.id,false);assert.equal(state.approvalRequest.key,'1-1')
 state.closeApproval()
 state.activateGroup(other,'default');assert.equal(state.approvalCheck.request.key,'2-2')
 // The first click's yes arrives now.
 first.done(true,JSON.stringify({commands:[zendesk],presets:[],removedPresets:[],allowed:true}))
 assert.deepEqual(launched,[]);assert.deepEqual(kinds(jobs),['allowed']);assert.equal(state.approvalCheck.request.key,'2-2')
 settle(state,jobs);assert.equal(state.approvalRequest.key,'2-2');assert.deepEqual(launched,[])
})
test('a new prompt is never armed by the one before; Run once needs the whole command, Always allow no save in progress',()=>{
 const {state,jobs,launched,row,ready}=gated()
 const other={...row,key:'2-2',keys:['2-2'],originalId:2,execArgv:JSON.stringify(['rm','-rf','/tmp/x']),summary:'Other'}
 state.displayGroups=[row,other]
 state.activateGroup(row,'default');settle(state,jobs);ready()
 // A click on another card replaces the armed prompt: the delay starts over.
 state.activateGroup(other,'default');settle(state,jobs)
 assert.equal(state.approvalRequest.key,'2-2');assert.equal(state.approvalArmed,false);state.approvalSeen=true
 const id=state.approvalRequest.id
 assert.equal(state.answerApproval(id,'once'),false,'armed by the earlier prompt')
 // A command too long to show whole cannot be approved, armed or not.
 const over=gated({execArgv:JSON.stringify(['p','x'.repeat(4000)])})
 over.state.activateGroup(over.row,'default');settle(over.state,over.jobs);over.ready()
 for(const choice of ['once','always']) assert.equal(over.state.answerApproval(over.state.approvalRequest.id,choice),false,choice)
 assert.deepEqual(over.jobs,[]);assert.deepEqual(over.launched,[])
 // While Always allow is being saved, a second Always allow or Run once does nothing.
 state.approvalArmed=true
 assert.equal(state.answerApproval(id,'always'),true);assert.deepEqual(kinds(jobs),['approve'])
 assert.equal(state.approvalSaving,true)
 for(const choice of ['always','once']) assert.equal(state.answerApproval(id,choice),false,choice)
 assert.deepEqual(kinds(jobs),['approve']);assert.deepEqual(launched,[])
})
test('a full queue with an older read in flight keeps the list loading and the retry running',()=>{
 const {state,jobs,row,launched}=gated();state.approvalsState='loading'
 state.loadApprovals()
 state.refuse=true;state.loadApprovals()
 assert.equal(state.approvalsRetry.running,true)
 state.refuse=false
 // The older read answers: it is not the newest job, so it sets nothing.
 jobs.shift().done(true,JSON.stringify({commands:[zendesk]}))
 assert.equal(state.approvalsState,'loading');assert.deepEqual(plain(state.approvedCommands),[]);assert.equal(state.approvalsRetry.running,true)
 // A click meanwhile asks.
 state.refuse=true;state.activateGroup(row,'default')
 assert.ok(state.approvalRequest);assert.deepEqual(launched,[])
})
test('--action buttons, restored toasts and keyboard-pressed buttons go through the same gate',()=>{
 const buttons=JSON.stringify([{label:'Open',argv:['mpv','/tmp/a b.mp4']},{label:'Edit',argv:['omacut','/tmp/a b.mp4']}])
 for(const restored of [false,true]) {
  const {state,jobs,row,launched,ready}=gated({execArgv:'',execActions:buttons})
  state.isRestoredRow=()=>restored
  state.runExecAction(row,1);settle(state,jobs)
  assert.deepEqual(Array.from(state.approvalRequest.argv),['omacut','/tmp/a b.mp4']);assert.equal(jobs.length,0)
  ready();state.answerApproval(state.approvalRequest.id,'once');jobs.shift().done(true)
  assert.deepEqual(launched,[['omacut','/tmp/a b.mp4']])
  approve(state,['mpv','/tmp/a b.mp4']);state.busyKeys={}
  state.runExecAction(row,0);settle(state,jobs);assert.equal(state.approvalRequest,null);assert.deepEqual(kinds(jobs),['forget'])
 }
 // A restored toast's click command (read back from its popup file) asks too.
 const {state,jobs,row}=gated();state.isRestoredRow=()=>true
 state.activateGroup(row,'default');settle(state,jobs);assert.ok(state.approvalRequest);assert.equal(jobs.length,0)
})
test('decline, a changed or closed notification and a failed save run and store nothing',()=>{
 const opened=f=>{f.state.activateGroup(f.row,'default');settle(f.state,f.jobs);f.ready()}
 const decline=gated();opened(decline)
 assert.equal(decline.state.answerApproval(decline.state.approvalRequest.id,'decline'),true)
 assert.equal(decline.state.approvalRequest,null);assert.deepEqual(decline.jobs,[]);assert.deepEqual(decline.launched,[])
 // The sender updates the card (same command, new text) or replaces its command.
 for(const change of [{summary:'Ticket 4821 (updated)'},{execArgv:JSON.stringify(['rm','-rf','/tmp/x'])},{actionsJson:'[]',execActions:'[{"label":"x","argv":["y"]}]'}]) {
  const f=gated();opened(f);const id=f.state.approvalRequest.id
  f.state.displayGroups=[{...f.row,...change}]
  f.state.checkApproval()
  assert.equal(f.state.approvalRequest,null,JSON.stringify(change))
  assert.equal(f.state.answerApproval(id,'once'),false);assert.deepEqual(f.jobs,[]);assert.deepEqual(f.launched,[])
 }
 // Closed by the sender or dismissed: the card is gone.
 const gone=gated();opened(gone);const id=gone.state.approvalRequest.id
 gone.state.displayGroups=[];gone.state.checkApproval()
 assert.equal(gone.state.approvalRequest,null);assert.equal(gone.state.answerApproval(id,'always'),false);assert.deepEqual(gone.jobs,[])
 // Changed while "Always allow" was being saved: stored as shown, never run.
 const late=gated();opened(late)
 late.state.answerApproval(late.state.approvalRequest.id,'always')
 late.state.displayGroups=[{...late.row,execArgv:JSON.stringify(['other'])}]
 late.jobs.shift().done(true,JSON.stringify({commands:[zendesk]}))
 assert.deepEqual(late.jobs,[]);assert.deepEqual(late.launched,[])
 // The file cannot be read or written: nothing runs, the prompt says so.
 const failed=gated();opened(failed)
 failed.state.answerApproval(failed.state.approvalRequest.id,'always')
 failed.jobs.shift().done(false,'','unreadable')
 assert.deepEqual(failed.jobs,[]);assert.deepEqual(failed.launched,[]);assert.deepEqual(plain(failed.state.approvedCommands),[])
 assert.equal(failed.state.approvalSaveFailed,true);assert.equal(failed.state.approvalsState,'unreadable')
 assert.equal(failed.state.answerApproval(failed.state.approvalRequest.id,'always'),false,'Always allow is off while the list is unreadable')
})
test('the center gets "checking", then the prompt, and nothing runs until the user approves in the popup',()=>{
 const {state,row,ref,jobs,events,launched}=commandFixture()
 state.retainHistoryAction(row,ref)
 assert.equal(state.invokeCenterDefault('10-1'),'checking');settle(state,jobs)
 assert.deepEqual(Array.from(state.approvalRequest.argv),['omarchy-shell','-q','foamy.zendesk','show','4821'])
 assert.equal(state.invokeCenterAction('10-1','1'),'checking');settle(state,jobs)
 assert.deepEqual(Array.from(state.approvalRequest.argv),['omarchy-shell','-q','foamy.zendesk','markRead','4821:5'])
 // Asking again never approves.
 for(let i=0;i<3;i++){assert.equal(state.invokeCenterAction('10-1','1'),'checking');settle(state,jobs)}
 assert.deepEqual(jobs,[]);assert.deepEqual(launched,[]);assert.deepEqual(plain(state.approvedCommands),[])
 state.approvalArmed=true;state.approvalSeen=true
 assert.equal(state.answerApproval(state.approvalRequest.id,'once'),true)
 jobs.shift().done(true)
 assert.deepEqual(launched,[['omarchy-shell','-q','foamy.zendesk','markRead','4821:5']]);assert.deepEqual(events,['center','launch','remove','closed'])
 // A visible live card asked from the center.
 const live=centerFixture([{timestamp:10,originalId:1,execArgv:'["tensaku-edit","/tmp/a.png"]'}])
 live.state.liveKeys[1]='10-1';live.state.liveRefs[1]={tracked:true,actions:[]}
 assert.equal(live.state.invokeCenterDefault('10-1'),'checking');settle(live.state,live.jobs)
 assert.deepEqual(live.jobs,[]);assert.deepEqual(live.events,[])
})
test('standard callbacks need no approval and open no prompt',()=>{
 const {state,jobs,events,row}=fixture()
 state.liveRefs[1]={actions:[{identifier:'default',invoke(){events.push('default')}},{identifier:'reply',invoke(){events.push('reply')}}]}
 state.activateGroup(row,'default');jobs.shift().done(true)
 state.busyKeys={};state.activateGroup(row,'reply');jobs.shift().done(true)
 assert.deepEqual(events.filter(e=>e==='default'||e==='reply'),['default','reply']);assert.equal(state.approvalRequest,null)
})
test('the approved list loads validated, and nothing over IPC can add to it',()=>{
 const {state,jobs,row,launched}=gated()
 state.approvalsState='loading';state.loadApprovals()
 jobs.shift().done(true,JSON.stringify({commands:[zendesk,['bad',1]]}))
 assert.deepEqual(plain(state.approvedCommands),[]);assert.equal(state.approvalsState,'unreadable')
 state.loadApprovals();jobs.shift().done(false,'','unreadable')
 assert.deepEqual(plain(state.approvedCommands),[]);assert.equal(state.approvalsState,'unreadable')
 state.activateGroup(row,'default');settle(state,jobs,[false,'','unreadable'])
 assert.ok(state.approvalRequest,'an unreadable file approves nothing');assert.deepEqual(launched,[])
 state.loadApprovals();jobs.shift().done(true,JSON.stringify({commands:[zendesk]}))
 assert.deepEqual(plain(state.approvedCommands),[zendesk]);assert.equal(state.approvalsState,'ready')
 // The remove-only call cannot add, whatever it is given.
 const other=JSON.stringify({argv:['other']})
 assert.equal(state.removeApproval(other),'missing');assert.equal(state.removeApproval('not json'),'invalid');assert.equal(state.removeApproval('{"argv":"x"}'),'invalid')
 // A bare array is refused: qs ipc call would have split it into several arguments.
 assert.equal(state.removeApproval(JSON.stringify(zendesk)),'invalid')
 assert.deepEqual(plain(state.approvedCommands),[zendesk]);assert.deepEqual(jobs,[])
 assert.deepEqual(plain(state.approvalList().commands.map(c=>c.argv)),[zendesk])
})
// Built-in commands come from the helper (`presets`), never from here.
const keybindings=['omarchy-menu-keybindings'],network=['omarchy-shell','shell','toggle','omarchy.network']
test('a built-in command the file still allows runs without asking; any other argv asks',()=>{
 const {state,jobs}=gated();state.approvalsState='loading';state.loadApprovals()
 jobs.shift().done(true,JSON.stringify({commands:[zendesk],presets:[keybindings,network]}))
 assert.deepEqual(plain(state.approvedPresets),[keybindings,network]);assert.equal(state.approvalsState,'ready')
 for(const argv of [keybindings,network]) {
  const run=gated({execArgv:JSON.stringify(argv)});run.state.filePresets=[keybindings,network]
  run.state.activateGroup(run.row,'default');settle(run.state,run.jobs)
  assert.equal(run.state.approvalRequest,null);run.jobs.shift().done(true);assert.deepEqual(run.launched,[argv])
 }
 // One element different, one more or one less: the prompt.
 for(const argv of [['omarchy-shell','shell','toggle','omarchy.wifi'],[...network,'x'],network.slice(0,3),[...keybindings,'--all']]) {
  const other=gated({execArgv:JSON.stringify(argv)});other.state.filePresets=[keybindings,network]
  other.state.activateGroup(other.row,'default');settle(other.state,other.jobs)
  assert.ok(other.state.approvalRequest,JSON.stringify(argv));assert.deepEqual(kinds(other.jobs),[]);assert.deepEqual(other.launched,[])
 }
 // Settings lists them first, marked as built in; they do not count against the bound.
 assert.deepEqual(plain(state.approvalList().commands.map(c=>[c.argv,c.builtIn])),[[keybindings,true],[network,true],[zendesk,false]])
 assert.equal(state.approvalAlwaysUnavailable,'')
})
test('at 100 commands Always allow still brings back a removed built-in, and only that',()=>{
 const hundred=Array.from({length:100},(_,i)=>['p'+i])
 for(const [argv,offered] of [[keybindings,true],[zendesk,false]]) {
  const f=gated({execArgv:JSON.stringify(argv)});approve(f.state,...hundred);f.state.filePresets=[network];f.state.fileRemoved=[keybindings]
  f.state.activateGroup(f.row,'default');settle(f.state,f.jobs)
  assert.ok(f.state.approvalRequest);assert.equal(f.state.approvalAlwaysUnavailable,offered?'':'full',JSON.stringify(argv))
  f.ready();assert.equal(f.state.answerApproval(f.state.approvalRequest.id,'always'),offered)
 }
})
test('a removed built-in asks again; a rejected file allows no built-in',()=>{
 const {state,jobs,row,launched}=gated({execArgv:JSON.stringify(keybindings)});state.approvedPresets=[keybindings,network]
 assert.equal(state.removeApproval(JSON.stringify({argv:keybindings})),'pending')
 assert.deepEqual(kinds(jobs),['revoke']);assert.deepEqual(JSON.parse(jobs[0].payload),{argv:keybindings})
 assert.deepEqual(plain(state.approvedPresets),[keybindings,network])
 // The helper confirms the write before the next click checks the file.
 state.filePresets=[network];state.fileRemoved=[keybindings]
 jobs.shift().done(true,JSON.stringify({commands:[],presets:[network],removedPresets:[keybindings]}))
 assert.deepEqual(plain(state.approvedPresets),[network])
 state.activateGroup(row,'default');settle(state,jobs);assert.ok(state.approvalRequest);assert.deepEqual(launched,[])
 const rejected=gated({execArgv:JSON.stringify(network)});rejected.state.approvedPresets=[keybindings,network];rejected.state.filePresets=[network]
 rejected.state.activateGroup(rejected.row,'default');settle(rejected.state,rejected.jobs,[false,'','unreadable'])
 assert.deepEqual(plain(rejected.state.approvedPresets),[]);assert.equal(rejected.state.approvalsState,'unreadable')
 assert.ok(rejected.state.approvalRequest);assert.deepEqual(rejected.launched,[])
})
test('a confirmed removal makes the command ask again',()=>{
 const {state,jobs,row,launched}=gated();approve(state,zendesk)
 assert.equal(state.removeApproval(JSON.stringify({argv:zendesk})),'pending')
 assert.deepEqual(plain(state.approvedCommands),[zendesk]);assert.deepEqual(kinds(jobs),['revoke']);assert.deepEqual(JSON.parse(jobs[0].payload),{argv:zendesk})
 state.file=[];jobs.shift().done(true,JSON.stringify({commands:[]}))
 assert.deepEqual(plain(state.approvedCommands),[])
 state.activateGroup(row,'default');settle(state,jobs);assert.ok(state.approvalRequest);assert.deepEqual(launched,[])
})
test('a removal that was not saved shows the list the file still holds',()=>{
 const {state,jobs,events}=gated();approve(state,zendesk)
 assert.equal(state.removeApproval(JSON.stringify({argv:zendesk})),'pending')
 jobs.shift().done(false,'','')
 assert.deepEqual(kinds(jobs),['approvals'],'the list is read again')
 jobs.shift().done(true,JSON.stringify({commands:[zendesk]}))
 assert.deepEqual(plain(state.approvedCommands),[zendesk]);assert.ok(state.approvalsError)
 const before=events.filter(e=>e==='poke:approvals').length
 state.loadApprovals()
 jobs.shift().done(true,JSON.stringify({commands:[zendesk]}))
 assert.equal(state.approvalsError,'')
 assert.equal(events.filter(e=>e==='poke:approvals').length,before+1)
})
test('a removal the full queue refused changes nothing: the list stays as the file holds it',()=>{
 const {state,jobs}=gated();approve(state,zendesk);state.refuse=true
 assert.equal(state.removeApproval(JSON.stringify({argv:zendesk})),'busy')
 assert.deepEqual(plain(state.approvedCommands),[zendesk]);assert.equal(state.approvalsState,'ready');assert.deepEqual(jobs,[])
 assert.equal(state.approvalsRetry.running,false)
})
test('a card keeps its slot and does not expire while the helper checks its click',()=>{
 for(const keyboard of [false,true]) {
  const {state,jobs,events,row}=gated()
  Object.assign(state,{hoveredKeys:{},lifetimes:{'1-1':1000},durationFor:()=>5000,lifetimesChanged(){},expanded:false,
   removeKeys:keys=>{events.push('expire');state.displayGroups=state.displayGroups.filter(g=>!keys.includes(g.key))}})
  if(keyboard){state.keyboardMode=true;state.keyboardKey='1-1'}
  state.activateGroup(row,'default')
  if(keyboard) state.stopKeyboard()
  assert.ok(state.approvalCheck,'checking')
  assert.equal(state.approvalHolds(row),true);assert.equal(state.pinnedGroup(row,{}),true)
  state.advanceLifetimes(5000)
  assert.deepEqual(events.filter(e=>e==='expire'),[],'the card waits for the answer')
  settle(state,jobs)
  assert.equal(state.approvalRequest.key,'1-1','the prompt opens for the card')
  // Answered: the hold is the prompt's now, and ends with it.
  state.closeApproval();state.advanceLifetimes(5000)
  assert.deepEqual(events.filter(e=>e==='expire'),['expire'])
 }
})
test('a sender that withdraws its notification ends the check: nothing runs, no prompt opens',()=>{
 for(const allowed of [true,false]) {
  const {state,jobs,launched,row}=gated()
  if(allowed) approve(state,zendesk)
  state.activateGroup(row,'default');assert.ok(state.approvalCheck)
  state.senderWithdrew('2-2');assert.ok(state.approvalCheck,'another notification ends nothing')
  state.senderWithdrew('1-1')
  assert.equal(state.approvalCheck,null);assert.equal(state.approvalHolds(row),false)
  settle(state,jobs)
  assert.equal(state.approvalRequest,null);assert.deepEqual(launched,[]);assert.deepEqual(kinds(jobs),[])
  // A later click asks again.
  state.activateGroup(row,'default');assert.ok(state.approvalCheck)
 }
 // An open prompt closes too.
 const {state,jobs,row}=gated()
 state.activateGroup(row,'default');settle(state,jobs);assert.ok(state.approvalRequest)
 state.senderWithdrew('1-1');assert.equal(state.approvalRequest,null)
})
test('the center hears of a rejected file once, not at each click that finds it again',()=>{
 const {state,jobs,events,row}=gated();approve(state,['other'])
 const unreadable=[false,'','unreadable']
 for(let click=0;click<3;click++) {
  state.activateGroup(row,'default');settle(state,jobs,unreadable)
  assert.equal(state.approvalRequest.key,'1-1');state.closeApproval()
 }
 assert.equal(state.approvalsState,'unreadable')
 assert.deepEqual(events.filter(e=>e==='poke:approvals'),['poke:approvals'],'one change, one notice')
 // Another error is news again; so is the file read once more.
 state.rejectApprovals('Another error');assert.equal(events.filter(e=>e==='poke:approvals').length,2)
 state.helperUnavailable=true;state.retryApprovals();state.retryApprovals()
 assert.equal(events.filter(e=>e==='poke:approvals').length,3)
})
test('a rejected file drops every grant from the list, whichever job finds it',()=>{
 for(const start of [
  state=>state.loadApprovals(),
  state=>state.removeApproval(JSON.stringify({argv:['other']})),
  (state,jobs)=>{state.activateGroup(state.displayGroups[0],'default');settle(state,jobs);state.approvalArmed=true;state.approvalSeen=true;state.answerApproval(state.approvalRequest.id,'always')},
 ]) {
  const {state,jobs,launched}=gated();approve(state,['other'],['mpv','/tmp/a.mp4'])
  start(state,jobs)
  jobs.shift().done(false,'','unreadable')
  assert.deepEqual(plain(state.approvedCommands),[]);assert.equal(state.approvalsState,'unreadable');assert.deepEqual(launched,[])
  // The formerly allowed command asks: the helper rejects the file at the click too.
  state.approvalRequest=null;state.displayGroups=[{...state.displayGroups[0],execArgv:'["mpv","/tmp/a.mp4"]'}]
  state.activateGroup(state.displayGroups[0],'default');settle(state,jobs,[false,'','unreadable'])
  assert.ok(state.approvalRequest);assert.deepEqual(launched,[])
 }
 // An answer that is not a valid list counts as a rejected file.
 const {state,jobs}=gated();approve(state,zendesk);state.loadApprovals()
 jobs.shift().done(true,'{"commands": "x"}')
 assert.deepEqual(plain(state.approvedCommands),[]);assert.equal(state.approvalsState,'unreadable')
})
test('an older reply never changes the list after a newer change',()=>{
 // A read that was queued before a removal answers with the entry still there.
 const read=gated();approve(read.state,zendesk,['other'])
 read.state.loadApprovals()
 assert.equal(read.state.removeApproval(JSON.stringify({argv:['other']})),'pending')
 read.jobs.shift().done(true,JSON.stringify({commands:[zendesk,['other']]}))
 assert.deepEqual(plain(read.state.approvedCommands),[zendesk,['other']],'the read came before the removal')
 read.jobs.shift().done(true,JSON.stringify({commands:[zendesk]}))
 assert.deepEqual(plain(read.state.approvedCommands),[zendesk])
 // An Always allow saved before a removal: it still runs, the removal stays.
 const save=gated();approve(save.state,['other'])
 save.state.activateGroup(save.row,'default');settle(save.state,save.jobs);save.ready()
 save.state.answerApproval(save.state.approvalRequest.id,'always')
 assert.equal(save.state.removeApproval(JSON.stringify({argv:['other']})),'pending')
 save.jobs.shift().done(true,JSON.stringify({commands:[['other'],zendesk]}))
 assert.deepEqual(plain(save.state.approvedCommands),[['other']],'the save came before the removal')
 assert.deepEqual(kinds(save.jobs),['revoke','forget'])
 save.jobs.shift().done(true,JSON.stringify({commands:[zendesk]}))
 assert.deepEqual(plain(save.state.approvedCommands),[zendesk])
 save.jobs.shift().done(true);assert.deepEqual(save.launched,[zendesk])
})
test('Cancel works while Always allow is saved, and a new prompt does not inherit the saving',()=>{
 const {state,jobs,launched,ready,row}=gated()
 state.activateGroup(row,'default');settle(state,jobs);ready();const first=state.approvalRequest.id
 assert.equal(state.answerApproval(first,'always'),true);assert.equal(state.approvalSaving,true)
 assert.equal(state.answerApproval(first,'decline'),true,'Cancel while saving');assert.equal(state.approvalRequest,null)
 jobs.shift().done(true,JSON.stringify({commands:[zendesk]}))
 assert.deepEqual(launched,[]);assert.deepEqual(kinds(jobs),[],'the cancelled command does not run')
 // A second prompt while the first one's save is pending.
 const other=gated();other.state.activateGroup(other.row,'default');settle(other.state,other.jobs);other.ready()
 other.state.answerApproval(other.state.approvalRequest.id,'always')
 const second=['mpv','/tmp/a.mp4']
 other.state.displayGroups.push({key:'2-2',keys:['2-2'],originalId:2,app:'Other',execArgv:JSON.stringify(second),actionsJson:'[]'})
 other.state.activateGroup(other.state.displayGroups[1],'default');settle(other.state,other.jobs)
 assert.deepEqual(Array.from(other.state.approvalRequest.argv),second);assert.equal(other.state.approvalSaving,false)
 const id=other.state.approvalRequest.id
 other.jobs.shift().done(true,JSON.stringify({commands:[zendesk]}))
 assert.equal(other.state.approvalRequest.id,id);assert.equal(other.state.approvalSaving,false);assert.deepEqual(other.launched,[])
 assert.equal(other.state.answerApproval(id,'decline'),true);assert.equal(other.state.approvalRequest,null);assert.deepEqual(other.launched,[])
})
test('the prompt needs to be armed even when the whole command was seen',()=>{
 const {state,jobs,launched,row}=gated()
 state.activateGroup(row,'default');settle(state,jobs);state.approvalArmed=false;state.approvalSeen=true
 for(const choice of ['once','always'])assert.equal(state.answerApproval(state.approvalRequest.id,choice),false,choice)
 assert.deepEqual(jobs,[]);assert.deepEqual(launched,[]);assert.ok(state.approvalRequest)
})
test('a duplicate that merges into the card keeps its prompt, which still runs',()=>{
 const {state,jobs,launched,ready,row}=gated()
 state.activateGroup(row,'default');settle(state,jobs);ready();const id=state.approvalRequest.id
 // The newest duplicate's key becomes the group's.
 state.displayGroups=[{...row,key:'2-2',keys:['2-2','1-1']}];state.checkApproval()
 assert.equal(state.approvalRequest.id,id);assert.equal(state.approvalHolds(state.displayGroups[0]),true)
 assert.equal(state.answerApproval(id,'once'),true)
 assert.deepEqual(JSON.parse(jobs[0].payload).keys,['2-2','1-1']);jobs.shift().done(true);assert.deepEqual(launched,[zendesk])
})
test('a touch tap that opens the prompt sets its dead zone, though the pointer left the window on release',()=>{
 const {state,jobs,launched,row}=gated()
 // A tap: press and release at one spot, then the window sees no pointer.
 state.notePointer('TEST-1',300,200,'press');state.activateGroup(row,'default')
 state.notePointer('TEST-1',300,200,'release');state.clearActivationPointer();state.pointerLeft('TEST-1')
 assert.equal(state.pointerAt,null)
 settle(state,jobs);state.approvalArmed=true;state.approvalSeen=true
 assert.equal(state.approvalRequest.screen,'TEST-1');assert.deepEqual(plain(state.approvalOrigin),{x:300,y:200})
 const id=state.approvalRequest.id
 // A second tap at the same spot approves nothing; one 32 px away approves at once.
 state.notePointer('TEST-1',310,205,'press');assert.equal(state.answerApproval(id,'once',true),false)
 state.notePointer('TEST-1',310,205,'release');state.pointerLeft('TEST-1')
 state.notePointer('TEST-1',300,232,'press')
 assert.equal(state.answerApproval(id,'once',true),true);jobs.shift().done(true);assert.deepEqual(launched,[zendesk])
})
test('the dead zone is around where the pointer was when the prompt opened; the opening release does not count',()=>{
 const {state,jobs,launched,ready,row}=gated()
 // Pressed at 300,200 on TEST-1, slid 40 px inside the card's button, released:
 // the card handles the click on release, before the release is seen.
 state.notePointer('TEST-1',300,200,'press');state.notePointer('TEST-1',300,240,'move')
 state.activateGroup(row,'default');state.notePointer('TEST-1',300,240,'release');assert.equal(state.activationPointer,null)
 settle(state,jobs);ready()
 assert.equal(state.approvalRequest.screen,'TEST-1');assert.deepEqual(plain(state.approvalOrigin),{x:300,y:240})
 assert.equal(state.approvalPointerClear,false,'the release that opened the prompt is no observation')
 const id=state.approvalRequest.id
 // A second click at the same place, small moves, another output: nothing.
 for(const [screen,x,y] of [['TEST-1',300,240],['TEST-1',320,255],['TEST-2',0,0]]) {
  state.notePointer(screen,x,y,'move');state.notePointer(screen,x,y,'press');state.notePointer(screen,x,y,'release')
  assert.equal(state.answerApproval(id,'once',true),false,`${screen} ${x},${y}`)
 }
 assert.deepEqual(jobs,[]);assert.deepEqual(launched,[])
 // A release far away is still no observation.
 state.notePointer('TEST-1',300,400,'release');assert.equal(state.approvalPointerClear,false)
 // A press 32 px away approves with that one press (a tap).
 state.notePointer('TEST-1',300,272,'press')
 assert.equal(state.answerApproval(id,'once',true),true);jobs.shift().done(true);assert.deepEqual(launched,[zendesk])
})
test('with no pointer on the prompt\'s output, the first tap sets the origin and a tap 32 px away approves',()=>{
 const center=commandFixture();center.state.retainHistoryAction(center.row,center.ref)
 center.state.invokeCenterDefault('10-1');settle(center.state,center.jobs);center.state.approvalArmed=true;center.state.approvalSeen=true
 assert.equal(center.state.approvalOrigin,null);assert.equal(center.state.approvalRequest.screen,'')
 center.state.shownOn='TEST-1'
 // A touch: the first tap on Run once sets the origin and runs nothing.
 center.state.notePointer('TEST-1',100,100,'press');center.state.notePointer('TEST-1',100,100,'release')
 assert.equal(center.state.answerApproval(center.state.approvalRequest.id,'once',true),false)
 assert.deepEqual(center.jobs,[])
 // A second tap on another spot of the button, 40 px away.
 center.state.notePointer('TEST-1',140,100,'press')
 assert.equal(center.state.answerApproval(center.state.approvalRequest.id,'once',true),true)
 // The keyboard answers without the dead zone.
 const keys=gated();keys.state.activateGroup(keys.row,'default');settle(keys.state,keys.jobs);keys.ready()
 assert.equal(keys.state.answerApproval(keys.state.approvalRequest.id,'once'),true)
})
test('the prompt opens on the output that was clicked; without a pointer, on the first that shows the card',()=>{
 // monitor "all": the card shows on TEST-1 and TEST-2.
 const {state,jobs,row}=gated()
 state.notePointer('TEST-2',40,60,'press');state.activateGroup(row,'default');state.notePointer('TEST-2',40,60,'release')
 settle(state,jobs)
 assert.equal(state.approvalScreen,'TEST-2');assert.deepEqual(plain(state.approvalOrigin),{x:40,y:60})
 state.closeApproval();state.activateGroup(row,'default');settle(state,jobs)
 assert.equal(state.approvalScreen,'TEST-1');assert.equal(state.approvalOrigin,null,'the pointer is on another output')
})
test('the approval follows a card that moves before the helper answers',()=>{
 const {state,jobs,row}=gated()
 state.notePointer('TEST-1',40,60,'press')
 state.activateGroup(row,'default')
 state.targetMonitors=['TEST-2']
 settle(state,jobs)
 assert.equal(state.approvalScreen,'TEST-2')
 assert.equal(state.approvalOrigin,null)
})
test('opened without a click, the origin is where the pointer rests, and none once it left',()=>{
 const {state,jobs,row}=gated()
 state.notePointer('TEST-1',300,200,'move')
 state.activateGroup(row,'default');settle(state,jobs)
 assert.equal(state.approvalRequest.screen,'');assert.deepEqual(plain(state.approvalOrigin),{x:300,y:200})
 state.closeApproval();state.pointerLeft('TEST-1')
 state.activateGroup(row,'default');settle(state,jobs)
 assert.equal(state.approvalOrigin,null)
})
test('a save that fails after another one answered reads the file again',()=>{
 const grants=Array.from({length:99},(_,i)=>['p'+i])
 const {state,jobs,row,ready}=gated();approve(state,...grants)
 state.activateGroup(row,'default');settle(state,jobs);ready()
 state.answerApproval(state.approvalRequest.id,'always')
 state.answerApproval(state.approvalRequest.id,'decline')
 const other=['mpv','/tmp/a.mp4']
 state.displayGroups.push({key:'2-2',keys:['2-2'],originalId:2,app:'Other',execArgv:JSON.stringify(other),actionsJson:'[]'})
 state.activateGroup(state.displayGroups[1],'default');settle(state,jobs);ready()
 state.answerApproval(state.approvalRequest.id,'always')
 jobs.shift().done(true,JSON.stringify({commands:[...grants,zendesk]}))
 jobs.shift().done(false,'','full')
 assert.deepEqual(kinds(jobs),['approvals'],'the list is read again')
 jobs.shift().done(true,JSON.stringify({commands:[...grants,zendesk]}))
 assert.equal(state.approvedCommands.length,100);assert.ok(state.approvedCommands.some(argv=>argv[0]==='omarchy-shell'))
})
test('a read that failed is tried again later; never while there is no helper',()=>{
 const {state,jobs}=gated()
 state.refuse=true;state.loadApprovals()
 assert.equal(state.approvalsRetry.running,true);assert.equal(state.approvalsRetry.interval,1000);assert.equal(state.approvalsState,'loading')
 state.loadApprovals();assert.equal(state.approvalsRetry.interval,2000)
 state.refuse=false;state.loadApprovals();jobs.shift().done(false,'','')
 assert.equal(state.approvalsRetry.interval,4000)
 state.loadApprovals();jobs.shift().done(true,JSON.stringify({commands:[]}))
 assert.equal(state.approvalsRetry.running,false);assert.equal(state.approvalsState,'ready')
 // Exit 126 or 127: the helper will not come; no retry, nothing approved.
 state.helperUnavailable=true;state.refuse=true;state.loadApprovals()
 assert.equal(state.approvalsRetry.running,false);assert.equal(state.approvalsState,'unreadable')
})
test('a center prompt closes when its notification is released, and Always allow then stores nothing',()=>{
 // DND released the silenced notification.
 const silenced=commandFixture();load(silenced.state,'releaseSilenced')
 silenced.state.retainHistoryAction(silenced.row,silenced.ref)
 assert.equal(silenced.state.invokeCenterDefault('10-1'),'checking');settle(silenced.state,silenced.jobs)
 assert.ok(silenced.state.approvalRequest)
 silenced.state.releaseSilenced(silenced.ref,1)
 assert.equal(silenced.state.approvalRequest,null)
 // Gone without a check: Always allow looks before it stores anything.
 const gone=commandFixture();gone.state.retainHistoryAction(gone.row,gone.ref)
 gone.state.invokeCenterDefault('10-1');settle(gone.state,gone.jobs);const id=gone.state.approvalRequest.id
 gone.state.approvalArmed=true;gone.state.approvalSeen=true
 gone.state.retainedHistory={}
 assert.equal(gone.state.answerApproval(id,'always'),false)
 assert.deepEqual(gone.jobs,[]);assert.deepEqual(gone.launched,[]);assert.equal(gone.state.approvalRequest,null)
})
test('a sender that reuses a retained notification\'s id while silenced closes that notification\'s prompt',()=>{
 // A silenced notification: no card, its click retained for the center.
 const {state,row,ref,jobs}=commandFixture()
 load(state,'handleNotification')
 state.retainHistoryAction(row,ref)
 assert.equal(state.invokeCenterDefault('10-1'),'checking');settle(state,jobs)
 assert.ok(state.approvalRequest)
 // The same id, a new notification (Quickshell made a new object), still silenced.
 Object.assign(state,{snapshotOf:n=>({originalId:n.id,timestamp:20,app:'Zendesk',summary:'Another'}),isQuiet:()=>true,
  suppressForFullscreen:()=>false,shouldArchiveSilenced:()=>true,writeSilenced(){}})
 state.NotificationLogic.hasRawImage=()=>false;state.NotificationLogic.notificationWithinLimits=()=>true
 state.handleNotification({id:1,closed:{connect(){}}})
 assert.equal(state.retainedHistory['10-1'],undefined,'the old notification\'s click is not kept')
 assert.equal(state.approvalRequest,null,'its prompt closed');assert.equal(state.liveKeys[1],'20-1')
})
