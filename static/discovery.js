'use strict';

function followBlend() {
  const {rid,source}=pendingBlend;
  const item=state.items.find(i=>isBlend(i)&&i.origin.run===rid);
  if (!item) {
    const job=state.items.find(i=>i.id===source)?.runs.find(r=>r.id===rid);
    if (job && !busy(job)) pendingBlend=null;
    return false;
  }
  pendingBlend=null;
  if (current===source && topDialog()===$('detail') && !$('blendEditor').hidden) {
    sequence=[item.id,...sequence.filter(id=>id!==item.id)];
    current=item.id;
    runId=rid;
    previewCharacter=runCharacter(item.runs.find(r=>r.id===rid));
    comparing=false;
    showDetail(true);
    $('detail').querySelector('aside').scrollTop=0;
  }
  toast('已独立保存「'+item.name+'」，可在「融合」中查看');
  return true;
}

function showBlendSources(item,reset) {
  const panel=$('blendSources');
  panel.hidden=!isBlend(item)||!$('blendEditor').hidden;
  if (panel.hidden) return;
  const layers=item.origin.sources;
  if (reset) panel.open=false;
  panel.querySelector('summary').textContent='融合来源 · '+layers.length+' 张';
  const items=layers.map(layer=>state.items.find(i=>i.id===layer.id));
  $('sourceLayers').innerHTML=layers.map((layer,index)=>{
    const src=items[index];
    const name=escapeHTML(src?.name||layer.name);
    return '<div class="row">'+(src?'<img src="'+escapeHTML(src.thumb)+'" alt="">':'')+
      '<span class="name" title="'+name+'">'+name+'</span><small>× '+layer.strength+'</small></div>';
  }).join('');
  const initial=item.runs.find(r=>r.id===item.origin.run);
  const button=$('repeatBlend');
  button.hidden=!initial;
  button.disabled=items.some(i=>!i||i.runs.some(busy));
  button.title=button.disabled?'来源已删除或仍在生成中':'沿用初始参数，生成另一个独立画风';
  button.onclick=()=>{
    const [first,...others]=layers;
    if (!sequence.includes(first.id)) sequence.push(first.id);
    openDetail(first.id);
    loadForm('redraw',redrawParams(initial));
    editLayers(others);
    showDetail(false);
    $('detail').querySelector('aside').scrollTop=0;
  };
}

function editLayers(layers) {
  const first = openItem();
  $('blendEditor').hidden = !layers.length;
  $('sceneOne').hidden = !!layers.length;
  $('layers').replaceChildren();
  $('blendName').value='';
  if (!layers.length) return;
  $('blendHint').textContent = '主画风「'+first.name+'」的强度在下方设置。成功后将用成图新建独立画风。';
  for (const layer of layers) {
    const item = state.items.find(x=>x.id===layer.id);
    const row = document.createElement('div');
    row.className = 'row';
    row.dataset.id=layer.id;
    row.innerHTML = (item?'<img src="'+escapeHTML(item.thumb)+'" alt="">':'')+
      '<span class="name">'+escapeHTML(item?.name||layer.name+'（已删除）')+'</span>'+
      '<input type="number" step="any" min="0.01" max="2" required aria-label="附加画风强度">'+
      '<button class="iconBtn" aria-label="移除此画风">'+icon('close')+'</button>';
    row.querySelector('input').value=layer.strength;
    row.querySelector('button').onclick=()=>{
      row.remove();
      if (!$('layers').children.length) $('noBlend').click();
      else updateAction();
    };
    $('layers').append(row);
  }
}
function readLayers() {
  const layers=[];
  for (const row of $('layers').children) {
    const input=row.querySelector('input');
    if (!input.reportValidity()) return null;
    const id=+row.dataset.id;
    if (!state.items.some(i=>i.id===id)) {
      toast('有画风已删除，请移除该项后再提交',true);
      return null;
    }
    layers.push({id,strength:+input.value});
  }
  return layers;
}
$('blend').onclick=()=>{
  const [id,...others]=selected;
  if (!others.length || others.length>6) return;
  const params=readForm('defaults');
  if (!params) return;
  openDetail(id);
  loadForm('redraw',params);
  editLayers(others.map(key=>({id:key,strength:Number((1/selected.size).toFixed(2))})));
  $('redraw').elements.strength.value=$('redraw').elements.slider.value=Number((1/selected.size).toFixed(2));
  showDetail(false);
  $('detail').querySelector('aside').scrollTop=0;
};
$('noBlend').onclick=()=>{editLayers([]);showDetail(false);};

async function discover(target) {
  const prefer=!target;
  const button=prefer?$('recommend'):$('similar');
  const old=button.innerHTML;
  button.disabled=true;
  button.textContent='分析中…';
  try {
    const data=await api('discover'+(target?'?target='+target.id:''));
    if (target && (!$('detail').open || current!==target.id)) return;
    if (!data.ranked.length) return toast(prefer?'没有可推荐的待选画风':'暂无其他可对比的画风');
    if (target) $('detail').close();
    ranking={type:prefer?'prefer':'similar',positions:new Map(data.ranked.map(([id],index)=>[id,index])),
      cold:!data.positives&&!data.negatives};
    tab=prefer?'pending':'all';
    $('status').value='';
    selected.clear();
    $('rankTitle').textContent=prefer?'偏好推荐':'相似画风 · '+target.name;
    $('rankInfo').textContent=prefer
      ? ranking.cold?'暂无评价，先随机抽取。标记喜欢、收藏或淘汰后可重新排序。'
        :'喜欢及收藏 '+data.positives+' · 淘汰 '+data.negatives+' · 勾选按 60% 偏好、20% 差异、20% 随机分配'
      :'按参考图色彩、明暗和纹理相似度排列，已排除原图和淘汰项';
    $('pickRank').textContent=prefer?'按比例勾选':'勾选最相似';
    render();
    window.scrollTo(0,0);
  } catch(e) {toast(e.message,true);}
  finally {button.disabled=false;button.innerHTML=old;}
}
$('similar').onclick=()=>discover(openItem());
$('recommend').onclick=()=>discover();
$('endRank').onclick=()=>{ranking=null;tab='all';render();};
$('pickRank').onclick=()=>{
  if (!$('drawCount').reportValidity()) return;
  const items=availableStyles().filter(i=>i.rating!=='reject' && (ranking.type!=='prefer'||i.rating==='pending'));
  const count=Math.min(+$('drawCount').value,items.length);
  if (!count) return toast('当前筛选范围内没有可选画风');
  selected.clear();
  if (ranking.type==='similar') {
    items.slice(0,count).forEach(i=>selected.add(i.id));
  } else {
    const best=ranking.cold?0:Math.round(count*.6);
    const explore=ranking.cold?0:Math.round(count*.2);
    for (const item of items.splice(0,best)) selected.add(item.id);
    for (const item of items.splice(items.length-explore,explore)) selected.add(item.id);
    while (selected.size<count && items.length) {
      const index=Math.floor(Math.random()*items.length);
      selected.add(items[index].id);
      items[index]=items[items.length-1];items.pop();
    }
  }
  syncSelection();
  toast('已勾选 '+selected.size+' 张，可调整后批量生成');
};
