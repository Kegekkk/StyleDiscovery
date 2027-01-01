'use strict';

(() => {
  const dialog = $('scenes');
  const MAX_SCENES = 8, MAX_TASKS = 500;
  let source, batches, locked = false;
  const editor = () => [...$('scPresets').children];
  const esc = escapeHTML;

  dialog.setAttribute('aria-labelledby','scTitle');
  dialog.innerHTML = `
    <div class="row title">
      <h2 id="scTitle">${icon('grid')}多场景复测</h2>
      <div class="row scSwitch">
        <button id="scEdit" aria-pressed="true">场景设置</button>
        <button id="scResults" aria-pressed="false">批次对照</button>
      </div>
      <button class="iconBtn" id="scClose" aria-label="关闭复测">${icon('close')}</button>
    </div>
    <section id="scSetup">
      <div class="scContext">
        <div class="row">
          <select id="scScope" aria-label="复测画风范围"></select>
          <strong id="scParams"></strong>
          <button class="textBtn" id="scAdd">${icon('plus')}添加场景</button>
        </div>
        <small>每个场景使用完整的正向提示词和固定种子。所有场景沿用当前角色、强度和负向提示词。</small>
      </div>
      <form id="scPresets"></form>
      <div class="row scFooter">
        <div aria-live="polite"><strong id="scTotal"></strong><small id="scHint"></small></div>
        <span class="spacer"></span>
        <button id="scSave">保存预设</button>
        <button class="primary" id="scStart">${icon('spark')}开始复测</button>
      </div>
    </section>
    <section id="scHistory" hidden>
      <div class="row scContext">
        <select id="scBatch" aria-label="复测批次"></select>
        <strong id="scSummary"></strong>
        <small id="scProgress"></small>
      </div>
      <div id="scGrid"></div>
    </section>`;

  function sceneRow(s) {
    const row = document.createElement('div');
    row.className = 'scRow';
    row.innerHTML = `
      <label class="check"><input type="checkbox" aria-label="启用场景" ${s.enabled?'checked':''}></label>
      <div class="scFields">
        <label>场景名称<input type="text" value="${esc(s.name)}" maxlength="40" required placeholder="名称"></label>
        <label>固定种子<input type="number" min="0" max="9007199254740991" step="1" required value="${s.seed}"></label>
      </div>
      <label>完整正向提示词<textarea rows="3" maxlength="20000" spellcheck="false" required placeholder="填写此场景的完整提示词">${esc(s.positive)}</textarea></label>
      <button type="button" class="iconBtn" title="移除场景" aria-label="移除场景">${icon('close')}</button>`;
    row.querySelector('button').onclick = () => {row.remove(); updateTotal();};
    $('scPresets').append(row);
    return row;
  }
  function readPresets() {
    return editor().map(row=>{
      const [enabled,name,seed,positive] = row.querySelectorAll('input,textarea');
      name.setCustomValidity(name.value.trim()?'':'请填写场景名称');
      positive.setCustomValidity(positive.value.trim()?'':'请填写正向提示词');
      return {enabled:enabled.checked,name:name.value.trim(),seed:+seed.value,positive:positive.value.trim()};
    });
  }
  function scopeItems() {
    if (source==='redraw') return openItem()?[openItem()]:[];
    const checked = $('scScope').value==='checked';
    return availableStyles().filter(i=>checked?selected.has(i.id):['like','favorite'].includes(i.rating));
  }
  function updateTotal() {
    const n = scopeItems().length;
    const rows = editor();
    const count = rows.filter(row=>row.querySelector('input').checked).length;
    const total = n*count;
    $('scTotal').textContent = `${n} 种画风 × ${count} 个场景，共 ${total} 张`;
    $('scHint').textContent = !n ? '请先勾选画风或标记喜欢、收藏。'
      : !count ? '请至少启用一个场景。' : total>MAX_TASKS ? '单批最多 500 张，请缩小范围。'
      : state.paused ? '队列已暂停，提交后需手动恢复。' : !state.online ? '任务将等待 ComfyUI 上线。'
      : '提交使用本次编辑的参数，保存预设后可下次复用。';
    $('scStart').disabled = locked || !total || total>MAX_TASKS;
    $('scSave').disabled = locked;
    $('scAdd').disabled = locked || rows.length>=MAX_SCENES;
    for (const row of rows) row.querySelector('button').disabled = locked || rows.length<=1;
  }
  function updateScope() {
    const list = availableStyles();
    const choices = source==='redraw' ? [['one', openItem()?.name || '当前画风']] : [
      ['checked','已勾选 · '+list.filter(i=>selected.has(i.id)).length],
      ['favorites','筛选内喜欢与收藏 · '+list.filter(i=>['like','favorite'].includes(i.rating)).length]
    ];
    const select = $('scScope');
    const prev = select.value;
    select.replaceChildren(...choices.map(([value,label])=>new Option(label,value)));
    select.disabled = source==='redraw';
    if (source!=='redraw') select.value = prev || (selected.size?'checked':'favorites');
    updateTotal();
  }
  function paramsLabel(p, name) {
    const refs=refsOf(p);
    return (refs.length ? name+' × '+refs.map(r=>r.strength).join(' / ')+' · ':'')+'画风强度 '+p.strength;
  }
  function open(form) {
    if (!state) return toast('请等待画风库连接',true);
    source = form;
    const p = formValues(form);
    $('scParams').textContent = paramsLabel(p,roleLabel(refsOf(p)));
    $('scSetup').querySelector('.scContext small').textContent = manyPeople(refsOf(p))?
      '多人复测会使用下方各场景的提示词。请检查人数和位置，移除 solo 等单人限制。':
      '每个场景使用完整的正向提示词和固定种子。所有场景沿用当前角色、强度和负向提示词。';
    $('scParams').title = '负向提示词 · '+(p.negative||'无');
    $('scPresets').replaceChildren();
    for (const preset of state.scenes) sceneRow(preset);
    $('scScope').replaceChildren();
    updateScope();
    switchView(false);
    dialog.showModal();
    $('scPresets').scrollTop = 0;
  }

  async function send(save) {
    if (locked) return;
    const scenes = readPresets();
    if (!$('scPresets').reportValidity()) return;
    const ids = scopeItems().map(i=>i.id);
    const params = formValues(source);
    if (!save) {
      const first = scenes.find(s=>s.enabled);
      if (!ids.length || !first) return;
      // The source form supplies the shared controls. It may have an empty
      // positive prompt or seed, both of which are replaced per scene.
      params.positive = first.positive;
      params.seed = first.seed;
      const f = $(source).elements;
      if (!f.strength.checkValidity() || $(source).querySelector('.characterOptions input:invalid'))
        return toast('请先检查画风和角色强度。范围为 0 到 2，多人模式的角色强度至少为 0.01。',true);
    }
    locked = true;
    updateTotal();
    try {
      const result = save ? await post('scenes',{scenes}) : await post('retest',{ids,params,scenes});
      if (!result) return;
      if (!save && dialog.open) switchView(true,result.batch);
      toast(save?'场景预设已保存':'已加入复测队列 '+result.queued.length+' 张');
    } finally {
      locked = false;
      updateTotal();
    }
  }

  // Build columns from the runs so preset edits cannot relabel old results.
  function collectBatches() {
    const all = new Map();
    for (const item of state.items) {
      for (const run of item.runs) {
        if (!run.batch) continue;
        const id = run.batch;
        if (!all.has(id)) all.set(id,{id,first:run,columns:[],rows:new Map(),runs:[]});
        const b = all.get(id);
        if (run.id<b.first.id) b.first = run;
        b.columns[run.scene_index] = run;
        if (!b.rows.has(item.id)) b.rows.set(item.id,{item,cells:[]});
        b.rows.get(item.id).cells[run.scene_index] = run;
        b.runs.push(run);
      }
    }
    return new Map([...all].sort((a,b)=>b[1].first.id-a[1].first.id));
  }
  function batchLabel(b) {
    const date = new Date(b.first.created).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'});
    return '#'+b.first.id+' · '+date+' · '+runName(b.first)+' · '+b.rows.size+' × '+b.columns.length;
  }
  function thumb(url,src,label) {
    return `<a href="${esc(url)}" target="_blank" rel="noopener" title="${esc(label)}"><img loading="lazy" src="${esc(src)}" alt="${esc(label)}"></a>`;
  }
  function cell(run) {
    if (run.status==='done') return thumb(run.image,run.thumb||run.image,run.scene+' · 查看大图');
    return `<span class="scStatus ${run.status}" title="${esc(run.error)}">${esc(statuses[run.status])}</span>`;
  }
  function matrix() {
    const b = batches.get($('scBatch').value);
    const grid = $('scGrid');
    if (!b) {
      delete grid.dataset.batch;
      $('scSummary').textContent = $('scProgress').textContent = '';
      grid.innerHTML = '<div class="scEmpty">还没有复测记录，提交后可在这里对照各个场景。</div>';
      return;
    }
    const p = b.first.params;
    $('scSummary').textContent = paramsLabel(p,runName(b.first));
    $('scSummary').title = '负向提示词 · '+(p.negative||'无');
    const count = status=>b.runs.filter(r=>r.status===status).length;
    const failed=count('failed'), cancelled=count('cancelled'), active=b.runs.some(busy);
    $('scProgress').textContent = '已出图 '+count('done')+' / '+b.runs.length+
      (failed?' · 失败 '+failed:'')+(cancelled?' · 取消 '+cancelled:'')+
      (active&&state.paused?' · 已暂停':active&&!state.online?' · 等待连接':'');
    if (grid.dataset.batch===b.id && grid.querySelectorAll('tbody tr').length===b.rows.size) {
      for (const r of b.runs) {
        const td = $('scRun'+r.id);
        if (td && td.dataset.status!==r.status) {
          td.innerHTML = cell(r);
          td.dataset.status = r.status;
        }
      }
      return;
    }
    const head = b.columns.map(r=>
      `<th scope="col" title="${esc(r.params.positive)}"><span>${esc(r.scene)}</span><small>种子 ${r.params.seed}</small></th>`).join('');
    const rows = [...b.rows.values()].sort((a,b)=>a.cells[0].id-b.cells[0].id).map(({item,cells})=>
      `<tr><th scope="row">${thumb(item.ref,item.thumb,item.name)}<span title="${esc(item.name)}">${esc(item.name)}</span>${pixivLink(item)}</th>
      ${cells.map(r=>`<td id="scRun${r.id}" data-status="${r.status}">${cell(r)}</td>`).join('')}</tr>`).join('');
    const markup = `<table><thead><tr><th scope="col">画风参考</th>${head}</tr></thead><tbody>${rows}</tbody></table>`;
    grid.innerHTML = markup;
    grid.dataset.batch = b.id;
    grid.style.setProperty('--sc-columns',b.columns.length);
    grid.scrollTo(0,0);
  }
  function history(id) {
    batches = collectBatches();
    const select = $('scBatch');
    const desired = id || select.value;
    if (select.options.length!==batches.size || select.options[0]?.value!==batches.keys().next().value) {
      select.replaceChildren(...[...batches.values()].map(b=>new Option(batchLabel(b),b.id)));
    }
    select.hidden = !batches.size;
    if (batches.has(desired)) select.value = desired;
    matrix();
  }
  function switchView(results,id) {
    $('scSetup').hidden = results;
    $('scHistory').hidden = !results;
    $('scResults').setAttribute('aria-pressed',results);
    $('scEdit').setAttribute('aria-pressed',!results);
    if (results) history(id);
  }
  $('scenesBtn').onclick = ()=>open('defaults');
  $('sceneOne').onclick = ()=>open('redraw');
  $('scClose').onclick = ()=>dialog.close();
  $('scEdit').onclick = ()=>switchView(false);
  $('scResults').onclick = ()=>switchView(true);
  $('scScope').onchange = updateTotal;
  $('scPresets').oninput = e=>{ e.target.setCustomValidity(''); updateTotal(); };
  $('scPresets').onsubmit = e=>e.preventDefault();
  $('scSave').onclick = ()=>send(true);
  $('scStart').onclick = ()=>send(false);
  $('scAdd').onclick = ()=>{
    const p = formValues(source);
    const row = sceneRow({name:'新场景',positive:p.positive,seed:p.seed,enabled:true});
    updateTotal();
    row.querySelector('input[type=text]').select();
    row.scrollIntoView({block:'nearest'});
  };
  $('scBatch').onchange = matrix;
  window.addEventListener('style:state',()=>{
    if (!dialog.open) return;
    updateScope();
    if (!$('scHistory').hidden) history();
  });
})();
