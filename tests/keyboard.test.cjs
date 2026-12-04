// 4.5 notifications IPC parity: act, keyboard mode, numbered buttons.
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path')
const source=fs.readFileSync(path.join(__dirname,'../Service.qml'),'utf8')
const Qt={Key_Escape:1,Key_Down:2,Key_J:3,Key_Tab:4,Key_Up:5,Key_K:6,Key_Backtab:7,Key_Return:8,Key_Enter:9,Key_Space:10,Key_Delete:11,Key_Backspace:12,Key_X:13}
function fixture(groups) {
 const events=[]
 const s=vm.createContext({Qt,NotificationLogic:require('../NotificationLogic.js'),Features:{offers:row=>row.offers||{codes:'',link:''}},
  displayGroups:groups,targetMonitors:['A'],fullscreenMonitors:[],preferences:{suppressFullscreen:false,fullscreenCritical:true},liveRefs:{},busyKeys:{},keyboardMode:false,keyboardKey:'',isRestoredRow:()=>false,approvalRequest:null,
  keyboardIdle:{restart(){},stop(){}},activateGroup:(g,id)=>events.push('activate:'+g.key+':'+id),
  featureAction:(g,k,v)=>events.push(k+':'+v),dismissGroup:(g,x)=>events.push('dismiss:'+g.key+':'+x)})
 s.service=s
 for(const name of ['showsGroupOn','screenShowing','groupFor','newestGroup','deedsFor','clickable','runDeed','actOnNewest','startKeyboard','stopKeyboard','moveSelection','keyboardPressed']) {
  const start=source.indexOf(`  function ${name}(`);assert.notEqual(start,-1,name)
  vm.runInContext(source.slice(start,source.indexOf('\n  }',start)+4),s)
 }
 return {s,events}
}
const card=(key,extra={})=>({key,keys:[key],originalId:Number(key.split('-')[1]),actionsJson:'[]',execArgv:'',execActions:'',...extra})
test('act dismisses a card with nothing to do, clicks a clickable one, presses a sole button',()=>{
 let f=fixture([card('1-1')]);assert.equal(f.s.actOnNewest(),true);assert.deepEqual(f.events,['dismiss:1-1:false'])
 f=fixture([card('1-1',{execArgv:'["omarchy-launch-x"]'})]);f.s.actOnNewest();assert.deepEqual(f.events,['activate:1-1:default'])
 f=fixture([card('1-1',{actionsJson:'[{"identifier":"reply","text":"Reply"}]'})]);f.s.actOnNewest();assert.deepEqual(f.events,['activate:1-1:reply'])
 f=fixture([]);assert.equal(f.s.actOnNewest(),false)
})
test('act with several choices hands the keyboard over; keys move, number and dismiss',()=>{
 const exec=JSON.stringify([{label:'Open',argv:['mpv','/tmp/x']},{label:'Omacut',argv:['omacut','/tmp/x']}])
 const f=fixture([card('2-2',{execActions:exec}),card('1-1')])
 f.s.actOnNewest();assert.equal(f.s.keyboardMode,true);assert.equal(f.s.keyboardKey,'2-2')
 assert.equal(f.s.keyboardPressed(Qt.Key_J,'j'),true);assert.equal(f.s.keyboardKey,'1-1')
 f.s.keyboardPressed(Qt.Key_Up,'');assert.equal(f.s.keyboardKey,'2-2')
 assert.equal(f.s.keyboardPressed(Qt.Key_X,'x'),false)
 f.s.keyboardPressed(0,'2');assert.deepEqual(f.events,['exec:1']);assert.equal(f.s.keyboardMode,false)
 f.s.startKeyboard('1-1');f.s.keyboardPressed(Qt.Key_Delete,'');assert.equal(f.events.pop(),'dismiss:1-1:true')
 f.s.keyboardPressed(Qt.Key_Return,'');assert.equal(f.events.pop(),'activate:1-1:default');assert.equal(f.s.keyboardMode,false)
 f.s.startKeyboard('');f.s.keyboardPressed(Qt.Key_Escape,'');assert.equal(f.s.keyboardMode,false)
 assert.equal(f.s.keyboardPressed(Qt.Key_Down,''),false,'keys are not taken outside keyboard mode')
})
test('keyboard focus goes to an output that shows the card, never to a fullscreen one hiding it',()=>{
 const f=fixture([card('2-2',{urgency:1}),card('1-1',{urgency:2})])
 f.s.targetMonitors=['A','B'];f.s.preferences.suppressFullscreen=true;f.s.fullscreenMonitors=['A']
 assert.equal(f.s.screenShowing(f.s.groupFor('2-2')),'B')
 assert.equal(f.s.screenShowing(f.s.groupFor('1-1')),'A','critical cards stay on a fullscreen output when allowed')
 f.s.fullscreenMonitors=['A','B']
 assert.equal(f.s.startKeyboard(''),true);assert.equal(f.s.keyboardKey,'1-1','normal cards hidden everywhere are skipped')
 f.s.keyboardPressed(Qt.Key_Up,'');assert.equal(f.s.keyboardKey,'1-1')
 f.s.preferences.fullscreenCritical=false;f.s.stopKeyboard();assert.equal(f.s.startKeyboard(''),false)
})

// The command approval prompt: the keyboard reaches it only through keyboard
// mode, starts on Cancel, and a repeated key never answers.
function promptFixture(extra={}) {
 const f=fixture([card('1-1',{execArgv:'["omarchy-launch-x"]'})])
 const answers=[]
 Object.assign(f.s,{approvalRequest:{id:7,key:'1-1',argv:['omarchy-launch-x']},approvalChoice:0,approvalDisplay:{fits:true},approvalAlwaysUnavailable:'',
  approvalScrollRequested:step=>f.events.push('scroll:'+step),
  // As in Service.qml: closing the prompt also ends keyboard mode.
  closeApproval(){f.events.push('close');f.s.approvalRequest=null;if(f.s.keyboardMode)f.s.stopKeyboard()},
  answerApproval(id,choice){answers.push(id+':'+choice);if(choice==='decline')f.s.closeApproval();return true}},extra)
 const start=source.indexOf('  function approvalKeyPressed(');assert.notEqual(start,-1)
 vm.runInContext(source.slice(start,source.indexOf('\n  }',start)+4),f.s)
 return {...f,answers}
}
test('the prompt takes the keyboard only when asked, on Cancel, and ignores repeated keys',()=>{
 const f=promptFixture()
 assert.equal(f.s.keyboardPressed(Qt.Key_Return,'',false),false,'not in keyboard mode: the key that opened the prompt is not ours')
 assert.equal(f.s.actOnNewest(),true);assert.equal(f.s.keyboardMode,true);assert.equal(f.s.approvalChoice,2,'starts on Cancel')
 assert.deepEqual(f.events,[],'act with a prompt open never clicks a card')
 f.s.keyboardPressed(Qt.Key_Tab,'');assert.equal(f.s.approvalChoice,0)
 f.s.keyboardPressed(Qt.Key_Return,'',true);assert.deepEqual(f.answers,[],'a held Enter repeats without answering')
 f.s.keyboardPressed(Qt.Key_Down,'j');f.s.keyboardPressed(Qt.Key_K,'k');assert.deepEqual(f.events,['scroll:1','scroll:-1'])
 assert.equal(f.s.keyboardPressed(0,'1'),false,'number keys do not press prompt controls')
 f.s.keyboardPressed(Qt.Key_Return,'',false);assert.deepEqual(f.answers,['7:once'])
})
test('Escape declines; Enter on Cancel declines; Tab skips controls the prompt does not show',()=>{
 let f=promptFixture();f.s.startKeyboard('');f.s.keyboardPressed(Qt.Key_Escape,'')
 assert.deepEqual(f.events,['close']);assert.equal(f.s.keyboardMode,false)
 f=promptFixture();f.s.startKeyboard('');f.s.keyboardPressed(Qt.Key_Space,' ',false)
 assert.deepEqual(f.answers,['7:decline']);assert.equal(f.s.keyboardMode,false)
 f=promptFixture({approvalAlwaysUnavailable:'full'});f.s.startKeyboard('')
 f.s.keyboardPressed(Qt.Key_Tab,'');assert.equal(f.s.approvalChoice,0);f.s.keyboardPressed(Qt.Key_Tab,'');assert.equal(f.s.approvalChoice,2,'Always allow is hidden')
 f=promptFixture({approvalDisplay:{fits:false}});f.s.startKeyboard('')
 f.s.keyboardPressed(Qt.Key_Tab,'');assert.equal(f.s.approvalChoice,2,'a command too long to show offers only Cancel')
})
