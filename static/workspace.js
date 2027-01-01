'use strict';

document.title = pageTitle(onCharacters()?'角色库':'画风选片台');
$(moss?'mossLib':'animaLib').setAttribute('aria-current','page');
for (const link of $$('#workspaces a')) {
  link.onclick = event=>{
    if (link.getAttribute('aria-current') && !event.ctrlKey && !event.metaKey) {
      event.preventDefault();
      if (onCharacters()) returnToStyles();
    }
  };
}
{
  const button = $('copyStyles');
  button.textContent = '复制到 '+otherName;
  button.title = '复制画风参考图、名称和来源，跳过重复图片';
  button.onclick = async ()=>{
    const ids = [...selected];
    button.disabled = true;
    try {
      const report = await post('copy',{kind:'style', ids});
      if (report) toast(otherName+' 库已新增 '+report.added+' 张 · 重复 '+report.duplicates+
        (report.failed?' · 失败 '+report.failed:''),!!report.failed);
    } finally { button.disabled = false; }
  };
}

const openExport = (() => {
  const dialog = $('exportDialog'), fields = $('exportFields'), format = $('tokenFormat');
  const labels = {
    positive:'正向提示词', negative:'负向提示词', width:'宽度', height:'高度',
    seed:'种子', steps:'采样步数', cfg:'CFG', sampler:'采样器', scheduler:'调度器', denoise:'降噪',
    model:'基础模型', adapter:'SnapRef 权重', fidelity:'保真度', style:'画风参考图',
    pid_name:'像素解码器', pid_precision:'解码精度',
    lora_name:'LoRA 文件', strength_model:'LoRA 模型强度', strength_clip:'LoRA CLIP 强度',
    strength:'画风强度', character:'角色参考图', character_strength:'角色强度'
  };
  const formats = {raw:x=>x, braces:x=>'{{'+x+'}}', dollar:x=>'$'+'{'+x+'}', percent:x=>'%'+x+'%'};
  const storageKey = 'style-discovery.export.'+workspaceName;
  let custom, canvasMode, metadata, rid, revision=0, timer, preview=null;
  function renderFields(saved={}) {
    format.value = Object.hasOwn(formats,saved.format)?saved.format:'raw';
    fields.replaceChildren();
    for (const [key,info] of Object.entries(metadata)) {
      const row=document.createElement('div');
      row.dataset.key=key;
      const entry = saved.fields?.[key];
      const flag = entry?.enabled ?? ['positive','negative'].includes(key);
      const base=key.replace(/_\d+$/,''), num=key.slice(base.length+1);
      const name = labels[key] || (labels[base]||base)+' '+num;
      row.innerHTML = '<label class="check"><input type="checkbox">'+escapeHTML(name)+'</label>'+
        '<input type="text" maxlength="128" spellcheck="false" aria-label="'+escapeHTML(name)+'占位符"><code></code>';
      const [check,input] = row.querySelectorAll('input');
      check.checked = flag;
      input.value = entry?.value ?? key;
      const code = row.querySelector('code');
      code.title = info.node+'.inputs.'+info.input+' · '+info.value;
      fields.append(row);
    }
  }
  function settings() {
    const config = {format:format.value,fields:{}}, placeholders={}, used=new Set();
    let error='';
    for (const row of fields.children) {
      const key = row.dataset.key;
      const [check,input] = row.querySelectorAll('input');
      input.disabled = !check.checked;
      config.fields[key] = {enabled:check.checked,value:input.value};
      const token = formats[format.value](input.value);
      const invalid = check.checked && (!input.value.trim() || token.length>128 || used.has(token));
      input.setAttribute('aria-invalid',invalid);
      if (invalid) error = '请检查空白、重复或超长占位符';
      if (check.checked) { placeholders[key] = token; used.add(token); }
      row.querySelector('code').textContent = check.checked?JSON.stringify(token):String(metadata[key].value);
    }
    if (custom && !used.size) error='请至少勾选一项';
    if (custom && !error) {
      try { localStorage.setItem(storageKey,JSON.stringify(config)); } catch {}
    }
    return {placeholders:custom?placeholders:{},error:custom?error:''};
  }
  function update(immediate=false) {
    clearTimeout(timer);
    const request = ++revision;
    const {placeholders,error} = settings();
    preview = null;
    $('copyJson').disabled = $('downloadJson').disabled = true;
    $('exportCount').classList.toggle('error',!!error);
    $('exportCount').textContent = error || '准备中…';
    const code=$('exportPreview').querySelector('pre');
    code.textContent = error || '…';
    if (error) return;
    timer = setTimeout(async ()=>{
      try {
        const url='workflow/'+rid;
        const graph=await api(custom?url+'/export':canvasMode?url+'/canvas':url,custom?{placeholders}:undefined);
        if (request!==revision) return;
        preview=JSON.stringify(graph,null,2);
        code.textContent=preview;
        $('exportCount').textContent=custom?Object.keys(placeholders).length+' 个占位符':'保留原始参数';
        $('copyJson').disabled = $('downloadJson').disabled = false;
      } catch(err) {
        if (request===revision) {
          code.textContent = $('exportCount').textContent=err.message;
          $('exportCount').classList.add('error');
        }
      }
    },immediate?0:180);
  }
  function mode(enabled,canvas=false) {
    custom=enabled;
    canvasMode=canvas;
    $('sendComfy').hidden=!canvas;
    $('exportUi').setAttribute('aria-pressed',canvas);
    $('exportPlain').setAttribute('aria-pressed',!enabled&&!canvas);
    $('exportCustom').setAttribute('aria-pressed',enabled);
    $('placeholderEditor').hidden=!enabled;
    $('exportHint').textContent=canvas?'下载后可拖入 ComfyUI 编辑，或直接发送到工作流列表。每次发送会创建独立文件，不会提交生成。参考图需保留在 ComfyUI 的 input 目录。':enabled?
      '勾选要替换的字段。右侧显示实际写入值。提交前请替换占位符，并将宽高、种子和强度等还原为数字。':
      '导出所选生成记录实际使用的 ComfyUI API 节点图。包含参考图路径，不含图片本身。提交到 /prompt 时将此对象作为 prompt 字段。';
    update(true);
  }
  $('exportPlain').onclick=()=>mode(false);
  $('exportUi').onclick=()=>mode(false,true);
  $('sendComfy').onclick=async()=>{
    $('sendComfy').disabled=true;
    try {
      const result=await api('workflow/'+rid+'/send',{});
      toast('已写入 '+result.filename+'，在 ComfyUI 工作流面板刷新后打开');
    } catch(error) {toast(error.message,true);}
    finally {$('sendComfy').disabled=false;}
  };
  $('exportCustom').onclick=()=>mode(true);
  $('resetTokens').onclick=()=>{renderFields();update(true);};
  fields.oninput=format.onchange=()=>update();
  $('copyJson').onclick=async()=>{
    if (!preview) return;
    try { await navigator.clipboard.writeText(preview); toast('已复制 JSON'); }
    catch { toast('无法使用剪贴板，请下载或从预览复制',true); }
  };
  $('downloadJson').onclick=()=>{
    if (!preview) return;
    const url=URL.createObjectURL(new Blob([preview],{type:'application/json'}));
    const link=document.createElement('a');
    link.href=url;
    link.download=workspaceName+'-'+rid+(custom?'-template':canvasMode?'-workflow':'-api')+'.json';
    link.click();
    setTimeout(()=>URL.revokeObjectURL(url),30000);
  };
  dialog.onclose=()=>{clearTimeout(timer);revision++;};
  return async run=>{
    const request=++revision;
    try {
      const info=await api('workflow/'+run.id+'/fields');
      if (request!==revision || !$('detail').open) return;
      rid=run.id;
      metadata=info;
      let saved;
      try { saved=JSON.parse(localStorage.getItem(storageKey)) || {}; } catch {}
      renderFields(saved);
      $('exportPreview').open=false;
      $('exportLabel').textContent=workspaceName+' · #'+rid;
      dialog.showModal();
      $('exportBody').scrollTop=0;
      mode(false);
    } catch(err) { toast(err.message,true); }
  };
})();
