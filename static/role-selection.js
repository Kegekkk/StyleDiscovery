'use strict';

// The original portrait is image 0. New selections use ordered image IDs so
// adding another photo never changes a submitted run or a saved default.
const selections = {defaults:[],redraw:[]};
const characterById = id => state?.characters?.find(c=>c.id===id);
const refImage = r => characterById(r.character_id)?.images.find(i=>i.id===r.ref_id);
const newRef = (cid,ref_id=0) => ({character_id:cid,ref_id,strength:1});
const refsOf = p => p?.character_refs?.length ? p.character_refs : (p?.character_id ?
  [{...newRef(p.character_id),strength:p.character_strength ?? 1}] : []);
const manyPeople = refs => countPeople(refs)>1;
const roleKey = refs => refs.map(r=>r.character_id+'.'+r.ref_id).join('/') || null;
const selectionKey = id => roleKey(selections[id]);
function runCharacter(run) {
  if (run?.character_deleted) return 'deleted/'+run.id;
  const p=run?.params;
  if (p?.character_refs?.length) return roleKey(p.character_refs);
  return p?.character_id ? p.character_id+'.0' : null;
}
const redrawParams = run => run?.character_deleted ? {...run.params,character_id:null,character_refs:[]} : run?.params;
const runName = run => run?.character_name || roleLabel(refsOf(run?.params));

// The full history stays accessible. The gallery, status filters and batch
// selection all use the exact same ordered references, including none (null).
const isResult = run => run.status==='done' && !!run.image;
const results = item => item.runs.filter(isResult);
// Runs arrive newest first. A live job locks the entire style, while results
// and failures belong only to their own ordered combination of references.
function galleryRow(item,key) {
  let active, latest, pinned, regular, first, otherResults=false;
  for (const run of item.runs) {
    if (run.status==='running' || (!active && run.status==='queued')) active=run;
    if (runCharacter(run)!==key) {
      if (isResult(run)) otherResults=true;
      continue;
    }
    latest ??= run;
    if (!isResult(run)) continue;
    first ??= run;
    if (!run.batch) regular ??= run;
    if (run.id===item.cover) pinned=run;
  }
  return {active,latest,first,image:pinned || regular || first,otherResults};
}
function matchesStatus(row,status) {
  if (!status) return true;
  if (status==='done') return !!row.image;
  if (status==='new') return !row.image && !row.active;
  if (status==='busy') return !!row.active;
  return row.latest?.status===status;
}
function galleryBadge({active,latest,image}) {
  if (active) return active.status;
  if (latest?.status==='failed') return 'failed';
  if (image) return 'done';
  return latest?.status==='cancelled' ? 'cancelled' : 'new';
}

function roleLabel(refs) {
  if (!refs.length) return '仅画风';
  const names = [...new Set(refs.map(r=>r.character_id))].map(id=>characterById(id)?.name||'已删除');
  return names.join(' + ')+(names.length===1 && refs.length>1?' · '+refs.length+' 图':'');
}
function characterValues(id) {
  const refs = selections[id];
  if (!refs.length) return {};
  if (refs.length===1 && !refs[0].ref_id)
    return {character_id:refs[0].character_id,character_strength:refs[0].strength};
  return {character_refs:refs.map(r=>({...r}))};
}
function characterFields() {
  return `<div class="characterField">
    <div class="row">
      <button type="button" class="characterPick"></button>
      <button type="button" class="textBtn multiPick">多人</button>
      <button type="button" class="iconBtn clearCharacter" title="清除角色，切换为仅画风" aria-label="清除角色" hidden>${icon('close')}</button>
    </div>
    <div class="characterOptions" hidden></div>
    <div class="multiHelp" hidden><span></span>
      <button type="button" class="textBtn examplePrompt" title="替换本次正负提示词，可撤销">套用多人示例</button>
    </div>
  </div>`;
}
function initCharacterFields(id) {
  const form = $(id);
  form.querySelector('.characterPick').onclick = ()=>openCharacters();
  form.querySelector('.multiPick').onclick = ()=>openCharacters(true);
  form.querySelector('.clearCharacter').onclick = ()=>applyCharacter(id,[]);
  const options = form.querySelector('.characterOptions');
  options.oninput = e=>{
    const row = e.target.closest('[data-index]');
    if (!row) return;
    const range=row.querySelector('input[type=range]'), number=row.querySelector('input[type=number]');
    if (e.target===range) number.value=range.value;
    else range.value=number.value;
    selections[id][+row.dataset.index].strength=+number.value;
  };
  options.onclick = e=>{
    const button=e.target.closest('button');
    if (!button) return;
    const ref=selections[id][+button.closest('[data-index]').dataset.index];
    showImage(refImage(ref).ref,button.title);
  };
  form.querySelector('.examplePrompt').onclick = ()=>{
    const f=form.elements, count=selections[id].length;
    if (form.originalPrompt) {
      [f.positive.value,f.negative.value]=form.originalPrompt;
      form.originalPrompt=null;
    } else {
      form.originalPrompt=[f.positive.value,f.negative.value];
      const sample=state.prompt_examples[count];
      f.positive.value=sample.positive;
      f.negative.value=sample.negative;
    }
    f.positive.setCustomValidity('');
    updatePromptHint(id);
  };
  for (const input of form.querySelectorAll('textarea')) input.addEventListener('input',()=>{
    form.originalPrompt=null;
    updatePromptHint(id);
  });
  setCharacter(id,[]);
}
function updatePromptHint(id) {
  paintPromptBar(id);
  const form=$(id), f=form.elements, refs=selections[id], hint=form.querySelector('.multiHelp');
  hint.hidden=!manyPeople(refs);
  if (hint.hidden) return;
  const conflict=/\b(solo|single (?:person|woman|man|girl|boy|character)|1girl|1boy|one person)\b|单人|一个人/i.test(f.positive.value) ||
    /multiple people|extra person|2girls|two people|多人/i.test(f.negative.value);
  hint.querySelector('span').textContent=conflict ? '提示词可能限制为单人，请检查正向和负向内容。' :
    '已选 '+refs.length+' 人，建议写明人数、位置与互动。';
  hint.classList.toggle('conflict',conflict);
  const example=hint.querySelector('button');
  example.hidden=!state?.prompt_examples || (!form.originalPrompt && samePrompt(promptText(f),state.prompt_examples[refs.length]));
  example.textContent=form.originalPrompt?'撤销示例':'套用多人示例';
}
function setCharacter(id,refs) {
  selections[id]=refs.map(r=>({...r}));
  $(id).originalPrompt=null;
  paintCharacter(id);
}
function paintCharacter(id) {
  const form = $(id);
  if (selections[id].some(r=>!refImage(r))) selections[id]=[];
  switchPromptMode(id);
  const refs=selections[id], label=roleLabel(refs), multi=manyPeople(refs);
  const pick=form.querySelector('.characterPick');
  pick.innerHTML=refs.length ? '<img alt="" src="'+escapeHTML(refImage(refs[0]).thumb)+'"><strong>'+
    escapeHTML(label)+'</strong><small>调整</small>' : icon('person')+'<span>选择角色参考</span><small>可选</small>';
  pick.title=refs.length?label+' · 调整角色参考':'选择角色参考';
  pick.setAttribute('aria-label',pick.title);
  form.querySelector('.multiPick').hidden=multi;
  const options=form.querySelector('.characterOptions');
  options.hidden=form.querySelector('.clearCharacter').hidden=!refs.length;
  form.classList.toggle('withCharacter',!!refs.length);
  options.innerHTML=refs.map((r,i)=>{
    const img=refImage(r), person=characterById(r.character_id);
    const text=refs.length===1?'角色强度':(multi?person.name:'图 '+(person.images.indexOf(img)+1));
    const label=refs.length===1?'角色强度数值':text+' 强度数值';
    const minimum=multi?0.01:0;
    const title=escapeHTML(person.name+' · '+img.source_name);
    const key=id+'CharRange'+i;
    return `<div class="row" data-index="${i}">
      <button type="button" class="refPreview" title="${title}" aria-label="放大角色参考图 ${i+1}"><img src="${escapeHTML(img.thumb)}" alt=""></button>
      <label for="${key}" title="${title}">${escapeHTML(text)}</label>
      <input type="range" id="${key}" min="${minimum}" max="2" step="0.01" value="${r.strength}">
      <input type="number" aria-label="${escapeHTML(label)}" min="${minimum}" max="2" step="any" value="${r.strength}" required>
    </div>`;
  }).join('');
  updatePromptHint(id);
}
function applyCharacter(id,refs) {
  setCharacter(id,refs);
  if (id==='defaults') render();
  else updateAction();
}

function bindReferenceViewer(run) {
  const link=$('compareCharacter');
  const refs=run?.character_deleted?[]:refsOf(run?.params);
  link.hidden=!refs.length;
  if (!refs.length) return;
  link.querySelector('img').src=refImage(refs[0]).thumb;
  link.querySelector('span').textContent='角色原图'+(refs.length>1?' × '+refs.length:'');
  link.title='查看角色原图 · '+runName(run);
  link.onclick=()=>{
    const slides=refs.map(r=>({url:refImage(r).ref,label:characterById(r.character_id).name+' · 强度 '+r.strength}));
    showImage(slides[0].url,slides[0].label,slides);
  };
}
