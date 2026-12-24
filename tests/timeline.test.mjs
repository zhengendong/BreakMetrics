import {test} from 'node:test';
import assert from 'node:assert/strict';
import {frameAt,seekTime,visible} from '../frontend/src/timeline.ts';
const ticks=[0,40,165,205,480,520,680,720];
const p={timebase:1000,frames:ticks.map(t=>[t,null]),endTick:760};
test('VFR: exact boundaries and interior seek targets agree',()=>{
  ticks.forEach((t,i)=>{
    assert.equal(frameAt(p,t/1000),i);
    assert.equal(frameAt(p,seekTime(p,i)),i);
    if(i)assert.equal(frameAt(p,(t-1)/1000),i-1);
  });
});
test('hidden joints do not get rendered as valid observations',()=>{
  assert.equal(visible([.2,.3,.499]),false);
  assert.equal(visible(null),false);
  assert.equal(visible([1.2,.3,.98]),false);
  assert.equal(visible([.2,.3,.95]),true);
});
import {frameAtRatio,tickAtFrame} from '../frontend/src/timeline.ts';
import {segAtFrame,segmentJudged,jointStatuses,repeatedDeviations} from '../frontend/src/segments.ts';
test('PTS click picking inverts the tick-proportional bar (VFR)',()=>{
  // Bar x is proportional to tick; picking must land on the frame whose
  // PTS interval contains that tick, not the uniform-index frame.
  ticks.forEach((t,i)=>{
    assert.equal(frameAtRatio(p,t/p.endTick),i);
    assert.equal(frameAtRatio(p,seekTime(p,i)*p.timebase/p.endTick),i);
  });
  assert.equal(frameAtRatio(p,0),0);
  assert.equal(frameAtRatio(p,1),ticks.length-1);
  // Uniform indexing would pick frame 4 at ratio 0.5; PTS picks frame 3
  // (tick 380 < 480), which is the frame actually shown there.
  assert.equal(frameAtRatio(p,0.5),3);
});
test('final segment end maps to endTick, not last frame start',()=>{
  assert.equal(tickAtFrame(p,ticks.length),p.endTick);
  assert.equal(tickAtFrame(p,ticks.length+5),p.endTick);
  assert.equal(tickAtFrame(p,0),0);
});
test('segAtFrame: before/gap/after are unjudged, never fall back',()=>{
  const segs=[{startFrame:10,endFrameExclusive:20},
              {startFrame:30,endFrameExclusive:40}];
  assert.equal(segAtFrame(segs,0),-1);
  assert.equal(segAtFrame(segs,9),-1);
  assert.equal(segAtFrame(segs,10),0);
  assert.equal(segAtFrame(segs,19),0);
  assert.equal(segAtFrame(segs,20),-1);
  assert.equal(segAtFrame(segs,25),-1);
  assert.equal(segAtFrame(segs,39),1);
  assert.equal(segAtFrame(segs,40),-1);
  assert.equal(segAtFrame(segs,50),-1);
  assert.equal(segAtFrame([],0),-1);
});
const metric=(key,deviation)=>({key,label:key,unit:'deg',core:true,value:1,
  displayValue:1,deviation,outsideDistance:0,evidenceStatus:null,
  evidenceFrames:[],reference:null});
const seg=(over={})=>({segmentId:'s',attempt:1,cycle:2,phase:'P_LEFT',
  phaseLabel:'左侧',stage:'connection',startFrame:0,anchorFrame:0,
  endFrame:10,endFrameExclusive:10,originalAnchorFrame:null,
  anchorSeconds:0,windowFrames:[],counts:{},metrics:[],
  anchorSource:'automatic_experimental',anchorConfidence:null,
  anchorCorrected:false,cycleStatus:'supported',evidenceStatus:'observed',
  ...over});
test('segmentJudged: IDLE/UNKNOWN/unclosed/low-confidence unjudged',()=>{
  assert.equal(segmentJudged(seg()),true);
  assert.equal(segmentJudged(seg({phase:'IDLE'})),false);
  assert.equal(segmentJudged(seg({phase:'UNKNOWN'})),false);
  assert.equal(segmentJudged(seg({cycleStatus:'incomplete'})),false);
  assert.equal(segmentJudged(seg({cycleStatus:'uncertain'})),false);
  assert.equal(segmentJudged(seg({cycleStatus:'rejected'})),false);
  assert.equal(segmentJudged(seg({evidenceStatus:'unavailable'})),false);
  assert.equal(segmentJudged(undefined),false);
});
test('jointStatuses: unjudged empty; mirror maps back to raw left/right',()=>{
  const s=seg({metrics:[metric('left_knee_angle','above'),
                         metric('right_knee_angle','inside')]});
  assert.deepEqual(jointStatuses(s,false),{25:'out',26:'ok'});
  // mirror=true: left metric was measured on the raw right knee.
  assert.deepEqual(jointStatuses(s,true),{26:'out',25:'ok'});
  assert.deepEqual(jointStatuses(seg({phase:'IDLE',
    metrics:[metric('left_knee_angle','above')]}),false),{});
  assert.deepEqual(jointStatuses(undefined,false),{});
});
test('repeatedDeviations: same phase across complete cycles only',()=>{
  const mk=(cycle,phase,status)=>seg({cycle,phase,cycleStatus:status,
    metrics:[metric('hip_height_shoulder','below')]});
  assert.equal(repeatedDeviations(
    [mk(2,'P_LEFT','supported'),mk(3,'P_LEFT','supported')]).length,1);
  assert.equal(repeatedDeviations(
    [mk(2,'P_LEFT','supported'),mk(2,'P_FRONT','supported')]).length,0);
  assert.equal(repeatedDeviations(
    [mk(2,'P_LEFT','supported'),mk(3,'P_LEFT','uncertain')]).length,0);
});
