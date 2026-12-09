const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path')
const source=fs.readFileSync(path.join(__dirname,'../Service.qml'),'utf8')
function fixture() {
 const jobs=[],events=[]
 const state=vm.createContext({popupFileQueue:[],replacementWrites:{},runNextPopupFileJob(){},busyKeys:{},actionErrors:{},handledKeys:{},liveRefs:{},liveKeys:{},centerSources:{},actionSequence:0,actionEpoch:'test',retainedHistory:{},deferredMoves:{},centerEnabled:true,historyLimit:100,centerActionLifetime:86400000,now:1000,pokes:0,helper:'helper',writeHistoryFile(){},preferences:{browserMappings:[]},console,
  NotificationLogic:{...require('../NotificationLogic.js')},BrowserIdentity:require('../BrowserIdentity.js'),isRestoredRow:()=>false,
  omarchyPath:'/omarchy',processes:[],appWindowBrowsers:{vivaldi:true,chromium:true,'google-chrome':true,chrome:true,brave:true,'microsoft-edge':true,msedge:true},
  siteFocusProcess:{createObject:(parent,props)=>{const proc={...props,done:null,running:false,destroyed:0,destroy(){proc.destroyed++}};state.processes.push(proc);return proc}},
  Qt:{callLater:f=>f()},
  enqueueHelperJob:(op,data,done)=>jobs.push({command:op,done:done||null,payload:JSON.stringify(data)}),
  notifyCenter:()=>events.push('center'),centerActionsChanged(){state.pokes++},removeKeys:()=>events.push('remove'),scheduleRebuild(){},Util:{execArgv:()=>events.push('launch')}})
 state.service=state
 state.actionNow=()=>state.now
 loadService(state,['invalidateReplacementWrite','cancelPendingWrites','retainHistoryAction','releaseHistoryAction','releaseHistoryKeys','releaseHistoryBefore','invokeLiveAction','invokeCenterDefault','centerSnapshot','centerSourceMatches','centerActionStatus','dropRetained','refreshPopup','watchForUpdates','centerButtons','centerActionBusy','centerActionList','invokeCenterAction','expireCenterActions','activateGroup','activateSender','siteFocusCandidate','regexLiteral','focusSiteWindow','finishSiteFocus','dismissGroup','commitHandled','finishAction','pruneHandledKeys','deleteDeferredArchives','runExecAction'])
 return {state,jobs,events,row:{key:'1-1',keys:['1-1'],originalId:1,app:'Test'}}
}
function centerFixture(rows) {
 const f=fixture()
 f.state.popupModel={count:rows.length,get:i=>rows[i]}
 f.state.NotificationLogic.imageStem=row=>`${row.timestamp}-${row.originalId}`
 return f
}
function observe(state, row, ref) {
 const timestamp=row.timestamp,id=row.originalId,key=timestamp+'-'+id
 Object.assign(ref,{id,summary:row.summary||'',body:row.body||'',appName:row.app||'',desktopEntry:row.desktopEntry||'',
  hints:{'omarchy-exec-argv':row.execArgv||'','omarchy-actions':row.execActions||''}})
 Object.assign(row,state.centerSnapshot(ref,state.NotificationLogic.snapshotOf(ref,timestamp)))
 state.liveRefs[id]=ref;state.liveKeys[id]=key
 return row.actionRevision
}
function retainedFixture() {
 const f=centerFixture([]),row={timestamp:10,originalId:1,app:'Vivaldi',transient:false}
 const ref={tracked:true,actions:[{identifier:'default',invoke(){f.events.push('invoke')}}],dismiss(){this.tracked=false;f.events.push('closed')}}
 f.state.liveRefs[1]=ref;f.state.liveKeys[1]='10-1'
 return {...f,row,ref}
}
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
function loadService(s, names) {
 for (const name of names) {
  const start=source.indexOf('  function '+name+'(')
  assert.notEqual(start,-1,name)
  vm.runInContext(source.slice(start,source.indexOf('\n  }',start)+4),s)
 }
}


module.exports={fixture,centerFixture,observe,retainedFixture,commandFixture,loadService}
