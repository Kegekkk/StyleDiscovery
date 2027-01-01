'use strict';

// Saving or loading a recommendation never changes the user's default character group.
let recipeRun;
function paintRecipe(item,run) {
  recipeRun=run;
  const recipe=item.recommendation;
  $('useRecipe').hidden=$('clearRecipe').hidden=!recipe;
  $('cardCover').hidden=!item.card_preview;
  $('saveRecipe').textContent=recipe?'更新推荐':'保存当前参数';
  $('useExtras').hidden=!(recipe?.positive || recipe?.seed!=null);
  $('useExtras').textContent='载入'+[recipe?.positive?'提示词':'',recipe?.seed!=null?'种子':''].filter(Boolean).join('和');
  $('recipeHint').textContent=recipe?'画风强度 '+recipe.strength+' · '+describeFlow(recipe.workflow_settings):
    '可将下方的画风强度和工作流保存给此画风。';
  $('recipeHint').title=recipe?recipe.workflow_settings.unet_name:'';
}
$('cardCover').onclick=()=>showImage(openItem().card_preview,'分享卡面');
$('saveRecipe').onclick=async()=>{
  const v=formValues('redraw'), item=openItem();
  if (!$('redraw').elements.strength.reportValidity()) return;
  const recipe={...item.recommendation,strength:v.strength,workflow_settings:v.workflow_settings};
  if (await post('styles/'+item.id+'/recommendation',recipe)) toast('已保存画风推荐参数');
};
$('clearRecipe').onclick=async()=>{
  if (!confirm('清除此画风的推荐参数及附带的提示词和种子？')) return;
  if (await post('styles/'+current+'/recommendation/clear',{})) toast('已清除推荐参数');
};
$('useRecipe').onclick=()=>{
  const recipe=openItem().recommendation;
  setRedrawWorkflow(recipe.workflow_settings);
  const f=$('redraw').elements;
  f.slider.value=f.strength.value=recipe.strength;
  toast('已载入推荐工作流和画风强度');
};
$('useExtras').onclick=()=>{
  const {positive,negative,seed}=openItem().recommendation;
  const f=$('redraw').elements;
  if (positive) {
    f.positive.value=positive;
    f.negative.value=negative;
    f.positive.dispatchEvent(new Event('input'));
  }
  if (seed!=null) f.seed.value=seed;
  toast('已更新下方重抽参数');
};

function cardSummary(recipe) {
  const s=recipe.workflow_settings;
  return [shortModel(s.unet_name),'强度 '+recipe.strength,describeFlow(s)].join(' · ');
}
function loadCardImage(url) {
  const img=new Image();
  img.src=url;
  return img.decode().then(()=>img);
}
function drawStyleCard(canvas,img,ref,share,display) {
  const c=canvas.getContext('2d');
  const scale=Math.min(1,2048/Math.max(img.naturalWidth,img.naturalHeight));
  const width=display?1200:Math.max(1,Math.round(img.naturalWidth*scale));
  const height=display?Math.max(520,Math.min(1460,Math.round(width*img.naturalHeight/img.naturalWidth))):
    Math.max(1,Math.round(img.naturalHeight*scale));
  canvas.width=width;
  canvas.height=height+(display?274:0);
  if (!display) {c.drawImage(img,0,0,width,height);return;}
  c.fillStyle='#181827';
  c.fillRect(0,0,width,canvas.height);
  const fit=Math.min(width/img.naturalWidth,height/img.naturalHeight);
  const w=img.naturalWidth*fit,h=img.naturalHeight*fit;
  c.drawImage(img,(width-w)/2,(height-h)/2,w,h);
  const text=(s,x,y,size,color,limit,weight=500)=>{
    c.fillStyle=color;
    c.font=weight+' '+size+'px "Segoe UI","Microsoft YaHei",sans-serif';
    const chars=Array.from(s);
    while(chars.length && c.measureText(chars.join('')+'…').width>limit) chars.pop();
    c.fillText(chars.join('')+(chars.length<Array.from(s).length?'…':''),x,y);
  };
  c.fillStyle='#aba1ff';
  c.fillRect(0,height,width,6);
  const size=180;
  c.save();
  c.beginPath();c.roundRect(44,height+46,size,size,19);c.clip();
  const z=Math.max(size/ref.naturalWidth,size/ref.naturalHeight);
  c.drawImage(ref,44+(size-ref.naturalWidth*z)/2,height+46+(size-ref.naturalHeight*z)/2,ref.naturalWidth*z,ref.naturalHeight*z);
  c.restore();
  text('STYLE DISCOVERY    /    '+workspaceName.toUpperCase(),262,height+67,24,'#bcb5ff',870,700);
  text(share.name,260,height+135,49,'#ffffff',880,700);
  text([share.author?'by '+share.author:'',share.tags].filter(Boolean).join('    ·    ')||shortModel(share.recipe.workflow_settings.unet_name),
       262,height+183,28,'#e2dffd',875);
  text('SnapRef '+(moss?'v4':'v3')+'    /    强度 '+share.recipe.strength+'    /    '+describeFlow(share.recipe.workflow_settings),
       262,height+227,24,'#aaaac5',875);
}

(()=>{
  const dialog=$('shareDialog'), form=$('shareForm'), canvas=$('shareCanvas');
  const source=$('shareSource'), cover=$('shareCover'), submit=$('downloadCard');
  const note=$('shareStatus');
  let item,ref,params,pixiv,token=0;
  function manifest() {
    const saved=source.value==='saved'?item.recommendation:null;
    const recipe={strength:saved?.strength??params.strength,workflow_settings:saved?.workflow_settings||params.workflow_settings};
    if ($('shareSeed').checked) recipe.seed=params.seed;
    if ($('sharePrompts').checked) {
      recipe.positive=params.positive;recipe.negative=params.negative;
    }
    return {name:$('shareName').value.trim(),author:$('shareAuthor').value.trim(),tags:$('shareTags').value.trim(),
      pixiv_id:pixiv&&$('sharePixiv').checked?pixiv:undefined,recipe};
  }
  async function renderCard() {
    const id=++token, share=manifest();
    submit.disabled=true;
    $('shareSummary').textContent=cardSummary(share.recipe);
    try {
      const [img,reference]=await Promise.all([loadCardImage(cover.value),ref]);
      if (id!==token) return;
      drawStyleCard(canvas,img,reference,share,$('shareLook').value==='display');
      submit.disabled=false;
      note.textContent='请以原文件发送，避免压缩丢失数据。';
    } catch {
      if (id===token) note.textContent='无法加载图片，请切换卡面。';
    }
  }
  $('shareStyle').onclick=()=>{
    item=openItem();
    params=formValues('redraw');
    form.reset();
    $('shareName').value=item.name.slice(0,80);
    $('shareAuthor').value=item.origin?.author||'';
    $('shareTags').value=item.origin?.card_tags||'';
    pixiv=pixivSource(item)?.url.split('/').pop();
    $('pixivOption').hidden=!pixiv;
    $('sharePixiv').checked=!!pixiv;
    source.options[1].disabled=!item.recommendation;
    source.value=item.recommendation?'saved':'current';
    cover.replaceChildren(new Option('画风参考图',item.ref));
    if (item.card_preview) cover.add(new Option('已导入的卡面',item.card_preview));
    for (const r of results(item)) cover.add(new Option('#'+r.id+' · '+runName(r)+(r.id===item.cover?' · 封面':''),r.image));
    cover.value=recipeRun?.image||item.ref;
    ref=loadCardImage(item.ref);
    dialog.showModal();
    renderCard();
  };
  form.oninput=renderCard;
  form.onsubmit=async e=>{
    e.preventDefault();
    if (submit.disabled) return;
    const share=manifest();
    if (!share.name) return toast('请填写画风名称',true);
    if ($('sharePrompts').checked && !share.recipe.positive.trim()) return toast('请检查正向提示词',true);
    const id=item.id;
    submit.disabled=true;
    note.textContent='正在封装画风卡…';
    try {
      const data=new FormData();
      data.append('manifest',JSON.stringify(share));
      const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
      if (!blob) throw Error('无法生成封面');
      data.append('cover',blob,'cover.png');
      const r=await fetch(apiRoot+'styles/'+id+'/card',{method:'POST',body:data});
      if (!r.ok) throw Error((await r.json()).detail||'导出失败');
      const url=URL.createObjectURL(await r.blob()), a=document.createElement('a');
      a.href=url;
      a.download=share.name.replace(/[\\/:*?"<>|]/g,'_')+'.sdcard.png';
      a.click();
      setTimeout(()=>URL.revokeObjectURL(url),30000);
      note.textContent='已导出，请发送原始 PNG 文件。';
    } catch(error) {note.textContent=error.message;}
    finally {submit.disabled=false;}
  };
})();

async function isStyleCard(file) {
  if (/\.sdcard\.png$/i.test(file.name)) return true;
  const marker=new Uint8Array(await file.slice(37,41).arrayBuffer());
  return String.fromCharCode(...marker)==='sdCa';
}
async function previewStyleCard(file) {
  const dialog=$('importCard'), data=new FormData();
  data.append('file',file,file.name);
  const result=await api('cards/preview',data);
  const {card,compatible,issues}=result, recipe=card.recipe,s=recipe.workflow_settings;
  $('importCover').src=result.preview;
  $('importRef').src=result.reference;
  $('importName').textContent=card.name;
  $('importBy').textContent=[card.workspace==='moss'?'Moss':'Anima',card.author,card.tags].filter(Boolean).join(' · ');
  $('importSummary').textContent=cardSummary(recipe);
  $('dependencyReport').classList.toggle('warning',!!issues.length);
  $('dependencyReport').textContent=issues.length?issues.join('\n'):'节点与模型文件匹配';
  $('importMore').open=false;
  $('importDetails').textContent=[
    card.pixiv_id?'Pixiv #'+card.pixiv_id:'',
    '底模 · '+s.unet_name,'CLIP · '+s.clip_name,'VAE · '+s.vae_name,
    'SnapRef · '+s.adapter,'保真度 '+s.fidelity+' · 调度器 '+s.scheduler+' · 降噪 '+s.denoise,
    s.pixel_decoder?'解码 · '+s.pixel_decoder.pid_name+' · '+s.pixel_decoder.precision:'',
    ...s.loras.map((layer,i)=>'LoRA '+(i+1)+' · '+layer.lora_name+'  模型 '+layer.strength_model+' / CLIP '+layer.strength_clip),
    recipe.seed!=null?'种子 · '+recipe.seed:'',
    recipe.positive?'正向提示词\n'+recipe.positive+'\n反向提示词\n'+recipe.negative:''
  ].filter(Boolean).join('\n');
  for(const [id,available,checked] of [['keepLoras',s.loras?.length,true],['keepPrompts',recipe.positive,false],['keepSeed',recipe.seed!=null,false]]) {
    $(id).parentElement.hidden=!compatible||!available;
    $(id).checked=!!available && checked;
  }
  $('fullCard').disabled=!compatible;
  $('skipCard').onclick=$('cancelCard').onclick=()=>dialog.close('skip');
  $('onlyRef').onclick=()=>dialog.close('reference');
  $('fullCard').onclick=()=>dialog.close('full');
  dialog.returnValue='';
  dialog.showModal();
  await new Promise(resolve=>dialog.addEventListener('close',resolve,{once:true}));
  if (!['reference','full'].includes(dialog.returnValue)) return null;
  const params=new URLSearchParams({mode:dialog.returnValue,prompts:$('keepPrompts').checked,
    seed:$('keepSeed').checked,loras:$('keepLoras').checked});
  return api('cards/import?'+params,data);
}
