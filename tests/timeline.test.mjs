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
