'use strict';

// Keep CDN signatures in the browser. No query parsing or re-encoding.
function cardLinkURL(value) {
  let text=value.trim();
  const markdown=text.match(/^!?\[[\s\S]*?\]\((.+)\)$/);
  if (markdown) text=markdown[1].trim();
  if (text.startsWith('<') && text.endsWith('>')) text=text.slice(1,-1);
  text=text.replace(/\\([&()])/g,'$1');
  const invalid='请粘贴完整的 HTTPS 画风卡直链。';
  if (!/^https:\/\//i.test(text) || /[\s\\<>]/.test(text) || text.length>8192) throw Error(invalid);
  let url;
  try {url=new URL(text);} catch {throw Error(invalid);}
  if (url.username || url.password) throw Error('链接不能包含账号或密码。');
  url.hash='';
  return url;
}

async function downloadStyleCard(url,signal,progress) {
  const limit=32*1024*1024;
  const tooBig='画风卡超过 32 MB，请换用较小的原文件。';
  const response=await fetch(url,{mode:'cors',credentials:'omit',referrerPolicy:'no-referrer',
    cache:'no-store',redirect:'error',signal});
  if ([401,403,404,410].includes(response.status))
    throw Error('链接可能已过期、失效或需要登录。请重新复制原附件链接。');
  if (!response.ok) throw Error('读取失败（HTTP '+response.status+'），请稍后重试。');
  if (Number(response.headers.get('Content-Length'))>limit) throw Error(tooBig);
  if (response.headers.get('Content-Type')?.toLowerCase().startsWith('text/html'))
    throw Error('链接指向网页，请复制 PNG 原文件的下载地址。');
  if (!response.body) throw Error('链接未返回文件。');
  const reader=response.body.getReader(), parts=[];
  let total=0;
  while (true) {
    const {done,value}=await reader.read();
    if (done) break;
    total+=value.byteLength;
    if (total>limit) throw Error(tooBig);
    parts.push(value);
    progress(total);
  }
  // Never pass an unrecognized remote image to the ordinary reference importer.
  const file=new File(parts,'画风卡.png',{type:'image/png'});
  const header=new Uint8Array(await file.slice(0,8).arrayBuffer());
  if (String.fromCharCode(...header)!=='\x89PNG\r\n\x1a\n' || !await isStyleCard(file))
    throw Error('未找到画风卡数据。请使用 StyleDiscovery 导出的原始 PNG，避免缩略图或转码图片。');
  return file;
}

window.addEventListener('DOMContentLoaded',()=>{
  const dialog=$('cardLinkDialog'), field=$('cardLinkURL'), submit=$('readCardLink'), status=$('linkStatus');
  let pending;
  function open(value='') {
    if (importing || topDialog() || onCharacters()) return;
    status.textContent='';
    field.value=value;
    dialog.showModal();
    field.focus();
  }
  for (const button of $$('[data-card-link]')) button.onclick=()=>open();
  // Pasting on the gallery opens the dialog only. A click is required to fetch.
  document.addEventListener('paste',e=>{
    if (e.defaultPrevented || importing || topDialog() || onCharacters() ||
        e.target.isContentEditable || e.target.closest?.('input,textarea,select') || e.clipboardData?.files.length) return;
    const text=e.clipboardData?.getData('text/plain')?.trim();
    if (!text || text.length>field.maxLength) return;
    let url;
    try {url=cardLinkURL(text);} catch {return;}
    if (!/\.png$/i.test(url.pathname) && url.hostname!=='cdn.discordapp.com') return;
    e.preventDefault();
    open(text);
  });
  dialog.onclose=()=>{
    pending?.abort();
    field.value='';
  };
  $('cardLinkForm').onsubmit=async e=>{
    e.preventDefault();
    if (pending || importing) return;
    const controller=new AbortController();
    pending=controller;
    const timer=setTimeout(()=>controller.abort('timeout'),45000);
    field.readOnly=submit.disabled=true;
    status.classList.remove('error');
    status.textContent='正在读取画风卡…';
    let file;
    try {
      file=await downloadStyleCard(cardLinkURL(field.value),controller.signal,bytes=>{
        status.textContent='已读取 '+(bytes/1048576).toFixed(1)+' MB';
      });
      controller.signal.throwIfAborted();
    } catch (error) {
      if (dialog.open) {
        status.classList.add('error');
        status.textContent=controller.signal.reason==='timeout'?'下载超时，请检查网络或改用原文件导入。':
          error instanceof TypeError?'无法读取链接，可能已失效、发生跳转或站点不允许跨域读取。请下载原文件后拖入。':error.message;
      }
      return;
    } finally {
      clearTimeout(timer);
      controller.abort();
      pending=null;
      field.readOnly=submit.disabled=false;
    }
    if (!dialog.open) return;
    dialog.close();
    await importFiles([file]);
  };
},{once:true});
