'use strict';

function rerollLimits(styles,n,first) {
  const countOK=Number.isInteger(n) && n>=1 && n<=500;
  // Add the offset in a single operation. At MAX_SAFE_INTEGER, adding
  // the full count before subtracting one can round back into range.
  const last=first+(n-1);
  const seedOK=Number.isSafeInteger(first) && first>=0 && Number.isSafeInteger(last);
  return {total:styles*n,countOK,seedOK,last};
}

window.addEventListener('DOMContentLoaded',()=>{
  const dialog=$('rerollDialog'), count=$('rollCount'), seeds=$('rollSeeds'), start=$('rollStart');
  const source=$('rollSource'), submit=$('rollSubmit');
  let draft;

  function open(detail) {
    if (sending || offline || !state) return;
    const ids=detail?[current]:[...selected];
    if (!ids.length || ids.length>500) return;
    const form=detail?'redraw':'defaults';
    const params=formValues(form);
    const items=new Map(state.items.map(item=>[item.id,item]));
    const entries=ids.map(id=>({id,run:detail?undefined:galleryRows.get(id)?.image?.id,
      rejected:items.get(id)?.rating==='reject'}));
    const matches=entries.filter(e=>e.run);
    const name=roleLabel(selections[form]);
    const recommended=!detail&&$('batchMode').value==='recommended';
    draft={detail,form,entries,matches,params,mode:recommended?'recommended':matches.length?'history':'common'};
    $('rerollContext').textContent=[workspaceName,name,detail?openItem().name:'已勾选 '+ids.length+' 个画风'].join(' · ');
    source.hidden=detail;
    source.querySelector('[data-mode=history]').disabled=!matches.length;
    count.value=ids.length===1?4:1;
    seeds.value='random';
    const base=matches.length===1?galleryRows.get(matches[0].id).image.params.seed:params.seed;
    start.value=Number.isSafeInteger(base+1) && base+count.valueAsNumber<=Number.MAX_SAFE_INTEGER ? base+1 : 0;
    update();
    dialog.showModal();
  }

  // Freeze the displayed run IDs while the dialog is open. A background
  // refresh must not silently change the source pictures or submitted scope.
  function update() {
    const {detail,form,entries,matches,params,mode}=draft;
    const historical=mode==='history';
    const targets=historical?matches:entries;
    const skipped=entries.length-targets.length;
    const rejected=targets.filter(e=>e.rejected).length;
    const n=count.valueAsNumber, first=start.valueAsNumber;
    const sequential=seeds.value==='start';
    const {total,countOK,seedOK,last}=rerollLimits(targets.length,n,first);
    start.hidden=!sequential;
    for (const button of source.querySelectorAll('[data-mode]'))
      button.setAttribute('aria-pressed',button.dataset.mode===mode);
    for (const button of $$('.rollCounts button'))
      button.setAttribute('aria-pressed',+button.dataset.n===n);
    $('rollHint').textContent=detail?'使用详情页当前的提示词、角色参考和强度。':
      historical?'分别沿用成图的模型、采样参数、提示词和角色参考，已固定的封面优先。':
      mode==='recommended'?'使用各自的推荐工作流和画风强度，缺少推荐时用统一设置。共用当前角色和提示词。':
      (matches.length?'':'当前组合没有成图。')+'全部使用首页当前的提示词、角色参考和强度。';
    const seedText=sequential?(countOK && seedOK?'种子 '+first+(n>1?' 至 '+last:'')+'。':'请输入有效的起始种子。'):
      '自动生成新种子。';
    $('rollSeedHint').textContent=seedText+(targets.length>1?'同一轮所有画风共用种子，便于对比。':'每张结果单独保留。');
    $('rollBreakdown').textContent=targets.length+' 个画风 × '+(countOK?n:'–')+' 张';
    $('rollTotal').textContent=countOK?'共 '+total+' 张':'请检查张数';

    let error='';
    if (offline) error='选片台连接已断开，请等待重新连接。';
    else if (detail ? !$('detail').open || current!==entries[0].id || openItem()?.runs.some(busy) :
        entries.some(e=>!selected.has(e.id) || historical && galleryRows.get(e.id)?.image?.id!==e.run))
      error='画风或任务状态已变化，请关闭后重新选择。';
    else if (!historical && (!params.positive.trim() || !$(form).checkValidity() ||
        selectionKey(form)!==roleKey(refsOf(params)))) error='请返回检查提示词、参考图和生成参数。';
    else if (!countOK || total>500) error='每个画风至少 1 张，单次合计最多 500 张。';
    else if (sequential && !seedOK) error='种子须为非负整数，最后一张不能超过 '+Number.MAX_SAFE_INTEGER+'。';

    const notices=[];
    if (skipped) notices.push('跳过 '+skipped+' 个无匹配成图的画风，保留勾选。');
    if (rejected) notices.push('包含 '+rejected+' 个已淘汰画风。');
    if (state.paused) notices.push('队列已暂停，恢复后开始生成。');
    else if (!state.online) notices.push('任务将等待 ComfyUI 上线。');
    $('rollNotice').textContent=error || notices.join('');
    $('rollNotice').classList.toggle('error',!!error);
    submit.textContent=sending?'提交中…':error?'确认加入队列':'确认重抽 '+total+' 张';
    submit.disabled=sending || !!error || !targets.length;
    return {targets,count:n,params:historical?undefined:params,recommended:mode==='recommended',start_seed:sequential?first:undefined};
  }

  async function send() {
    if (sending || !dialog.open) return;
    const request=update();
    if (submit.disabled) return;
    request.targets=request.targets.map(({id,run})=>request.params?{id}:{id,run});
    const {detail,params}=draft;
    sending=true;
    updateAction();
    const controls=dialog.querySelectorAll('input,select,button');
    for (const control of controls) control.disabled=true;
    submit.textContent='提交中…';
    try {
      const result=await post('reroll',request);
      if (!result) return;
      dialog.close();
      if (!detail) {
        for (const target of request.targets) selected.delete(target.id);
        syncSelection();
      } else if ($('detail').open && current===request.targets[0].id) {
        const role=roleKey(refsOf(params));
        if (previewCharacter!==role) runId=null;
        previewCharacter=role;
        pendingReroll={item:current,ids:new Set(result.queued),seed:$('redraw').elements.seed.value};
        showDetail(false);
      }
      toast('已加入重抽队列 '+result.queued.length+' 张'+(state.paused?' · 当前已暂停':!state.online?' · 等待 ComfyUI 上线':''));
    } finally {
      sending=false;
      for (const control of controls) control.disabled=false;
      source.querySelector('[data-mode=history]').disabled=!draft.matches.length;
      if (dialog.open) update();
      updateAction();
    }
  }

  $('batchReroll').onclick=()=>open(false);
  $('detailReroll').onclick=()=>open(true);
  source.onclick=e=>{
    if (!e.target.dataset.mode) return;
    draft.mode=e.target.dataset.mode;
    update();
  };
  dialog.querySelector('.rollCounts').onclick=e=>{
    if (!e.target.dataset.n) return;
    count.value=e.target.dataset.n;
    update();
  };
  count.oninput=start.oninput=seeds.onchange=update;
  submit.onclick=send;
  dialog.oncancel=e=>{if (sending) e.preventDefault();};
  window.addEventListener('style:state',()=>{if (dialog.open && !sending) update();});
},{once:true});
