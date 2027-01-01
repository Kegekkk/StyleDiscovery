'use strict';

// The picker targets either the main batch form or one reroll, never both.
let pickerTarget = 'defaults', profileId = null, showArchived = false, styleScroll = 0;
const onCharacters = () => !$('characters').hidden;
let draft = [], groupMode = false, portraitId = 0;
const styleSlots = ()=>pickerTarget==='redraw' && !$('blendEditor').hidden ? $('layers').children.length+1 : 1;
const capacity = ()=>Math.min(8-styleSlots(),groupMode&&!moss?2:7);

function startCast(multiple=false) {
  draft=selections[pickerTarget].map(r=>({...r}));
  groupMode=manyPeople(draft);
  if (multiple && !groupMode) {
    draft=draft.slice(0,1);
    groupMode=true;
  }
}
function openCharacters(multiple=false) {
  if (!state) return toast('请等待画风库连接',true);
  history.pushState({fromStyles:true},'', '#characters');
  switchPage();
  if (multiple) {startCast(true);renderCharacters();}
}
function setMode(multi) {
  if (groupMode===multi) return;
  groupMode=multi;
  draft=draft.slice(0,1);
  renderCharacters();
}
function useCast(refs) {
  if ($('profile').open) $('profile').close();
  applyCharacter(pickerTarget,refs);
  returnToStyles();
  toast(refs.length?'当前参考 · '+roleLabel(refs):'已切换为仅画风');
}
function pickRole(c, imageId=null) {
  const current=draft.findIndex(r=>r.character_id===c.id);
  if (groupMode && current<0 && draft.length>=capacity())
    return toast('当前最多选 '+capacity()+' 人，请先移除角色或减少画风图',true);
  if ($('profile').open) $('profile').close();
  if (groupMode) {
    if (current<0) draft.push(newRef(c.id,imageId??0));
    else if (imageId!==null) draft[current].ref_id=imageId;
    else draft.splice(current,1);
  } else {
    if (c.images.length===1) return useCast([current<0?newRef(c.id):draft[current]]);
    if (current<0) draft=[newRef(c.id,imageId??0)];
    else if (imageId!==null && !draft.some(r=>r.ref_id===imageId)) {
      if (capacity()===1) draft=[newRef(c.id,imageId)];
      else if (draft.length<capacity()) draft.push(newRef(c.id,imageId));
      else toast('已达到本次参考图上限，请先取消一张',true);
    }
  }
  renderCharacters();
  $('casting').scrollIntoView({block:'nearest'});
}

function paintCast() {
  draft=draft.filter(r=>refImage(r));
  $('modeOne').setAttribute('aria-pressed',!groupMode);
  $('modeMany').setAttribute('aria-pressed',groupMode);
  $('castLimit').textContent=workspaceName+' · 画风 '+styleSlots()+' 张 · '+(groupMode?'每人 1 图，最多 '+capacity()+' 人':'同一角色最多 '+capacity()+' 图');
  $('noCharacter').hidden=!selections[pickerTarget].length && !draft.length;
  const people=[...new Set(draft.map(r=>r.character_id))].map(characterById);
  const duplicate=new Set(draft.map(r=>refImage(r).ref)).size!==draft.length;
  const overflow=draft.length>capacity() || (groupMode && capacity()<2);
  const ok=!duplicate && !overflow && (groupMode?people.length>1:!!draft.length);
  $('useCast').disabled=!ok;
  $('useCast').textContent=ok?'应用 '+draft.length+(groupMode?' 人':' 张参考图'):'应用选择';
  $('castHint').classList.toggle('error',overflow||duplicate);
  $('castHint').textContent=overflow?'角色图和画风图合计最多 8 张，请减少图片数量。':
    duplicate?'请为不同角色选用不同的图片。':
    groupMode?'按加入顺序排列，每位角色选一张图。用提示词描述人数和站位，顺序不保证左右位置。':
    people.length?'点击缩略图选用或取消，按勾选顺序输入。可在生成设置里分别调整强度。':'选用一位角色。需要多张参考图时，点击角色卡片添加图片。';
  $('castList').innerHTML=people.map((c,i)=>{
    const images=c.images.map((image,n)=>{
      const index=draft.findIndex(r=>r.character_id===c.id && r.ref_id===image.id);
      return `<button class="castImage" data-image="${image.id}" title="${escapeHTML(image.source_name)}"
        aria-pressed="${index>=0}" aria-label="${escapeHTML(c.name)} 参考图 ${n+1}">
        <img alt="" src="${escapeHTML(image.thumb)}">${index>=0?'<b>'+(index+1)+'</b>':''}</button>`;
    }).join('');
    return `<div class="castPerson" data-person="${c.id}">
      <div class="castIdentity"><strong>${escapeHTML(c.name)}</strong><small>${groupMode?'角色 '+(i+1):'已选 '+draft.length+' / '+c.images.length+' 图'}</small></div>
      <div class="castImages">${images}</div>
      <button class="textBtn" data-profile>管理图片</button>
      ${groupMode&&i?'<button class="textBtn" data-up>前移</button>':''}
      <button class="iconBtn" data-remove aria-label="移除 ${escapeHTML(c.name)}" title="移出当前选择">${icon('close')}</button>
    </div>`;
  }).join('');
}
function editCast(event) {
  const button=event.target.closest('button'), row=button?.closest('[data-person]');
  if (!row) return;
  const cid=+row.dataset.person;
  const at=draft.findIndex(r=>r.character_id===cid);
  if (button.hasAttribute('data-profile')) return showProfile(characterById(cid));
  if (button.hasAttribute('data-up') && at>0) {
    [draft[at-1],draft[at]]=[draft[at],draft[at-1]];
  } else if (button.hasAttribute('data-remove')) {
    draft=draft.filter(r=>r.character_id!==cid);
  } else if (button.hasAttribute('data-image')) {
    const ref=+button.dataset.image;
    const index=draft.findIndex(r=>r.character_id===cid && r.ref_id===ref);
    if (groupMode || capacity()===1 && draft.length===1) draft[at].ref_id=ref;
    else if (index<0) {
      if (draft.length>=capacity()) return toast('已达到本次参考图上限，请先取消一张',true);
      draft.push(newRef(cid,ref));
    } else if (draft.length===1) return toast('需至少保留一张图，或点击「仅用画风」');
    else draft.splice(index,1);
  }
  renderCharacters();
}
function returnToStyles() {
  if (history.state?.fromStyles) history.back();
  else {
    history.replaceState(null,'',location.pathname+location.search);
    switchPage();
  }
}
function switchPage() {
  const show = location.hash==='#characters';
  if (show===onCharacters()) return;
  if (show) {
    styleScroll = window.scrollY;
    pickerTarget = $('detail').open ? 'redraw' : 'defaults';
    startCast();
  }
  for (const dialog of $$('dialog[open]')) dialog.close();
  $('characters').hidden = !show;
  $('stylesPage').hidden = show;
  for (const link of $$('#workspaces a')) link.hash = show?'characters':'';
  document.title = pageTitle(show?'角色库':'画风选片台');
  window.scrollTo(0,show?0:styleScroll);
  if (!show) {
    if (pickerTarget==='redraw' && openItem()) {
      $('detail').showModal();
      showDetail(false);
    }
    return;
  }
  $('characterSearch').value = '';
  showArchived = false;
  if (state) renderCharacters();
}
function renderCharacters() {
  if (!state) return;
  const archived = showArchived;
  for (const b of $$('#characterTabs button')) {
    const flag = b.dataset.archived==='true';
    b.setAttribute('aria-pressed',flag===archived);
    b.querySelector('b').textContent = state.characters.filter(c=>c.archived===flag).length;
  }
  const text = $('characterSearch').value.trim().toLowerCase();
  paintCast();
  const matches = (state.characters||[]).filter(c=>!!c.archived===archived && c.name.toLowerCase().includes(text));
  $('returnStyles').querySelector('span').textContent = pickerTarget==='redraw'?'返回重抽':'画风库';
  $('charGuide').textContent = archived ? '已归档角色仍可用于历史重抽。删除后仅保留生成记录。'
    : (pickerTarget==='redraw'?'应用到本次重抽':'应用到批量生成')+' · 返回可放弃未应用的选择';
  const list = $('characterList');
  list.innerHTML = matches.map(c=>{
    const name = escapeHTML(c.name);
    const active = draft.some(r=>r.character_id===c.id);
    return `<div class="characterCard${active?' current':''}" data-id="${c.id}">
      <button class="charPreview" aria-label="查看与编辑 ${name}" title="查看原图、重命名或归档">
        <img loading="lazy" src="${escapeHTML(c.thumb)}" alt="">
        <span>${icon('edit')}</span><small>${c.images.length} 图</small>
      </button>
      <div class="row"><button class="charName" title="${name}">${name}</button>${pixivLink(c)}</div>
      <div class="row"><button data-action="${archived?'restore':'use'}" class="${active&&!archived?'tint':''}">${archived?'恢复':groupMode?(active?'移出组合':'加入组合'):c.images.length>1?'选择参考图':'选用'}</button>
        ${archived?'<button class="danger" data-action="delete">删除</button>':''}</div>
    </div>`;
  }).join('') || `<div class="charEmpty">${icon('person')}
    <h2>${text?'没有匹配的角色':archived?'暂无归档角色':'拖入单人参考图'}</h2>
    <small>${text?'试试其他名称':archived?'不常用的角色可在详情中归档':'选择清晰的单人图片，可一次导入多张。'}</small>
    ${archived||text?'':'<button data-action="import" class="tint">选择角色图片</button>'}
  </div>`;
}
function showProfile(c) {
  profileId=c.id;
  portraitId=draft.find(r=>r.character_id===c.id)?.ref_id||0;
  $('characterName').value=c.name;
  $('characterName').setCustomValidity('');
  renderPortraits();
  $('profile').showModal();
}
function renderPortraits() {
  const c=characterById(profileId);
  const image=c.images.find(i=>i.id===portraitId)||c.images[0];
  portraitId=image.id;
  $('profileSource').innerHTML=pixivLink(portraitId?image:c);
  $('portrait').src=image.ref;
  $('characterFull').onclick=()=>showImage(image.ref,'角色原图 · '+c.name);
  $('portraitCount').textContent='参考图 · '+c.images.length+' 张';
  $('portraitStrip').innerHTML=c.images.map((img,n)=>`<button class="castImage" data-image="${img.id}"
    aria-pressed="${img.id===portraitId}" title="${escapeHTML(img.source_name)}" aria-label="查看第 ${n+1} 张参考图">
    <img src="${escapeHTML(img.thumb)}" alt="">${n?'':'<b>主</b>'}</button>`).join('');
  $('removePortrait').hidden=c.archived || !portraitId;
  $('attachPortrait').hidden=c.archived;
  $('deleteCharacter').hidden=!c.archived;
  $('archiveCharacter').textContent=c.archived?'恢复角色':'归档角色';
  $('selectCharacter').hidden=c.archived;
  const active=draft.some(r=>r.character_id===c.id);
  $('selectCharacter').textContent=groupMode?(active?'使用这张图':'用此图加入组合'):c.images.length>1?'选择参考图':'使用此角色';
}
async function addPortraits(list) {
  const files=[...list], id=profileId;
  if (!files.length) return;
  $('attachPortrait').disabled=true;
  let count=0, dup=0, errors=[];
  try {
    for (let i=0;i<files.length;i+=20) {
      const data=new FormData();
      for (const f of files.slice(i,i+20)) {
        if (f.size>32*1024*1024) errors.push(f.name+' 超过 32 MB');
        else data.append('files',f);
      }
      if (!data.has('files')) continue;
      const report=await api('characters/'+id+'/images',data);
      count+=report.added.length;
      dup+=report.duplicates.length;
      errors.push(...report.errors);
      if (profileId===id && report.added.length) portraitId=report.added.at(-1);
    }
  } catch (err) {errors.push(err.message);}
  finally {
    await refresh();
    $('attachPortrait').disabled=false;
    toast('新增 '+count+' 张参考图'+(dup?' · 重复 '+dup+' 张':'')+(errors.length?' · '+errors[0]:''),!!errors.length);
  }
}
async function archiveCharacter(id, archived) {
  if (await post('characters/update',{id,archived})) {
    if ($('profile').open && profileId===id) $('profile').close();
    toast(archived?'已归档，已有生成记录和选择保留':'角色已恢复');
  }
}
function initCharacters() {
  window.addEventListener('hashchange',switchPage);
  $('returnStyles').onclick = returnToStyles;
  switchPage();
  $('charactersBtn').onclick = ()=>openCharacters();
  $('modeOne').onclick = ()=>setMode(false);
  $('modeMany').onclick = ()=>setMode(true);
  $('noCharacter').onclick = () => useCast([]);
  $('useCast').onclick = ()=>useCast(draft);
  $('castList').onclick=editCast;
  $('portraitStrip').onclick=e=>{
    const b=e.target.closest('[data-image]');
    if (b) {portraitId=+b.dataset.image;renderPortraits();}
  };
  $('portraitFiles').onchange=e=>{addPortraits(e.target.files);e.target.value='';};
  $('removePortrait').onclick=()=>askDelete('character',[profileId],portraitId);
  $('characterSearch').oninput = renderCharacters;
  $('characterTabs').onclick = e=>{
    const button = e.target.closest('button');
    if (!button) return;
    showArchived = button.dataset.archived==='true';
    renderCharacters();
  };
  $('characterFiles').onchange = e => {importFiles(e.target.files,true);e.target.value='';};
  $('characterList').onclick = e => {
    if (e.target.closest('a')) return;
    const action = e.target.closest('button')?.dataset.action;
    if (action==='import') return $('characterFiles').click();
    const c = characterById(+e.target.closest('[data-id]')?.dataset.id);
    if (!c) return;
    if (action==='restore') archiveCharacter(c.id,false);
    else if (action==='delete') askDelete('character',[c.id]);
    else if (action==='use') pickRole(c);
    else showProfile(c);
  };
  $('characterName').oninput = e => e.target.setCustomValidity('');
  $('renameCharacter').onsubmit = async e => {
    e.preventDefault();
    const input = $('characterName'), name = input.value.trim();
    if (!name) {
      input.setCustomValidity('请输入角色名称');
      return input.reportValidity();
    }
    if (await post('characters/update',{id:profileId,name})) toast('角色名称已保存');
  };
  $('archiveCharacter').onclick = () => archiveCharacter(profileId,!characterById(profileId).archived);
  $('selectCharacter').onclick = () => pickRole(characterById(profileId),portraitId);
  $('deleteCharacter').onclick = () => askDelete('character',[profileId]);
}
