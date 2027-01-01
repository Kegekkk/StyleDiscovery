'use strict';

let redrawWorkflow;
const shortModel = s=>s.split(/[\\/]/).pop().replace(/\.(safetensors|ckpt|gguf)$/i,'');
const pidScale = name=>/2x[^/\\]*\.safetensors$/i.test(name)?2:1;
const describeFlow = s=>(s.pixel_decoder?'PiD '+pidScale(s.pixel_decoder.pid_name)+'× · ':'')+
  s.width+' × '+s.height+' · '+s.steps+' 步 · '+s.sampler_name+' · CFG '+s.cfg;

function paintWorkflow(data) {
  const s=data.workflow_settings;
  $('model').textContent=shortModel(data.model);
  $('modelSummary').textContent=s?describeFlow(s):'重启选片台以使用新设置';
  $('modelInfo').title=[data.model,data.adapter,s?.pixel_decoder?.pid_name,data.device,'编辑模型与工作流'].filter(Boolean).join('\n');
}
function setRedrawWorkflow(s) {
  redrawWorkflow=s;
  $('detailFlow').hidden=!s;
  if (!s) return;
  $('detailFlowText').textContent=shortModel(s.unet_name)+' · '+describeFlow(s);
  $('detailFlow').title=$('detailFlowText').textContent+' · 修改本次重抽工作流';
}

function modelsForWorkspace(files, isMoss) {
  const family = isMoss?/moss/i:/anima(?!ted|tion|ls?\b)/i;
  return files.filter(file=>family.test(file));
}

window.addEventListener('DOMContentLoaded',()=>{
  const dialog=$('flowDialog'), form=$('flowForm'), controls=form.elements;
  const all=$('allModels'), status=$('catalogStatus');
  const selects=[...form.querySelectorAll('select[name]')];
  const numbers=[...form.querySelectorAll('input[type=number]')];
  let detail=false, catalog, requestId=0;

  const enabled=$('pidEnabled'), file=$('pidFile'), precision=$('pidPrecision'), hint=$('pidHint');
  $('pidPanel').hidden=!moss;
  function updateDecoder() {
    if (!moss) return;
    const info=catalog?.pixel_decoder;
    let issue='';
    if (!info) issue=$('refreshModels').disabled?'正在检测解码器…':'未读取到解码器，请检查连接并刷新。';
    else if (info.missing.length) issue='未安装或未加载节点 · '+info.missing.join('、');
    else if (!info.files.length) issue='未找到解码权重，请将 flux2_litepid 或 flux2_fullpid 权重放在 models/vae 下。';
    else if (!info.precisions.length) issue='当前节点未提供支持的精度，请检查版本。';
    enabled.disabled=!enabled.checked && !!issue;
    $('pidOptions').hidden=!enabled.checked;
    file.disabled=precision.disabled=!enabled.checked;
    if (!issue && enabled.checked && (!info.files.includes(file.value) || !info.precisions.includes(precision.value)))
      issue='之前的解码权重或精度不可用，请重新选择或关闭像素解码。';
    file.setCustomValidity(enabled.checked && catalog && issue?issue:'');
    hint.classList.toggle('warning',!!issue && enabled.checked);
    const scale=pidScale(file.value);
    const w=controls.width.valueAsNumber, h=controls.height.valueAsNumber;
    const size=w>0 && h>0?'预计输出 '+w*scale+' × '+h*scale+'。':'';
    hint.textContent=issue || (enabled.checked?size+'仅替换出图解码，参考图仍用上方 VAE 编码。':'关闭时使用常规 VAE 解码。');
  }
  function fillDecoder(current) {
    if (!moss) return;
    const info=catalog?.pixel_decoder;
    function options(select, choices, value) {
      const list=value && !choices.includes(value)?[value,...choices]:choices;
      select.replaceChildren(...list.map(v=>new Option(v+(info&&!choices.includes(v)?'（未找到）':''),v)));
      if (value) select.value=value;
      select.title=select.value;
    }
    options(file,info?.files||[],current?.pid_name);
    options(precision,info?.precisions||[],current?.precision);
    updateDecoder();
  }
  const decoder=()=>({pid_name:file.value, precision:precision.value});
  enabled.onchange=precision.onchange=updateDecoder;
  file.onchange=()=>{file.title=file.value;updateDecoder();};
  controls.width.oninput=controls.height.oninput=updateDecoder;

  function renderChoices(current) {
    const options=catalog?.options||{};
    const files=options.unet_name||[];
    const matches=modelsForWorkspace(files,moss);
    const filtered=!all.checked && matches.length>0;
    $('modelCount').textContent=catalog?(filtered?workspaceName+' · '+matches.length:'全部 · '+files.length):'';
    const unavailable=[];
    for (const select of selects) {
      const name=select.name, value=current[name];
      let available=options[name]||[];
      if (catalog && !available.includes(value)) unavailable.push(name);
      if (name==='unet_name' && filtered) available=matches;
      const choices=available.includes(value)?available:[value,...available];
      const fragment=document.createDocumentFragment();
      for (const choice of choices) {
        const missing=choice===value && unavailable.includes(name);
        fragment.append(new Option(choice+(missing?'（未找到）':''),choice));
      }
      select.replaceChildren(fragment);
      select.value=value;
      select.title=value;
    }
    if (catalog) {
      status.classList.toggle('warning',!!(catalog.missing.length||unavailable.length));
      status.textContent=catalog.missing.length?'缺少节点 · '+catalog.missing.join('、'):
        unavailable.length?'标有“未找到”的选项不在当前目录，请检查文件或重新选择。':
        '已读取 ComfyUI 列表。按名称筛选底模，请确认模型与当前架构兼容。';
    }
  }
  function selection() {
    return Object.fromEntries(selects.map(s=>[s.name,s.value]));
  }
  function fill(values) {
    for (const control of numbers) control.value=values[control.name];
    enabled.checked=!!values.pixel_decoder;
    fillDecoder(values.pixel_decoder);
    renderChoices(values);
  }
  async function refreshCatalog() {
    const token=++requestId;
    $('refreshModels').disabled=true;
    status.classList.remove('warning');
    status.textContent='正在读取 ComfyUI 模型与采样器…';
    try {
      const data=await api('workflow-options');
      if (token!==requestId) return;
      catalog=data;
      renderChoices(selection());
      fillDecoder(enabled.checked?decoder():null);
    } catch (error) {
      if (token!==requestId) return;
      status.classList.add('warning');
      status.textContent=error.message+'。已保留当前选项，仍可编辑数值。';
    } finally {
      if (token===requestId) {
        $('refreshModels').disabled=false;
        updateDecoder();
      }
    }
  }
  function open(isDetail) {
    if (!state?.workflow_settings) return toast('请先重启新版选片台服务',true);
    detail=isDetail;
    catalog=null;
    all.checked=false;
    $('flowTitle').textContent=detail?'重抽工作流':'模型与工作流';
    $('flowWorkspace').textContent=workspaceName;
    $('flowReset').textContent=detail?'载入本库设置':'恢复模板';
    $('flowSave').textContent=detail?'用于本次重抽':'保存工作流';
    $('flowScope').textContent='宽高须为 16 的倍数。'+(detail?
      '只修改当前详情中的生成参数，不改写历史或本库设置。':
      '保存后用于 '+workspaceName+' 的新任务，不影响队列和历史成图。');
    fill(detail?redrawWorkflow:state.workflow_settings);
    dialog.showModal();
    form.querySelector('.prefsBody').scrollTop=0;
    refreshCatalog();
  }
  $('modelInfo').onclick=()=>open(false);
  $('detailFlow').onclick=()=>open(true);
  $('refreshModels').onclick=refreshCatalog;
  all.onchange=()=>renderChoices(selection());
  for (const select of selects) select.onchange=()=>renderChoices(selection());
  $('flowReset').onclick=()=>fill(detail?state.workflow_settings:state.template_settings);
  $('swapDimensions').onclick=()=>{
    const {width,height}=controls;
    [width.value,height.value]=[height.value,width.value];
    updateDecoder();
  };
  dialog.onclose=()=>{requestId++;};
  form.onsubmit=async e=>{
    e.preventDefault();
    const values=selection();
    if (moss && enabled.checked) values.pixel_decoder=decoder();
    for (const control of numbers) values[control.name]=control.valueAsNumber;
    if (detail) {
      setRedrawWorkflow(values);
      dialog.close();
      return;
    }
    $('flowSave').disabled=true;
    try {
      if (await post('workflow-settings',values)) {
        dialog.close();
        toast(workspaceName+' 工作流已保存');
      }
    } finally { $('flowSave').disabled=false; }
  };

  const conn=$('connectionDialog'), config=$('connectionForm'), fields=config.elements;
  const probe=$('probeConnection'), result=$('probeStatus');
  let probeId=0;
  function preview() {
    probeId++;
    probe.disabled=false;
    result.textContent='';
    $('portPreview').textContent=fields.port.validity.valid?'启动地址 · http://127.0.0.1:'+fields.port.value+'/':'端口范围 1–65535';
  }
  function loadConnection(data) {
    fields.comfy_url.value=data.comfy_url;
    fields.port.value=data.port;
    preview();
  }
  const readConnection=()=>({comfy_url:fields.comfy_url.value.trim(),port:fields.port.valueAsNumber});
  $('connectionBtn').onclick=async()=>{
    if (!state?.workflow_settings) return toast('请先重启新版选片台服务',true);
    try {
      const {active,saved}=await api('connection');
      loadConnection(saved);
      $('currentConnection').textContent='当前运行 · '+active.comfy_url+'　/　本地端口 '+active.port;
      conn.showModal();
    } catch(error) {toast(error.message,true);}
  };
  config.oninput=preview;
  $('connectionReset').onclick=()=>loadConnection({comfy_url:'http://127.0.0.1:8188',port:8190});
  probe.onclick=async()=>{
    if (!config.reportValidity()) return;
    const token=++probeId;
    probe.disabled=true;
    result.classList.remove('warning');
    result.textContent='连接中…';
    try {
      const data=await api('connection/test',readConnection());
      if (token===probeId) result.textContent='连接成功 · '+data.device;
    } catch(error) {
      if (token===probeId) {
        result.classList.add('warning');
        result.textContent=error.message;
      }
    } finally { if (token===probeId) probe.disabled=false; }
  };
  config.onsubmit=async e=>{
    e.preventDefault();
    const button=config.querySelector('[type=submit]');
    button.disabled=true;
    try {
      const data=await api('connection',readConnection());
      conn.close();
      toast(data.restart?'设置已保存，重启选片台后生效 · 本地端口 '+data.saved.port:'连接设置已保存');
    } catch(error) {toast(error.message,true);}
    finally {button.disabled=false;}
  };
},{once:true});
