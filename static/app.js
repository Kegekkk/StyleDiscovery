'use strict';
const $ = id => document.getElementById(id);
const $$ = selector => document.querySelectorAll(selector);
const moss = location.pathname.startsWith('/moss/');
const apiRoot = moss ? '/moss/api/' : '/api/';
const workspaceName = moss ? 'Moss' : 'Anima';
const otherName = moss ? 'Anima' : 'Moss';
const pageTitle = label => 'Style Discovery · '+workspaceName+' '+label+' v1.7.1';
const paths = {
  person:'M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21a8 7 0 0 1 16 0',
  edit:'M4 20l1-5L17 3l4 4-12 12zM14 6l4 4',
  plus:'M12 5v14M5 12h14',
  folder:'M3 19V5h7l2 3h9v11z',
  external:'M6 18 18 6M7 6h11v11',
  link:'M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7',
  queue:'M3 6h18M3 12h10M3 18h9m5-6 5 3.5-5 3.5z',
  keyboard:'M2 5h20v14H2zM5 9h.1m3.4 0h.1m3.4 0h.1m3.4 0h.1m3.4 0h.1M5 12h.1m3.4 0h.1m3.4 0h.1m3.4 0h.1m3.4 0h.1M8 15h8',
  grid:'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
  pending:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2',
  like:'M12 21 4 13C-3 5 7 0 12 7 17 0 27 5 20 13z',
  favorite:'M12 2 15 9l7 1-5.2 5 .9 7-5.7-3.5L6 22l1-7-5-5 7-1z',
  reject:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M6 6l12 12',
  layers:'m2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',
  tune:'M2 7h4m5 0h11M2 17h11m5 0h4M11 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0m7 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0',
  spark:'M10 4Q11 12 19 13 11 14 10 22 9 14 1 13 9 12 10 4zM18 2v6M15 5h6',
  left:'M15 6l-6 6 6 6',right:'M9 6l6 6-6 6',close:'M6 6l12 12M6 18 18 6',
  compare:'M9 4H3v16h6M15 4h6v16h-6M12 2v20',
  dice:'M6 3h12q3 0 3 3v12q0 3-3 3H6q-3 0-3-3V6q0-3 3-3M8 8h.2m7.8 8h.2M12 12h.2M8 16h.2M16 8h.2',
  refresh:'M3 10a9 9 0 0 1 16-4l2 3m0-6v6h-6m6 5a9 9 0 0 1-16 4l-2-3m0 6v-6h6'
};
const icon = name => `<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="${paths[name]}"/></svg>`;
$$('[data-icon]').forEach(el => el.outerHTML = icon(el.dataset.icon));
const escapeHTML = s => String(s ?? '').replace(/[&<>"']/g,c => '&#'+c.charCodeAt(0)+';');
const titles = {all:'全部', pending:'待选', like:'喜欢', favorite:'收藏', blend:'融合', reject:'淘汰'};
const isBlend = item => item.origin?.kind==='blend';
const inTab = (item,key) => key==='blend'?isBlend(item):key==='all'||item.rating===key;
let pendingBlend=null;
const statuses = {new:'未生成',queued:'排队中',running:'生成中',failed:'生成失败',cancelled:'已取消',done:'已生成'};
const selected = new Set();
let ranking = null;
let state = null, tab = 'all', visible = [], sending = false, importing = false, feedbackTimeout;
let current = 0, runId = null, previewCharacter = null, comparing = false, previousRating;
const busy = run => run.status==='queued' || run.status==='running';
const runKind = run => run.params.blend?.length ? '融合 × '+(run.params.blend.length+1) : run.scene;
const openItem = () => state?.items.find(item => item.id === current);
let galleryRows = new Map();
const availableStyles = () => visible.filter(i => !galleryRows.get(i.id).active);
const candidates = () => availableStyles().filter(i => i.rating!=='reject' && !galleryRows.get(i.id).image);
function pixivSource(item) {
  if (isBlend(item)) return null;
  const origin = item.origin;
  // Local downloads may include a ranking number or YYYYMMDD_HHMMSS prefix.
  const filePattern = /^(?:\d{1,4}_|20\d{6}_\d{6}_)?([1-9]\d{3,17})_p\d+(?:_master\d+)?(?:\.(?:png|jpe?g|webp))?$/i;
  const id = origin?.id || (item.source_name||item.name).match(filePattern)?.[1];
  if (!/^[1-9]\d{0,17}$/.test(id)) return null;
  return {url:'https://www.pixiv.net/artworks/'+id,
    title:[origin?.id?'Pixiv':'按文件名识别的 Pixiv 作品',id,origin?.date,origin?.title,origin?.artist,...(origin?.tags||[])].filter(Boolean).join(' · ')};
}
function pixivLink(item) {
  const source = pixivSource(item);
  return source ? `<a class="pixivLink" target="_blank" rel="noopener noreferrer" href="${source.url}" title="${escapeHTML(source.title)}">Pixiv${icon("external")}</a>` : '';
}
const topDialog = () => [...$$('dialog[open]')].at(-1);
function toast(message, error = false) {
  clearTimeout(feedbackTimeout);
  const node = $('feedback');
  (topDialog() || document.body).append(node);
  node.textContent = message;
  node.classList.toggle('error', error);
  node.hidden = false;
  feedbackTimeout = setTimeout(() => node.hidden = true,error ? 6000 : 3000);
}
async function api(path, data) {
  const options = {cache:'no-store'};
  if (data) {
    options.method = 'POST';
    if (data instanceof FormData) options.body = data;
    else {
      options.headers = {'Content-Type':'application/json'};
      options.body = JSON.stringify(data);
    }
  }
  let response;
  try { response = await fetch((path.startsWith('connection')?'/api/':apiRoot)+path,options); }
  catch { throw Error('无法连接选片台，请检查本地服务。'); }
  const json = await response.json().catch(()=>({}));
  if (!response.ok) throw Error(typeof json.detail==='string' ? json.detail : '请求失败 ('+response.status+')');
  return json;
}
let request = 0, offline = false, lastItems, lastCharacters;
async function refresh() {
  const token = ++request;
  try {
    const data = await api('state');
    if (token !== request) return;
    const first = !state, oldPrompts = state?.prompt_defaults;
    offline = false;
    state = data;
    if (first) {
      loadForm('defaults',data.defaults);
      if (onCharacters()) startCast();
    } else syncSavedPrompts(oldPrompts);
    const characterKey = JSON.stringify(data.characters);
    const changedCharacters = lastCharacters!==characterKey;
    if (changedCharacters) {
      lastCharacters=characterKey;
      paintCharacter('defaults');
      paintCharacter('redraw');
      if (onCharacters()) renderCharacters();
      if ($('profile').open && !characterById(profileId)) $('profile').close();
      if ($('profile').open) renderPortraits();
    }
    const con = $('connection');
    con.href = data.comfy_url;
    con.title = data.device || '打开 ComfyUI';
    con.classList.toggle('online', data.online);
    con.querySelector('b').textContent = data.online ? '已连接' : '离线';
    paintWorkflow(data);
    const key = JSON.stringify(data.items);
    if (lastItems !== key || changedCharacters) {
      lastItems = key;
      render();
      const retained = new Set(data.items.map(i=>i.id));
      sequence = sequence.filter(id=>retained.has(id));
      if (pendingBlend) followBlend();
      if ($('detail').open) {
        if (openItem()) showDetail(false);
        else $('detail').close();
      }
    }
    updateQueue();
    updateAction();
    window.dispatchEvent(new Event('style:state'));
  } catch(error) {
    if (token !== request) return;
    $('connection').classList.remove('online');
    $('connection').querySelector('b').textContent = '服务断开';
    if (!offline) toast(error.message,true);
    offline = true;
    updateAction();
  }
}
async function post(path,data) {
  try {
    const response = await api(path,data);
    await refresh();
    return response;
  } catch (error) { toast(error.message,true); }
}
function initForm(id) {
  const form = $(id);
  form.innerHTML = `
    ${characterFields(id)}
    <div>
      <div class="row promptBar">
        <label for="${id}Positive">正向提示词</label>
        <small class="promptMode"></small><span class="spacer"></span>
        <button type="button" class="textBtn loadPrompt" title="只载入当前人数的正负提示词">载入默认词</button>
        <button type="button" class="textBtn editPrompt" aria-haspopup="dialog" title="分别编辑各人数的默认提示词">默认提示词${icon('edit')}</button>
      </div>
      <textarea id="${id}Positive" name="positive" maxlength="20000" rows="5" required placeholder="描述动作、场景与构图" spellcheck="false"></textarea>
    </div>
    <label>负向提示词<textarea name="negative" maxlength="20000" rows="3" placeholder="排除不希望出现的内容" spellcheck="false"></textarea></label>
    <div class="field"><label for="${id}Seed">种子</label>
      <div class="row"><input id="${id}Seed" name="seed" type="number" required min="0" max="9007199254740991" step="1">
      <button type="button" class="dice" title="随机生成一个固定种子" aria-label="随机种子">${icon('dice')}</button></div>
    </div>
    <div class="field"><div class="row"><label for="${id}Range">画风强度</label><span class="spacer"></span>
      <input aria-label="画风强度数值" name="strength" type="number" min="0" max="2" step="any" required></div>
      <input type="range" id="${id}Range" name="slider" min="0" max="2" step="0.01">
      <div class="row scale"><span>0</span><span>1</span><span>2</span></div>
    </div>`;
  const f = form.elements;
  initPromptBar(id);
  initCharacterFields(id);
  form.onsubmit = e => e.preventDefault();
  form.querySelector('.dice').onclick = () => f.seed.value = crypto.getRandomValues(new Uint32Array(1))[0];
  f.slider.oninput = () => f.strength.value = (+f.slider.value).toFixed(2);
  f.strength.oninput = () => f.slider.value = f.strength.value;
  f.positive.oninput = () => f.positive.setCustomValidity('');
}
function loadForm(id,params) {
  if (id==='redraw') setRedrawWorkflow(params.workflow_settings || state?.workflow_settings);
  $(id).promptCount = null;
  $(id).promptDrafts = {};
  const f = $(id).elements;
  for (const field of ['positive','negative','seed','strength']) f[field].value = params[field];
  f.positive.setCustomValidity('');
  f.slider.value = params.strength;
  setCharacter(id,refsOf(params));
}
function formValues(id) {
  const f = $(id).elements;
  return {positive:f.positive.value,negative:f.negative.value,seed:+f.seed.value,strength:+f.strength.value,
    workflow_settings:id==='redraw'?redrawWorkflow:state?.workflow_settings,...characterValues(id)};
}
function readForm(id) {
  const form = $(id), f = form.elements;
  f.positive.setCustomValidity(f.positive.value.trim() ? '' : '请填写正向提示词');
  if (!form.reportValidity()) return null;
  return formValues(id);
}
initForm('defaults');
initForm('redraw');
initCharacters();
$('save').onclick = async () => {
  const params = readForm('defaults');
  if (params && await post('defaults',params)) toast('已保存默认参数和'+promptLabel(countPeople(refsOf(params)))+'提示词');
};
$('reset').onclick = () => { if (state) {loadForm('defaults',state.defaults);render();} };
$('reuse').title = '载入所有默认参数，包括已保存的角色组合';
$('reuse').onclick = () => {
  if (state) {loadForm('redraw',state.defaults);updateAction();}
};
function updateAction() {
  const count = selected.size, remaining = count ? 0 : candidates().length;
  const role = roleLabel(selections.defaults);
  $('scope').textContent = count ? '已勾选 '+count+' 张画风' : '请先勾选画风';
  $('batchNote').textContent = role+' · '+(count>500?'单次最多 500 张':count?'仅生成已勾选的画风':
    remaining?'当前筛选可补 '+remaining+' 张':'未勾选时不会生成');
  $('pickNew').hidden = !remaining;
  if (count && count<=500 && $('batchMode').value==='recommended') {
    const n=state.items.filter(i=>selected.has(i.id)&&i.recommendation).length;
    $('batchNote').textContent=role+' · 推荐 '+n+' 张，其余 '+(count-n)+' 张用统一设置';
  }
  let taskCount=count;
  if (count && count<=500 && $('batchMode').value==='history') {
    taskCount=[...selected].filter(id=>galleryRows.get(id)?.image).length;
    $('batchNote').textContent='沿用 '+taskCount+' 张成图参数，使用当前种子，跳过 '+(count-taskCount)+' 张';
  }
  $('pickNew').textContent = remaining>500?'勾选前 500 张':'勾选未生成';
  $('generate').disabled = !count || count>500 || sending || importing || offline;
  $('batchReroll').disabled = $('generate').disabled;
  if (!taskCount) $('generate').disabled=true;
  $('generate').querySelector('span').textContent = count ? '批量生成 · '+taskCount+' 张' : '批量生成';
  const blending = !$('blendEditor').hidden;
  const styles = $('layers').children.length+1, refs = selections.redraw.length;
  const excess = blending && styles+refs>8;
  if (blending) {
    $('blendCount').textContent='画风 '+styles+' 张 + 角色 '+refs+' 张 · '+(styles+refs)+'/8'+
      (excess?'，请减少 '+(styles+refs-8)+' 张参考图':'');
    $('blendCount').classList.toggle('error',excess);
  }
  $('reroll').disabled = sending || offline || excess || !!openItem()?.runs.some(busy);
  $('detailReroll').hidden = blending;
  $('detailReroll').disabled = $('reroll').disabled;
  $('clear').hidden = !selected.size;
  $('deleteStyles').hidden = tab!=='reject' || !selected.size;
  $('copyStyles').hidden = !selected.size;
  $('blend').hidden = selected.size<2;
  $('blend').disabled = selected.size>7;
  $('blend').title = '按勾选顺序融合 2 到 7 张画风，成功后保存为独立画风';
  const ids = availableStyles();
  const total = ids.filter(i => selected.has(i.id)).length;
  $('selectAll').checked = total>0 && total===ids.length;
  $('selectAll').indeterminate = total>0 && total<ids.length;
  $('selectAll').disabled = !ids.length;
}
async function generate(redraw) {
  if (sending) return;
  const params = readForm(redraw?'redraw':'defaults');
  const mode = redraw?'common':$('batchMode').value;
  const targets=mode==='history'?[...selected].map(id=>({id,run:galleryRows.get(id)?.image?.id})).filter(t=>t.run):[];
  if (mode==='history'&&!targets.length) return toast('所选画风没有当前组合的成图',true);
  const ids = redraw ? [current] : mode==='history'?targets.map(t=>t.id):[...selected];
  const sourceRun = runId;
  if (!params || !ids.length || ids.length>500) return;
  if (!redraw && ids.length>=10) {
    const modal = $('batchConfirm');
    const role = roleLabel(refsOf(params));
    const repeat = ids.filter(id=>galleryRows.get(id)?.image).length;
    const rejected = visible.filter(i=>selected.has(i.id)&&i.rating==='reject').length;
    $('batchTitle').textContent = '确认生成 '+ids.length+' 张图片？';
    $('batchText').textContent = workspaceName+' · '+role+'。将为已勾选的 '+ids.length+' 张画风各提交 1 个任务。'+
      (repeat?'其中 '+repeat+' 张已有对应结果。':'')+(rejected?'包含 '+rejected+' 张已淘汰画风。':'');
    $('confirmBatch').textContent = '确认提交 '+ids.length+' 张';
    $('confirmBatch').onclick = ()=>modal.close('submit');
    modal.returnValue = '';
    modal.showModal();
    await new Promise(resolve=>modal.addEventListener('close',resolve,{once:true}));
    if (modal.returnValue!=='submit') return;
    if (sending || offline || (mode!=='history'&&ids.length!==selected.size) || ids.some(id=>!selected.has(id)) ||
        targets.some(t=>galleryRows.get(t.id)?.image?.id!==t.run) ||
        roleKey(refsOf(params))!==selectionKey('defaults')) return toast('选择或连接已变化，请重新检查后提交',true);
  }
  sending = true;
  updateAction();
  try {
    const layers = redraw && !$('blendEditor').hidden ? readLayers() : [];
    if (layers===null) return;
    if (refsOf(params).length+layers.length+1>8)
      return toast('角色图与画风图合计最多 8 张，请减少参考图后再生成',true);
    const response = layers.length ? await post('blend',{id:current,params,layers,name:$('blendName').value.trim()})
      : mode==='history'?await post('reroll',{targets,count:1,start_seed:params.seed})
      : await post('generate',{ids,params,recommended:mode==='recommended'});
    if (!response) return;
    if (layers.length) {
      pendingBlend={rid:response.queued[0],source:ids[0]};
      selected.clear();
      syncSelection();
      if (!followBlend()) toast('融合已排队，成功后自动保存到「融合」'+(state.paused?' · 当前已暂停':!state.online?' · 等待 ComfyUI 上线':''));
      return;
    }
    if (!redraw) {
      for (const id of ids) selected.delete(id);
      syncSelection();
    } else if (current===ids[0] && runId===sourceRun && $('detail').open) {
      runId=null;
      previewCharacter=roleKey(refsOf(params));
      showDetail(false);
    }
    toast('已加入队列 '+response.queued.length+' 个任务'+(state.paused?' · 当前已暂停':!state.online?' · 等待 ComfyUI 上线':''));
  } finally { sending = false; updateAction(); }
}
$('generate').onclick = () => generate(false);
$('batchMode').onchange = updateAction;
$('pickNew').onclick = () => {
  if (selected.size) return;
  for (const item of candidates().slice(0,500)) selected.add(item.id);
  syncSelection();
};
$('reroll').onclick = () => generate(true);
$('jump').onclick = () => $('panel').scrollIntoView({behavior:'smooth'});
$('back').onclick = () => window.scrollTo({top:0,behavior:'smooth'});
function syncSelection() {
  for (const card of $('cards').children) {
    const checked=selected.has(+card.dataset.id);
    card.classList.toggle('selected',checked);
    const input=card.querySelector('input');
    if (input && input.checked!==checked) input.checked=checked;
  }
  updateAction();
}
function render() {
  const list = state.items, status = $('status').value;
  const tabs = Object.entries(titles).map(([key,title]) =>
    `<button data-tab="${key}" aria-pressed="${tab===key}">${key==='all'?'':icon(key==='blend'?'layers':key)}${title}<b>${list.filter(i=>inTab(i,key)).length}</b></button>`
  ).join('');
  if ($('tabs').innerHTML !== tabs) $('tabs').innerHTML = tabs;
  const scope = list.filter(i=>inTab(i,tab) && (!ranking || ranking.positions.has(i.id)));
  const activeRole = selectionKey('defaults');
  galleryRows = new Map();
  let completed = 0;
  visible = scope.filter(item=>{
    const row=galleryRow(item,activeRole);
    galleryRows.set(item.id,row);
    if (row.image) completed++;
    return matchesStatus(row,status);
  });
  const onlyDone = $('onlyDone');
  onlyDone.setAttribute('aria-pressed',status==='done');
  onlyDone.disabled = !completed && status!=='done';
  onlyDone.textContent=roleLabel(selections.defaults)+' · 已出图 '+completed+'/'+scope.length+
    (status==='done'?' · 显示全部':'');
  onlyDone.title=status==='done'?'恢复全部生成状态':'只看当前参考组合的已出图画风';
  if (ranking) visible.sort((a,b)=>ranking.positions.get(a.id)-ranking.positions.get(b.id));
  $('rankingBar').hidden = !ranking;
  $('recommend').setAttribute('aria-pressed',ranking?.type==='prefer');
  $('drop').hidden = !!list.length;
  $('noMatch').hidden = !list.length || !!visible.length;
  $('filters').hidden = $('importBtns').hidden = !list.length;
  $('ratingHint').hidden = !list.length;
  const available = new Set(availableStyles().map(i=>i.id));
  for (const id of selected) if (!available.has(id)) selected.delete(id);
  const cards = $('cards');
  const old = new Map([...cards.children].map(el=>[+el.dataset.id,el]));
  for (let idx=0;idx<visible.length;idx++) {
    const item = visible[idx], id=item.id;
    const row = galleryRows.get(id);
    const {image,otherResults} = row;
    const run = row.active || row.latest;
    const el = old.get(id) || document.createElement('article');
    old.delete(id);
    el.dataset.id = id;
    const key = [activeRole,item.rating,item.cover,run?.id,run?.status,image?.id,otherResults,!!item.recommendation,item.name].join('/');
    if (el.dataset.key!==key) {
      el.dataset.key = key;
      const badge = galleryBadge(row);
      const statusLabel = badge==='new' && otherResults ? (activeRole?'当前组合未生成':'仅画风未生成') :
        badge==='failed' && image ? '上次生成失败' : statuses[badge];
      const title = escapeHTML(item.name);
      el.innerHTML = `
        <button class="preview" title="${title}"><img loading="lazy" src="${escapeHTML(image?.thumb||image?.image||item.card_preview||item.thumb)}" alt="${title}">
        ${!image&&item.card_preview?'<span class="coverTag">分享卡面</span>':''}
        ${image && image.id===item.cover?'<span class="coverTag">封面</span>':''}
        ${image?`<span class="roleBadge">${icon(activeRole?'person':'layers')}${escapeHTML(runName(image))}</span>`:''}
        ${badge==='done'?'':`<span class="badge ${badge}" title="${escapeHTML(run?.error || (otherResults?'详情中可查看其他组合的成图':''))}">${statusLabel}</span>`}</button>
        ${available.has(id)?'<input type="checkbox" aria-label="选择 '+title+'">':''}
        <div class="row styleTitle">
          ${item.recommendation?'<span class="recipeMark" title="有画风推荐参数">✦</span>':''}
          <button class="name" title="${title}&#10;${escapeHTML(item.source_name)}">${title}</button>
          <button class="iconBtn rename" title="修改画风名称" aria-label="重命名 ${title}">${icon('edit')}</button>
        </div>
        <div class="row caption">
          ${isBlend(item)?'<span class="blendMark" title="独立融合画风">'+icon('layers')+'</span>':''}
          <small>#${id}</small>
          ${pixivLink(item)}
          <span class="spacer"></span>
          ${['reject','like','favorite'].map(r=>rateBtn(r,item.rating)).join('')}
        </div>`;
    }
    if (cards.children[idx]!==el) cards.insertBefore(el,cards.children[idx]||null);
  }
  for (const el of old.values()) el.remove();
  syncSelection();
}
function rateBtn(r,active,detail=false) {
  const label = titles[r], on = r===active;
  const hint = on ? '再次点击，恢复待选' : active==='pending' ? '标记为'+label+'（评价单选）' : '将「'+titles[active]+'」替换为「'+label+'」';
  return `<button class="rate ${r}" data-rate="${r}" aria-pressed="${on}" title="${hint}" aria-label="${label}" aria-description="${hint}">${icon(r)}${detail?'<span>'+label+'</span>':''}</button>`;
}
async function rate(id,r,undo=false) {
  const before = state.items.find(i=>i.id===id)?.rating;
  if (!before) return;
  const rating = before===r&&!undo?'pending':r;
  if (await post('rate',{id,rating})) {
    previousRating = undo?null:{id,r:before};
    toast(undo?'已撤销 · '+titles[rating]:titles[before]+' → '+titles[rating]+'  ·  Z 撤销');
  }
}
$('cards').onclick = e => {
  if (e.target.closest('a')) return;
  const id = +(e.target.closest('article')?.dataset.id);
  if (!id) return;
  if (e.target.matches('input')) {
    e.target.checked ? selected.add(id):selected.delete(id);
    e.target.closest('article').classList.toggle('selected',e.target.checked);
    updateAction();
  } else if (e.target.closest('.rate')) rate(id,e.target.closest('.rate').dataset.rate);
  else if (e.target.closest('.rename')) editStyleName(state.items.find(item=>item.id===id));
  else openDetail(id);
};
function editStyleName(item) {
  const dialog = $('styleNameDialog'), input = $('styleName');
  input.value = item.custom_name || '';
  $('autoName').textContent = item.auto_name;
  $('sourceName').textContent = item.source_name;
  $('resetStyleName').onclick = () => {
    input.value = '';
    input.focus();
  };
  $('renameStyle').onsubmit = async event => {
    event.preventDefault();
    const name = input.value.trim();
    $('saveStyleName').disabled = true;
    try {
      if (await post('styles/rename',{id:item.id,name})) {
        dialog.close();
        toast(name?'画风名称已保存':'已恢复自动名称');
      }
    } finally { $('saveStyleName').disabled = false; }
  };
  dialog.showModal();
  input.select();
}
$('editStyle').onclick = ()=>editStyleName(openItem());
$('selectAll').onchange = e=> {
  selected.clear();
  if (e.target.checked) availableStyles().forEach(i=>selected.add(i.id));
  syncSelection();
};
$('clear').onclick = ()=> { selected.clear(); syncSelection(); };
$('tabs').onclick = e=> {
  const key = e.target.closest('button')?.dataset.tab;
  if (key) { ranking=null; tab=key; render(); }
};
$('resetFilters').onclick = ()=> { ranking=null; tab='all'; $('status').value=''; render(); };
$('status').onchange = render;
$('onlyDone').onclick = () => {
  $('status').value = $('status').value==='done'?'':'done';
  render();
};
$('view').onclick = ()=> $('cards').classList.toggle('compact');
let sequence = [], pendingReroll = null;
function openDetail(id, resultId=null) {
  if (!$('detail').open) {
    sequence = visible.map(i=>i.id);
    if (!sequence.includes(id)) sequence = [id];
    $('detail').showModal();
    comparing = false;
  }
  current = id;
  const item = openItem();
  const requested = resultId && item.runs.find(r=>r.id===resultId && isResult(r));
  const preview = requested || (galleryRows.get(id) ?? galleryRow(item,selectionKey('defaults'))).image;
  previewCharacter = preview ? runCharacter(preview) : selectionKey('defaults');
  runId = preview?.id || null;
  showDetail(true);
}
function navigate(step) {
  const n = sequence.length;
  if (n>1) openDetail(sequence[(sequence.indexOf(current)+step+n)%n]);
}
let historyIds = [], historyCover;
function showHistory(item,run,latest,reset) {
  const history=results(item), strip=$('history').querySelector('.row');
  const notice = latest?.status==='failed' ? '<p class="error">'+escapeHTML(latest.error)+'</p>' :
    latest&&busy(latest)?'<p>'+statuses[latest.status]+'…</p>':'';
  const warning = run?.character_deleted ? '<p>部分角色或参考图已删除，重抽时请重新选用角色或仅用画风。</p>' : '';
  $('historyNotice').innerHTML=notice+warning+(!history.length && !notice?'<p>暂无结果，可直接用此参考图生成。</p>':'');
  strip.hidden=!history.length;
  // Successful runs are immutable and newest first. A new result only adds
  // a prefix, so older buttons keep their order, focus and decoded images.
  const added=history.length-historyIds.length;
  const reuse=added>=0 && historyCover===item.cover && historyIds.every((id,i)=>history[i+added].id===id);
  if (!reuse || added) {
    const left=strip.scrollLeft, width=strip.scrollWidth;
    const html=(reuse?history.slice(0,added):history).map((r,i)=>{
      const title=[runKind(r),runName(r),r.created,'种子 '+r.params.seed].filter(Boolean).join(' · ');
      return `<button data-run="${r.id}" aria-pressed="false" title="${escapeHTML(title)}">
        <img loading="lazy" src="${escapeHTML(r.thumb||r.image)}" alt="第 ${history.length-i} 次">
        <span>${escapeHTML(runKind(r)||runName(r))}</span>${r.id===item.cover?'<b class="coverTag">封面</b>':''}</button>`;
    }).join('');
    if (reuse) strip.insertAdjacentHTML('afterbegin',html);
    else strip.innerHTML=html;
    historyIds=history.map(r=>r.id);
    historyCover=item.cover;
    strip.scrollLeft=reset?0:reuse && left?left+strip.scrollWidth-width:left;
  }
  const active=run ? strip.querySelector('[data-run="'+run.id+'"]') : null;
  const previous=strip.querySelector('[aria-pressed=true]');
  if (previous!==active) {
    previous?.setAttribute('aria-pressed',false);
    active?.setAttribute('aria-pressed',true);
  }
  if (reset && active) {
    strip.scrollLeft=active.offsetLeft-(strip.clientWidth-active.offsetWidth)/2;
  }
}
function showDetail(reset) {
  const item = openItem();
  if (!item) return;
  const row = galleryRow(item,previewCharacter);
  // Opening a different style or explicitly choosing a history entry wins
  // over automatic preview updates for a batch submitted from this detail.
  if (reset || pendingReroll?.item!==item.id) pendingReroll=null;
  const arrived = pendingReroll && item.runs.find(r=>pendingReroll.ids.has(r.id) && isResult(r));
  const newResult=arrived && arrived.id!==runId;
  if (newResult) {
    runId=arrived.id;
    const input=$('redraw').elements.seed;
    if (input.value===pendingReroll.seed && selectionKey('redraw')===previewCharacter) {
      input.value=pendingReroll.seed=String(arrived.params.seed);
    }
  }
  if (pendingReroll && !row.active && item.runs.some(r=>pendingReroll.ids.has(r.id))) pendingReroll=null;
  const run = item.runs.find(r=>r.id===runId && isResult(r)) || row.first;
  const latest = row.active || row.latest;
  $('previous').disabled = $('next').disabled = sequence.length<2;
  $('dName').textContent = item.name;
  $('dName').title = item.name+'\n'+item.source_name;
  const source = pixivSource(item), link = $('origin');
  link.hidden = !source;
  if (source) {
    link.href = source.url;
    const search=item.origin?.mode==='search';
    link.textContent = ['Pixiv ↗',search?'关键词':item.origin?.rank?'#'+item.origin.rank:''].filter(Boolean).join(' · ');
    link.title = search?source.title+' · '+item.origin.keyword:source.title;
  }
  $('workflow').hidden = !run?.workflow;
  $('cover').hidden = !run;
  $('cover').textContent = run && item.cover===run.id?'取消封面':'设为封面';
  $('cover').title = run && item.cover===run.id?'取消后优先显示该组合最新的常规成图':'替换此画风的封面，仅在参考组合匹配时展示';
  $('cover').onclick = async ()=> {
    if (run && await post('cover',{id:item.id,run:item.cover===run.id?null:run.id})) {
      toast(item.cover===run.id?'已恢复按当前角色自动选择封面':'已设为封面 · '+runName(run));
    }
  };
  $('workflow').onclick = ()=>run?.workflow && openExport(run);
  const canCompare=run && run.image!==item.ref;
  $('compare').disabled = !canCompare;
  $('compare').setAttribute('aria-pressed',!!canCompare&&comparing);
  $('detail').classList.toggle('comparing',!!canCompare&&comparing);
  $('compare').querySelector('span').textContent = canCompare&&comparing?'退出对照':'对照原图';
  $('deleteStyle').hidden = item.rating!=='reject';
  bindReferenceViewer(run);
  const picture = (url,label) => `<button class="picture"><span>${label}</span><img src="${escapeHTML(url)}" alt="${label}"></button>`;
  const view = (!run || canCompare&&comparing ? picture(item.ref,'画风参考'):'') +
    (run?picture(run.image,(canCompare?'生成图':'融合原图')+' · '+escapeHTML(runName(run))):'');
  if ($('stage').dataset.view!==view) {
    $('stage').innerHTML = view;
    $('stage').dataset.view=view;
  }
  if ($('rates').dataset.rating!==item.rating) {
    $('rates').dataset.rating=item.rating;
    $('rates').innerHTML = ['reject','like','favorite'].map(r=>rateBtn(r,item.rating,true)).join('');
  }
  showHistory(item,run,latest,reset || newResult);
  paintRecipe(item,run);
  if (reset) {
    const params=redrawParams(run)||formValues('defaults');
    loadForm('redraw',{...params,workflow_settings:run?.workflow_settings || params.workflow_settings});
    editLayers(run && run.id===item.origin?.run ? [] : params.blend||[]);
    $('blendName').value=params.blend_name||'';
  }
  showBlendSources(item,reset);
  $('reroll').querySelector('span').textContent = latest&&busy(latest)?statuses[latest.status]:
    !$('blendEditor').hidden?'融合并新建画风':run && !canCompare?'用此画风生成':run?'重抽':'生成';
  updateAction();
}
$('history').onclick = e=> {
  const id = e.target.closest('button')?.dataset.run;
  if (id) {
    runId=+id;
    previewCharacter=runCharacter(openItem().runs.find(r=>r.id===runId));
    showDetail(true);
  }
};
$('previous').onclick = ()=>navigate(-1);
$('next').onclick = ()=>navigate(1);
$('compare').onclick = ()=> { comparing=!comparing; showDetail(false); };
function showImage(url,label,slides=[]) {
  const img = $('fullView').querySelector('img');
  let index=0;
  const display = step=>{
    if (slides.length) index=(index+step+slides.length)%slides.length;
    const slide=slides[index]||{url,label};
    $('lightboxTitle').textContent = img.alt = (slides.length>1?(index+1)+' / '+slides.length+' · ':'')+slide.label;
    img.src = slide.url;
    $('fullView').classList.remove('actual');
    $('zoom').textContent = '实际大小';
  };
  $('imageBack').hidden=$('imageNext').hidden=slides.length<2;
  $('imageBack').onclick=()=>display(-1);
  $('imageNext').onclick=()=>display(1);
  display(0);
  $('lightbox').showModal();
}
$('stage').onclick = e=>{
  const img = e.target.closest('.picture')?.querySelector('img');
  if (img) showImage(img.src,img.alt);
};
$('zoom').onclick = $('fullView').onclick = ()=>{
  const view = $('fullView');
  const full = view.classList.toggle('actual');
  $('zoom').textContent = full?'适应窗口':'实际大小';
  view.scrollTo((view.scrollWidth-view.clientWidth)/2,(view.scrollHeight-view.clientHeight)/2);
};
$('lightbox').onclose = ()=>$('fullView').querySelector('img').removeAttribute('src');
function askDelete(kind,ids,refId=null) {
  const character = kind==='character';
  const targets = character?state.characters:state.items;
  const group = targets.filter(i=>ids.includes(i.id));
  if (!group.length) return;
  const noun = refId?'参考图':character?'角色':'画风';
  const count = group.reduce((n,i)=>n+(i.runs?.length||0),0);
  const modal = $('confirmDelete'), confirm = $('confirmRemoval');
  $('deleteTitle').textContent = '永久删除'+(group.length===1?'「'+group[0].name+'」':group.length+' 个'+noun)+'？';
  if (refId) $('deleteTitle').textContent='从「'+group[0].name+'」移除这张参考图？';
  $('deleteText').textContent = (refId?
    '两库中使用该图的默认角色组合将清空，历史成图和记录会保留。':character?
    '将从 Anima 和 Moss 的共享角色库中删除参考图，并清空两边对应的默认选择。已有成图和生成记录会保留，重抽时需重新选择角色。':
    '将删除所选画风参考图、成图和 '+count+' 条生成记录。')+'不影响外部源文件及其他条目共用的图片。此操作无法撤销。';
  confirm.onclick = async ()=>{
    confirm.disabled = true;
    try {
      const result = refId?await post('characters/'+ids[0]+'/images/'+refId+'/remove',{}):await post('delete',{kind,ids});
      if (!result) return;
      if (!character && ids.includes(previousRating?.id)) previousRating=null;
      modal.close();
      toast('已删除 '+result.deleted+' 个'+noun+(result.remaining?'，有 '+result.remaining+' 个文件未能清理':''),!!result.remaining);
    } finally { confirm.disabled = false; }
  };
  modal.showModal();
}
$('deleteStyle').onclick = ()=>askDelete('style',[current]);
$('deleteStyles').onclick = ()=>askDelete('style',[...selected]);
$('rates').onclick = e=> {
  const r = e.target.closest('button')?.dataset.rate;
  if (r) rate(current,r);
};
$('helpBtn').onclick = ()=>$('help').showModal();
$('keyList').innerHTML = Object.entries({'← →':'上一张 / 下一张','Space':'原图对照','A':'淘汰','S':'待选','D':'喜欢','F':'收藏','R':'按当前参数重抽','Z':'撤销上次标记','Esc':'关闭弹窗'}).map(([key,value])=>`<div class="row"><kbd>${key}</kbd>${value}</div>`).join('');
$$('[data-close]').forEach(el=>el.onclick=()=>el.closest('dialog').close());
document.addEventListener('keydown',e=>{
  if (topDialog() && topDialog()!==$('detail')) return;
  if (e.target.matches('textarea,input,select')||e.altKey||e.ctrlKey||e.metaKey||e.repeat) return;
  const k = e.key.toLowerCase();
  if (!$('detail').open) {
    if (k==='?'&&!document.querySelector('dialog[open]')) $('help').showModal();
    if (k!=='z'||document.querySelector('dialog[open]')) return;
  }
  const r = {a:'reject',s:'pending',d:'like',f:'favorite'}[k];
  if (r) rate(current,r);
  else if (k==='arrowleft') navigate(-1);
  else if (k==='arrowright') navigate(1);
  else if (k===' ') $('compare').click();
  else if (k==='r') $('reroll').click();
  else if (k==='z'&&previousRating) rate(previousRating.id,previousRating.r,true);
  else return;
  e.preventDefault();
});
async function importFiles(list,characters=false) {
  if (importing) return;
  const files = [...list].filter(f=>/\.(png|jpe?g|webp)$/i.test(f.name));
  if (!files.length) return toast('请选择 PNG、JPG 或 WebP 文件。',true);
  importing = true;
  updateAction();
  document.body.append($('upload'));
  $('upload').hidden = false;
  const errors = [];
  let added=0, dup=0, skipped=0;
  try {
    for (let i=0;i<files.length;i+=20) {
      $('upload').textContent = '正在导入 '+i+' / '+files.length;
      const data = new FormData();
      for (const f of files.slice(i,i+20)) {
        if (f.size>32*1024*1024) errors.push(f.name+' 超过 32 MB');
        else if (/\.png$/i.test(f.name) && await isStyleCard(f)) {
          if (characters) {errors.push(f.name+' · 请在画风库中导入画风卡');continue;}
          $('upload').hidden=true;
          try {
            const result=await previewStyleCard(f);
            if (!result) skipped++;
            else {added+=result.added?.length||0;dup+=result.duplicates?.length||0;}
          } catch(error) {errors.push(f.name+' · '+error.message);}
          finally {$('upload').hidden=false;}
        } else data.append('files',f,f.name);
      }
      if (!data.has('files')) continue;
      const result = await api(characters?'characters/import':'import',data);
      added+=result.added.length;
      dup+=result.duplicates.length;
      errors.push(...result.errors);
    }
  } catch(error) { errors.push('导入中断，请重试。'+error.message); }
  finally {
    importing = false;
    $('upload').hidden = true;
    if (added && characters) {$('characterSearch').value='';showArchived=false;}
    if (added && !characters) {ranking=null;tab='all';$('status').value='';}
    await refresh();
    const summary='已导入 '+added+' 张，跳过重复 '+dup+' 张'+(characters&&dup?'（含已归档角色）':'')+
      (skipped?'，取消 '+skipped+' 张':'');
    if (errors.length) {
      $('report').textContent = [summary,...errors].join('\n');
      $('errors').showModal();
    } else toast(summary);
  }
}
$$('[data-pick]').forEach(b=>b.onclick=()=>$(b.dataset.pick).click());
for (const id of ['files','folder']) $(id).onchange=e=> {importFiles(e.target.files);e.target.value='';};
let revision;
async function poll() {
  try {
    const {rev,execution} = await api('revision');
    if (!state || offline || rev !== revision) await refresh();
    else {
      state.execution = execution;
      if ($('queue').open) paintProgress();
    }
    revision = rev;
  } catch { await refresh(); }
  setTimeout(poll,document.hidden ? 8000 : $('queue').open ? 900 : 2600);
}
window.addEventListener('DOMContentLoaded',poll,{once:true});
