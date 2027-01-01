'use strict';

const countPeople = refs => new Set(refs.map(r=>r.character_id)).size;
const promptLabel = n => ['无角色','单人','双人'][n] || n+' 人';
const promptText = f => ({positive:f.positive.value,negative:f.negative.value});
const samePrompt = (a,b) => !!a && !!b && a.positive===b.positive && a.negative===b.negative;

function writePrompt(form,pair) {
  const f=form.elements;
  f.positive.value=pair.positive;
  f.negative.value=pair.negative;
  f.positive.setCustomValidity('');
  form.originalPrompt=null;
}

function initPromptBar(id) {
  const form=$(id);
  form.promptDrafts={};
  form.promptCount=null;
  form.querySelector('.loadPrompt').onclick=()=>{
    writePrompt(form,state.prompt_defaults[form.promptCount]);
    updatePromptHint(id);
  };
  form.querySelector('.editPrompt').onclick=()=>openPromptEditor(id);
}
function paintPromptBar(id) {
  const form=$(id), count=form.promptCount, saved=state?.prompt_defaults?.[count];
  form.querySelector('.editPrompt').hidden=form.querySelector('.loadPrompt').hidden=!saved;
  if (!saved) return;
  const changed=!samePrompt(promptText(form.elements),saved);
  const label=form.querySelector('.promptMode');
  label.textContent=promptLabel(count);
  label.classList.toggle('changed',changed);
  label.title=changed?'当前输入与这组默认词不同':'正在使用这组默认词';
  form.querySelector('.loadPrompt').hidden=!changed;
}

// Changing references within one mode keeps the current edit. Explicit history
// loads reset promptCount first so their saved text always wins.
function switchPromptMode(id) {
  const form=$(id), next=countPeople(selections[id]), old=form.promptCount;
  if (old===next) return;
  if (old!==null && state?.prompt_defaults) {
    const current=promptText(form.elements);
    if (id==='redraw' || !samePrompt(current,state.prompt_defaults[old])) form.promptDrafts[old]=current;
    else delete form.promptDrafts[old];
    writePrompt(form,form.promptDrafts[next] || state.prompt_defaults[next]);
    delete form.promptDrafts[next];
  }
  form.promptCount=next;
}

function syncSavedPrompts(previous) {
  const form=$('defaults'), n=form.promptCount;
  const before=previous?.[n], after=state.prompt_defaults?.[n];
  // Do not replace a custom batch draft or the text of a historical result.
  if (after && !samePrompt(before,after) && samePrompt(promptText(form.elements),before))
    writePrompt(form,after);
  updatePromptHint('defaults');
  paintPromptBar('redraw');
}

// The editor is separate from generation. A tab can be edited even if the
// library has no character yet. Only the displayed pair is written on Save.
const promptEdits={};
let editorSource, editorCount, savingPrompt=false;
function openPromptEditor(id) {
  editorSource=$(id);
  const count=editorSource.promptCount;
  $('promptTitle').textContent=workspaceName+' · 默认提示词';
  const counts=count>2?[0,1,2,count]:[0,1,2];
  $('promptTabs').innerHTML=counts.map(n=>'<button type="button" data-count="'+n+'">'+promptLabel(n)+'</button>').join('');
  showPromptTab(count);
  $('promptDialog').showModal();
}
function showPromptTab(count) {
  editorCount=count;
  writePrompt($('promptEditor'),promptEdits[count] || state.prompt_defaults[count]);
  $('promptGuide').textContent=count===0?'只参考画风。可在提示词中描述人物和场景。':
    count===1?'同一角色选多张图也使用这组。建议只写动作、场景和构图。':
    '写明人数、位置和各自的动作。人物外观由参考图提供。';
  updatePromptEditor();
}
function updatePromptEditor() {
  const form=$('promptEditor'), n=editorCount, text=promptText(form.elements);
  const changed=!samePrompt(text,state.prompt_defaults[n]);
  if (changed) promptEdits[n]=text;
  else delete promptEdits[n];
  for (const button of $('promptTabs').children) {
    const i=+button.dataset.count;
    button.setAttribute('aria-pressed',i===n);
    button.classList.toggle('changed',!!promptEdits[i]);
    button.disabled=savingPrompt;
  }
  $('promptCopy').hidden=n!==editorSource.promptCount || samePrompt(text,promptText(editorSource.elements));
  $('promptBuiltin').disabled=samePrompt(text,state.prompt_examples[n]);
  $('promptRestore').disabled=!changed;
  $('promptSave').disabled=savingPrompt || !changed;
  $('promptSave').textContent=savingPrompt?'保存中…':'保存'+promptLabel(n)+'默认词';
  $('promptStatus').textContent=changed?'切换分组保留草稿，刷新前请保存。':'只保存本组正负提示词，角色、种子和强度保持不变。';
}

window.addEventListener('DOMContentLoaded',()=>{
  const editor=$('promptEditor');
  $('promptTabs').onclick=e=>{
    const button=e.target.closest('[data-count]');
    if (button) showPromptTab(+button.dataset.count);
  };
  const replace=pair=>{writePrompt(editor,pair);updatePromptEditor();};
  $('promptBuiltin').onclick=()=>replace(state.prompt_examples[editorCount]);
  $('promptRestore').onclick=()=>replace(state.prompt_defaults[editorCount]);
  $('promptCopy').onclick=()=>replace(promptText(editorSource.elements));
  editor.oninput=()=>{
    editor.elements.positive.setCustomValidity('');
    updatePromptEditor();
  };
  editor.onsubmit=async e=>{
    e.preventDefault();
    if (savingPrompt) return;
    const n=editorCount, pair=promptText(editor.elements);
    if (!pair.positive.trim()) {
      editor.elements.positive.setCustomValidity('请填写正向提示词');
      return editor.reportValidity();
    }
    savingPrompt=true;
    updatePromptEditor();
    try {
      if (await post('prompts/'+n,pair)) {
        toast('已保存 '+workspaceName+' 的'+promptLabel(n)+'默认提示词');
        if (samePrompt(promptEdits[n],pair)) delete promptEdits[n];
      }
    } finally {
      savingPrompt=false;
      updatePromptEditor();
    }
  };
},{once:true});
