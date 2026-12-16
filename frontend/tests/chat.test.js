import test from 'node:test';
import assert from 'node:assert/strict';
import {makeHandler} from '../api/chat.js';

const env={OPENAI_API_KEY:'fake',UPSTASH_REDIS_REST_URL:'https://redis.example',UPSTASH_REDIS_REST_TOKEN:'fake',VERCEL:'1'};
const clock=()=>new Date('2026-12-16T12:34:30Z');
const reply={status:'completed',output:[{content:[{type:'output_text',text:JSON.stringify({
  text:'Проверьте карточку.',kind:'order',items:[{id:'1',quantity:2}],fulfillment:'takeaway',time:'2026-12-17T19:00',
})}]}]};

async function run(fetcher,{config=env,method='POST',message='Хочу ужин',ip='192.0.2.1'}={}) {
  const result={headers:{}};
  const res={setHeader:(key,value)=>{result.headers[key]=value;},
    status(code){result.code=code;return this;},
    json(data){result.data=data;}};
  await makeHandler({fetcher,env:config,clock})({method,headers:{'content-type':'application/json','x-vercel-forwarded-for':ip},
    body:{message,snapshot:{menu:[{id:'1',name:'Блюдо',price:10000,privateField:'excluded'}]}}},res);
  return result;
}

test('reserves the quotas before one bounded OpenAI call and returns a draft',async()=>{
  const urls=[];
  const result=await run(async(url,request)=>{
    urls.push(url);
    const body=JSON.parse(request.body);
    if (url===env.UPSTASH_REDIS_REST_URL) {
      assert.equal(body[0],'EVAL');
      assert.equal(body[2],3);
      assert.match(body[3],/^warm-evening:ai:production:ip:2026-12-16T12:34:[0-9a-f]{64}$/);
      assert.deepEqual(body.slice(4,9),['warm-evening:ai:day:2026-12-16','warm-evening:ai:month:2026-12',5,20,100]);
      assert.match(body[1],/redis.call\('GET'/);
      assert.match(body[1],/redis.call\('INCR'/);
      return Response.json({result:0});
    }
    assert.equal(body.store,false);
    assert.equal(body.max_output_tokens,800);
    assert.equal(JSON.parse(body.input).snapshot.menu[0].privateField,undefined);
    return Response.json(reply);
  });
  assert.deepEqual(urls,[env.UPSTASH_REDIS_REST_URL,'https://api.openai.com/v1/responses']);
  assert.equal(result.code,200);
  assert.deepEqual(result.data.draft.payload.quantities,{'1':2});
});

for (const level of [1,2,3]) test('blocks OpenAI at quota '+level,async()=>{
  let calls=0;
  const result=await run(async url=>{calls++;assert.equal(url,env.UPSTASH_REDIS_REST_URL);return Response.json({result:level});});
  assert.equal(calls,1);
  assert.equal(result.code,429);
  assert.ok(Number(result.headers['Retry-After'])>0);
});
test('fails closed on missing configuration, untrusted IP, invalid messages and Redis errors',async()=>{
  const noCall=()=>assert.fail('Unexpected outbound request');
  assert.equal((await run(noCall,{config:{}})).code,503);
  assert.equal((await run(noCall,{ip:'spoofed'})).code,503);
  assert.equal((await run(noCall,{message:''})).code,400);
  assert.equal((await run(noCall,{message:'a'.repeat(16001)})).code,413);
  const unavailable=await run(async url=>{assert.equal(url,env.UPSTASH_REDIS_REST_URL);throw new Error('Simulated outage');});
  assert.equal(unavailable.code,503);
});
test('does not retry or disclose an upstream error',async()=>{
  let openaiCalls=0;
  const result=await run(async url=>url===env.UPSTASH_REDIS_REST_URL?Response.json({result:0}):
    (++openaiCalls,new Response('upstream diagnostic',{status:500})));
  assert.equal(result.code,502);
  assert.equal(openaiCalls,1);
  assert.doesNotMatch(result.data.error,/diagnostic/);
});
test('configuration check never makes a paid request or returns credentials',async()=>{
  const result=await run(()=>assert.fail('Unexpected outbound request'),{method:'GET'});
  assert.deepEqual(result.data,{configured:true});
});
