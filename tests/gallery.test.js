// Run with node --test tests/gallery.test.js. No browser or GPU required.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function gallery() {
  const source = readFileSync(path.join(__dirname, '../static/role-selection.js'), 'utf8');
  const api = vm.runInNewContext(source + '\n;({selections, selectionKey, galleryRow, matchesStatus, galleryBadge, redrawParams, results})');
  const row = item=>api.galleryRow(item,api.selectionKey('defaults'));
  return {...api, row, galleryImage:item=>row(item).image, hasResult:item=>api.matchesStatus(row(item),'done')};
}
const ref = (character_id, ref_id=0) => ({character_id,ref_id});
const run = (id,params={},extra={}) => ({id,params,status:'done',image:id+'.png',...extra});

test('clear Red, view style-only, then restore Red without losing the pinned cover',()=>{
  const g=gallery();
  const item={cover:8,runs:[run(12,{character_id:1}), run(8,{character_id:1}), run(7), run(6)]};
  for (const [refs,expected] of [[[ref(1)],8],[[],7],[[ref(2)],undefined],[[ref(1)],8]]) {
    g.selections.defaults=refs;
    assert.equal(g.galleryImage(item)?.id,expected);
    assert.equal(g.hasResult(item),expected!==undefined);
    assert.equal(g.results(item).length,4);
    assert.equal(item.cover,8);
  }
});

test('other combinations, missing images, deleted characters and failures cannot fill a style-only slot',()=>{
  const g=gallery();
  const item={cover:6,runs:[
    run(7,{}, {status:'failed'}),run(6,{character_refs:[ref(2),ref(1)]}),
    run(5,{character_id:1,character_refs:[]}),run(4,{}, {character_deleted:true}),run(3,{}, {image:null})
  ]};
  assert.equal(g.galleryImage(item),undefined);
  assert.equal(g.hasResult(item),false);
  item.runs.push(run(2,{character_refs:[]},{batch:'scenes'}));
  assert.equal(g.galleryImage(item).id,2);
  assert.equal(g.hasResult(item),true);
  item.runs.push(run(1,{}));
  assert.equal(g.galleryImage(item).id,1);
  item.cover=2;
  assert.equal(g.galleryImage(item).id,2);
});

test('ordered group and single-person multi-reference results match their own slots',()=>{
  const g=gallery();
  const sets=[[ref(1),ref(2)],[ref(2),ref(1)],[ref(1),ref(1,4)],[ref(1)],[]];
  const item={cover:1,runs:sets.map((refs,i)=>run(i+1,{character_refs:refs}))};
  sets.forEach((refs,i)=>{
    g.selections.defaults=refs.map(r=>({...r,strength:0.8}));
    assert.equal(g.galleryImage(item).id,i+1);
    assert.equal(g.hasResult(item),true);
  });
});

test('cancelled or failed attempts never provide a default seed, prompt or blend for a new draw',()=>{
  const g=gallery(), refs=[ref(1),ref(2)];
  g.selections.defaults=refs;
  for (const status of ['cancelled','failed']) {
    const attempt=run(5,{character_refs:refs,seed:5,positive:'old',blend:[{id:1}]},{status,image:null});
    const row=g.row({cover:4,runs:[attempt,run(4)]});
    assert.equal(row.image,undefined);
    assert.equal(g.redrawParams(row.first),undefined);
    assert.equal(g.matchesStatus(row,'new'),true);
    assert.equal(g.matchesStatus(row,'failed'),status==='failed');
    assert.equal(g.galleryBadge(row),status);
    assert.equal(row.otherResults,true);
  }
});

test('a cancelled retry leaves the successful image available, a failed retry still reports an error',()=>{
  const g=gallery();
  for (const status of ['cancelled','failed']) {
    const row=g.row({cover:2,runs:[run(5,{}, {status,image:null}),run(4,{seed:4}),run(2,{seed:2})]});
    assert.equal(row.image.id,2);
    assert.equal(row.first.id,4);
    assert.equal(g.matchesStatus(row,'done'),true);
    assert.equal(g.matchesStatus(row,'new'),false);
    assert.equal(g.galleryBadge(row),status==='failed'?'failed':'done');
  }
});

test('a running scene takes priority over later queued scenes without mixing role results',()=>{
  const g=gallery(), p={character_id:1};
  const item={runs:[run(4,p,{status:'queued'}),run(3,p,{status:'running'}),run(2,p)]};
  const row=g.row(item);
  assert.equal(row.active.id,3);
  assert.equal(g.galleryBadge(row),'running');
  assert.equal(row.latest,undefined);
  assert.equal(g.matchesStatus(row,'busy'),true);
  assert.equal(g.matchesStatus(row,'new'),false);
  assert.equal(g.matchesStatus(row,'done'),false);
  g.selections.defaults=[ref(1)];
  assert.equal(g.galleryImage(item).id,2);
  assert.equal(g.galleryBadge(g.row(item)),'running');
});

test('filtering and displaying one gallery row inspect the history only once',()=>{
  const g=gallery();
  let reads=0;
  const runs=Array.from({length:100},(_,i)=>({...run(100-i),get params(){reads++;return {};}}));
  const row=g.row({runs,cover:1});
  for (const status of ['','done','new','failed','busy']) g.matchesStatus(row,status);
  assert.equal(g.galleryBadge(row),'done');
  assert.equal(row.image.id,1);
  assert.equal(reads,runs.length);
});

test('batch count and seed preview stay exact at the largest supported integer',()=>{
  const source=readFileSync(path.join(__dirname,'../static/reroll.js'),'utf8');
  const limits=vm.runInNewContext(source+'\n;rerollLimits',{window:{addEventListener(){}}});
  const max=Number.MAX_SAFE_INTEGER;
  assert.equal(limits(2,250,0).total,500);
  assert.equal(limits(2,251,0).total,502);
  for (const n of [0,1.5,501,NaN]) assert.equal(limits(1,n,0).countOK,false);
  for (const start of [-1,0.5,NaN,max]) assert.equal(limits(1,2,start).seedOK,false);
  assert.equal(limits(1,2,max-1).last,max);
  assert.equal(limits(1,2,max-1).seedOK,true);
  assert.equal(limits(1,1,max).seedOK,true);
});

test('filter base models by filename or folder without hiding custom names in the source',()=>{
  const source=readFileSync(path.join(__dirname,'../static/settings.js'),'utf8');
  const filter=vm.runInNewContext(source+'\n;modelsForWorkspace',{window:{addEventListener(){}}});
  const names=['anima-base.safetensors','ANIMA\\custom.safetensors','MOSS-Image/custom.safetensors',
    'my-moss.safetensors','animatediff.safetensors','custom.safetensors'];
  assert.deepEqual(filter(names,false),names.slice(0,2));
  assert.deepEqual(filter(names,true),names.slice(2,4));
  assert.equal(names.length,6);
});

test('Pixel Decoder hints distinguish 1x and 2x files, ignoring parent folders',()=>{
  const source=readFileSync(path.join(__dirname,'../static/settings.js'),'utf8');
  const scale=vm.runInNewContext(source+'\n;pidScale',{window:{addEventListener(){}}});
  assert.equal(scale('models/flux2_litepid_sharp.safetensors'),1);
  assert.equal(scale('2x\\flux2_fullpid.safetensors'),1);
  assert.equal(scale('MOSS-Image\\flux2_fullpid_anime2x.safetensors'),2);
  assert.equal(scale('flux2_litepid_real2X.safetensors'),2);
});

function dropTarget() {
  const window={}, drag={hidden:true}, imports=[];
  const source=readFileSync(path.join(__dirname,'../static/file-drop.js'),'utf8');
  vm.runInNewContext(source,{
    window, $:()=>drag, topDialog:()=>window.dialog, onCharacters:()=>!!window.characters,
    importFiles:(files,characters)=>imports.push({files,characters})
  });
  const event=()=>({
    target:{tagName:'IMG'}, preventDefault(){},
    dataTransfer:{types:['Files'],files:[{name:'preview.png'}],setData(type){this.types.push(type);}}
  });
  return {window,drag,imports,event};
}

test('dragging an existing thumbnail never imports its file or blocks later external drops',()=>{
  const {window,drag,imports,event}=dropTarget();
  const internal=event();
  window.ondragstart(internal);
  window.ondragover(internal);
  assert.equal(drag.hidden,true);
  assert.equal(internal.dataTransfer.dropEffect,'none');
  window.ondrop(internal);
  assert.equal(imports.length,0);

  // A cancelled image drag has no corresponding drop.
  window.ondragstart(event());
  for (const characters of [false,true]) {
    window.characters=characters;
    const external=event();
    window.ondragover(external);
    assert.equal(drag.hidden,false);
    window.ondrop(external);
    assert.equal(drag.hidden,true);
    assert.deepEqual(imports.shift(),{files:external.dataTransfer.files,characters});
    assert.equal(imports.length,0);
  }
});

test('non-file drags, empty drops and dialogs do not submit imports',()=>{
  const {window,drag,imports,event}=dropTarget();
  const text=event();
  text.dataTransfer.types=['text/plain'];
  window.ondragover(text);
  assert.equal(drag.hidden,true);
  window.ondrop(text);
  const empty=event();
  empty.dataTransfer.files=[];
  window.ondrop(empty);
  window.dialog={};
  window.ondragover(event());
  assert.equal(drag.hidden,true);
  window.ondrop(event());
  assert.equal(imports.length,0);
});

test('renamed style cards and stripped .sdcard.png files require preview, ordinary PNGs do not',async()=>{
  const source=readFileSync(path.join(__dirname,'../static/style-cards.js'),'utf8');
  const detect=vm.runInNewContext(source+'\n;isStyleCard',{$:()=>({})});
  const file=(name,marker)=>Object.assign(new Blob([new Uint8Array(37),marker]),{name});
  assert.equal(await detect(file('renamed.png','sdCa')),true);
  assert.equal(await detect(file('sample.SDCARD.PNG','IDAT')),true);
  assert.equal(await detect(file('ref.png','IDAT')),false);
});

function cardLinks(fetch) {
  const source=['style-cards.js','card-link.js'].map(file=>
    readFileSync(path.join(__dirname,'../static',file),'utf8')).join('\n');
  return vm.runInNewContext(source+'\n;({cardLinkURL,downloadStyleCard})',{
    $:()=>({}),window:{addEventListener(){}},URL,File,fetch
  });
}

test('gallery links preserve signed query strings and accept Markdown and Discord formatting',()=>{
  const {cardLinkURL}=cardLinks();
  const url='https://cdn.discordapp.com/attachments/123/456/x.png?ex=abc&is=123&hm=a%2Bb%3D&';
  for (const input of [url,'  <'+url+'>  ','['+url+']('+url.replaceAll('&','\\&')+')',
                      '![preview]('+url+')',url+'#part']) {
    assert.equal(cardLinkURL(input).href,url);
  }
  for(const input of ['javascript:void(0)','file:///photo.png','data:image/png,a','http://example.com/a.png',
                      'https://a:b@example.org/x','https://example.org/a\nb']) {
    assert.throws(()=>cardLinkURL(input));
  }
});

test('a link downloads once without credentials and does not pass the URL on as a filename',async()=>{
  const header=new Uint8Array(41);
  header.set([137,80,78,71,13,10,26,10]);
  header.set([115,100,67,97],37);
  const signal=new AbortController().signal;
  let requests=0;
  const {downloadStyleCard}=cardLinks((url,options)=>{
    requests++;
    assert.equal(options.credentials,'omit');
    assert.equal(options.referrerPolicy,'no-referrer');
    assert.equal(options.redirect,'error');
    assert.equal(options.signal,signal);
    return new Response(header);
  });
  const result=await downloadStyleCard(new URL('https://example.org/random.png?private=1'),signal,()=>{});
  assert.equal(requests,1);
  assert.equal(result.name,'画风卡.png');
  assert.equal(result.size,41);
});

test('link import rejects expired links, web pages, ordinary PNGs and oversized streams',async()=>{
  const mb=new Uint8Array(1024*1024);
  let chunks=0;
  const stream={getReader:()=>({read:()=>({done:++chunks>33,value:mb})})};
  for(const [response,reason] of [
    [new Response(null,{status:403}),/过期/],
    [new Response('<html>',{headers:{'content-type':'text/html'}}),/网页/],
    [new Response(new Uint8Array([137,80,78,71,13,10,26,10])),/未找到画风卡/],
    [new Response(null,{headers:{'Content-Length':String(32*1024*1024+1)}}),/32 MB/],
    [{ok:true,headers:new Headers(),body:stream},/32 MB/]
  ]) {
    await assert.rejects(cardLinks(()=>response).downloadStyleCard('https://example.org/demo',null,()=>{}),reason);
  }
});
